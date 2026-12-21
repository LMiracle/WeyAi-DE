// Package engine reconciles one authorized DE-Client assignment on a local
// Linux Docker daemon (API v1.44). It never pulls, stops, replaces or deletes.
// The caller authenticates DE-Server, checks capacity and serializes assignments.
package engine

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"sort"
	"strings"
	"time"
)

var (
	ErrNotFound = errors.New("engine: resource missing")
	ErrConflict = errors.New("engine: resource ownership or configuration mismatch")
	ErrInvalid  = errors.New("engine: invalid policy or assignment")
	identifier  = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$`)
	fullID      = regexp.MustCompile(`^[a-f0-9]{64}$`)
)

// Config is local operator policy, NEVER decoded from a server command. ImageID
// is a preloaded Docker image configuration ID (sha256:hex), not a tag or index.
// Socket and SlotWrapPath are absolute paths in the daemon's filesystem; keep
// their parents operator-owned. Only the latter is mounted, as a read-only file.
// Env includes DE_INTERNAL_TOKEN; never log Config or expose it to DE-Server.
type Config struct {
	generation                                               string
	Socket, NodeID, TenantID, Network, ImageID, SlotWrapPath string
	Env                                                      map[string]string
	Limits                                                   Limits
}

// Limits applies per worker, not across the node. Memory is in bytes.
type Limits struct{ NanoCPUs, Memory, PidsLimit int64 }

// Assignment is the entire server-controlled surface. AssignmentID is stable
// across retries. A changed lease cannot take over an existing employee volume.
type Assignment struct{ TenantID, NodeID, EmployeeID, AssignmentID, ImageID string }

// Observation is a verified snapshot, without Docker logs, credentials or paths.
type Observation struct {
	ContainerID, Name, Volume, ImageID, Status, Health string
	Running                                            bool
	Labels                                             map[string]string
}

// Ready reports Docker health only, not employee authorization or IM readiness.
func (o Observation) Ready() bool { return o.Running && o.Status == "running" && o.Health == "healthy" }

// Allocator is safe to retry after an uncertain response. Observe is read-only.
// Ensure starts only verified created/exited containers; it does not wait for health.
type Allocator interface {
	Ensure(context.Context, Assignment) (Observation, error)
	Observe(context.Context, Assignment) (Observation, error)
}
type Client struct {
	cfg  Config
	env  []string
	http *http.Client
}

var _ Allocator = (*Client)(nil)

func volumeKey(path string) bool {
	return path == "/node-keys/de_slot_wrap" || regexp.MustCompile(`^/node-keys-[a-f0-9]{32}/de_slot_wrap$`).MatchString(path)
}
func validWrap(c Config) bool {
	if c.SlotWrapPath == "/node-keys-"+c.TenantID+"/de_slot_wrap" && c.Network == Project42(c.NodeID, c.TenantID)+"_managed" {
		return true
	}
	return validFile(c.SlotWrapPath)
}
func validFile(p string) bool {
	info, e := os.Lstat(p)
	return e == nil && info.Mode().IsRegular() && info.Size() > 0
}

// New validates local policy without reading secret content or contacting Docker.
func New(c Config) (*Client, error) {
	if !identifier.MatchString(c.NodeID) || !identifier.MatchString(c.TenantID) || !identifier.MatchString(c.Network) || c.Network == "bridge" || c.Network == "host" || c.Network == "none" || !strings.HasPrefix(c.ImageID, "sha256:") || !fullID.MatchString(strings.TrimPrefix(c.ImageID, "sha256:")) || !filepath.IsAbs(c.Socket) || !filepath.IsAbs(c.SlotWrapPath) || filepath.Clean(c.SlotWrapPath) != c.SlotWrapPath || c.Socket == c.SlotWrapPath || !validWrap(c) || c.Limits.Memory < 6<<20 || c.Limits.PidsLimit <= 0 || c.Limits.NanoCPUs <= 0 {
		return nil, ErrInvalid
	}
	if c.Env["DE_INTERNAL_TOKEN"] == "" || c.Env["DE_IM_URL"] == "" || c.Env["DE_MODEL_URL"] == "" {
		return nil, ErrInvalid
	}
	env := []string{"DE_NODE_ID=" + c.NodeID}
	for k, v := range c.Env {
		switch k {
		case "DE_INTERNAL_TOKEN", "DE_IM_URL", "DE_MODEL_URL", "DE_LOCAL_MODELS", "DE_WEYTOKEN_URL", "DE_IM_CA_B64":
		default:
			return nil, ErrInvalid
		}
		if strings.ContainsAny(v, "\x00\r\n") || len(v) > 8192 {
			return nil, ErrInvalid
		}
		env = append(env, k+"="+v)
	}
	sort.Strings(env)
	c.Env = nil
	tr := &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", c.Socket)
	}, IdleConnTimeout: 30 * time.Second}
	return &Client{c, env, &http.Client{Transport: tr, Timeout: 20 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}, nil
}

// Never forward daemon error text: it may contain environment values or paths.
func (c *Client) call(ctx context.Context, method, path string, in, out any) error {
	var body io.Reader
	if in != nil {
		b, e := json.Marshal(in)
		if e != nil {
			return ErrInvalid
		}
		body = bytes.NewReader(b)
	}
	r, e := http.NewRequestWithContext(ctx, method, "http://docker/v1.44"+path, body)
	if e != nil {
		return ErrInvalid
	}
	if in != nil {
		r.Header.Set("Content-Type", "application/json")
	}
	resp, e := c.http.Do(r)
	if e != nil {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		return errors.New("engine: Docker unavailable")
	}
	defer resp.Body.Close()
	switch resp.StatusCode {
	case 404:
		return ErrNotFound
	case 409:
		return ErrConflict
	case 204, 304:
		if out == nil && (method == "POST" || (method == "DELETE" && resp.StatusCode == 204)) {
			return nil
		}
	case 200, 201:
		if out == nil {
			return nil
		}
		const max = 4 << 20
		b, err := io.ReadAll(io.LimitReader(resp.Body, max+1))
		if err != nil || len(b) > max || json.Unmarshal(b, out) != nil {
			return errors.New("engine: invalid Docker response")
		}
		return nil
	}
	return fmt.Errorf("engine: Docker HTTP %d", resp.StatusCode)
}

func (c *Client) Ensure(ctx context.Context, a Assignment) (Observation, error) {
	return c.reconcile(ctx, a, true)
}
func (c *Client) Observe(ctx context.Context, a Assignment) (Observation, error) {
	return c.reconcile(ctx, a, false)
}

type plan struct {
	name, volume, networkID string
	labels                  map[string]string
	image                   worker
	host                    hostConfig
}

type worker struct {
	Image, User, WorkingDir string
	Entrypoint, Cmd, Env    []string
	Labels                  map[string]string
	Healthcheck             struct {
		Test                                                   []string
		Interval, Timeout, StartPeriod, StartInterval, Retries int64
	}
	Volumes map[string]any
}
type mount struct {
	Type, Source, Target       string
	ReadOnly                   bool
	VolumeOptions, BindOptions any `json:",omitempty"`
}
type hostConfig struct {
	Limits
	NetworkMode                                             string
	Privileged, PublishAllPorts, AutoRemove                 bool           `json:",omitempty"`
	PortBindings                                            map[string]any `json:",omitempty"`
	Binds, VolumesFrom, CapAdd, GroupAdd, DeviceCgroupRules []string       `json:",omitempty"`
	Devices, DeviceRequests                                 []any          `json:",omitempty"`
	PidMode, IpcMode, UTSMode, CgroupnsMode, UsernsMode     string         `json:",omitempty"`
	Init, ReadonlyRootfs                                    bool
	CapDrop, SecurityOpt                                    []string
	Mounts                                                  []mount
	Tmpfs                                                   map[string]string
	RestartPolicy                                           struct{ Name string }
	MemorySwap                                              int64
}

type inspection struct {
	ID, Name, Image string
	Config          worker
	HostConfig      hostConfig
	Mounts          []struct {
		Type, Name, Driver, Source, Destination string
		RW                                      bool
	}
	State struct {
		Status  string
		Running bool
		Health  struct{ Status string }
	}
	NetworkSettings struct {
		Networks map[string]struct{ NetworkID, IPAddress string }
		Ports    map[string][]any
	}
}

const secret = "/run/secrets/de_slot_wrap"

func (c *Client) prepare(ctx context.Context, a Assignment) (plan, error) {
	var p plan
	cfg := c.cfg
	if a.NodeID != cfg.NodeID || a.TenantID != cfg.TenantID || a.ImageID != cfg.ImageID || !identifier.MatchString(a.EmployeeID) || !identifier.MatchString(a.AssignmentID) || !validWrap(cfg) {
		return p, ErrInvalid
	}
	key := sha256.Sum256([]byte(a.NodeID + "\x00" + a.TenantID + "\x00" + a.EmployeeID))
	p.name = fmt.Sprintf("de-client-%x", key[:20])
	if cfg.generation != "" {
		p.name += "-v-" + cfg.generation
	}
	p.volume = p.name + "-data"
	p.labels = map[string]string{"de.managed": "de-node", "de.node": a.NodeID, "de.tenant": a.TenantID, "de.employee": a.EmployeeID, "de.assignment": a.AssignmentID, "de.image": a.ImageID}
	var n struct {
		ID, Name, Driver, Scope string
		Internal                bool
	}
	if e := c.call(ctx, "GET", "/networks/"+cfg.Network, nil, &n); e != nil {
		return p, e
	}
	if n.Name != cfg.Network || !fullID.MatchString(n.ID) || n.Driver != "bridge" || n.Scope != "local" || !n.Internal {
		return p, ErrConflict
	}
	p.networkID = n.ID
	var img struct {
		ID     string
		Config worker
	}
	if e := c.call(ctx, "GET", "/images/"+cfg.ImageID+"/json", nil, &img); e != nil {
		return p, e
	}
	p.image = img.Config
	// Docker inherits image labels. Accept the release marker only when pinned by the image itself.
	if version, ok := img.Config.Labels["io.weyai.worker.group"]; ok {
		p.labels["io.weyai.worker.group"] = version
	}
	if img.ID != cfg.ImageID || len(p.image.Entrypoint) == 0 || len(p.image.Healthcheck.Test) == 0 || p.image.Healthcheck.Test[0] == "NONE" || len(p.image.Volumes) != 1 {
		return p, ErrConflict
	}
	if _, ok := p.image.Volumes["/data"]; !ok {
		return p, ErrConflict
	}
	for _, s := range p.image.Env {
		if strings.HasPrefix(s, "DE_") {
			return p, ErrConflict
		}
	}
	p.host = hostConfig{Limits: cfg.Limits, NetworkMode: cfg.Network, Init: true, ReadonlyRootfs: true, CapDrop: []string{"ALL"}, SecurityOpt: []string{"no-new-privileges"}, IpcMode: "private", CgroupnsMode: "private", MemorySwap: cfg.Limits.Memory, Tmpfs: map[string]string{"/tmp": "rw,noexec,nosuid,nodev,size=256m,mode=1777"}, Mounts: []mount{{Type: "volume", Source: p.volume, Target: "/data"}, {Type: "bind", Source: cfg.SlotWrapPath, Target: secret, ReadOnly: true}}}
	if volumeKey(cfg.SlotWrapPath) {
		project := strings.TrimSuffix(cfg.Network, "_managed")
		if project == cfg.Network || !regexp.MustCompile(`^derc[234][a-z0-9]{2,24}$`).MatchString(project) {
			return p, ErrInvalid
		}
		name := project + "_nodewrap"
		var v struct {
			Name, Driver, Scope string
			Labels, Options     map[string]string
		}
		if err := c.call(ctx, "GET", "/volumes/"+name, nil, &v); err != nil {
			return p, err
		}
		if v.Name != name || v.Driver != "local" || v.Scope != "local" || len(v.Options) != 0 || v.Labels["de.owner"] != project {
			return p, ErrConflict
		}
		p.host.Mounts[1] = mount{Type: "volume", Source: name, Target: "/run/secrets", ReadOnly: true}
	}
	p.host.RestartPolicy.Name = "unless-stopped"
	return p, nil
}

// Ownership survives image changes. Existing legacy labels are only valid
// with their original pinned image; never silently adopt a legacy volume.
func (p plan) volumeLabels() map[string]string {
	labels := map[string]string{"de.volume": "employee-v1"}
	for _, key := range []string{"de.node", "de.tenant", "de.employee", "de.assignment", "de.managed"} {
		labels[key] = p.labels[key]
	}
	return labels
}

func (c *Client) checkVolume(ctx context.Context, p plan, create bool) error {
	var v struct {
		Name, Driver, Scope string
		Labels, Options     map[string]string
	}
	get := func() error { return c.call(ctx, "GET", "/volumes/"+p.volume, nil, &v) }
	e := get()
	if e == ErrNotFound && create {
		if e = c.call(ctx, "POST", "/volumes/create", map[string]any{"Name": p.volume, "Driver": "local", "Labels": p.volumeLabels()}, nil); e != nil && e != ErrConflict {
			return e
		}
		e = get()
	}
	if e != nil {
		return e
	}
	if v.Name != p.volume || v.Driver != "local" || v.Scope != "local" || len(v.Options) > 0 || (!reflect.DeepEqual(v.Labels, p.volumeLabels()) && !reflect.DeepEqual(v.Labels, p.labels)) {
		return ErrConflict
	}
	return nil
}
func (c *Client) reconcile(ctx context.Context, a Assignment, ensure bool) (Observation, error) {
	var zero Observation
	p, e := c.prepare(ctx, a)
	if e != nil {
		return zero, e
	}
	get := func(id string) (inspection, error) {
		var d inspection
		err := c.call(ctx, "GET", "/containers/"+id+"/json", nil, &d)
		return d, err
	}
	d, e := get(p.name)
	if e == ErrNotFound && ensure {
		if e = c.checkVolume(ctx, p, true); e != nil {
			return zero, e
		}
		req := map[string]any{"Image": a.ImageID, "User": "10001:10001", "Env": c.env, "Labels": p.labels, "HostConfig": p.host}
		var result struct{ ID string }
		e = c.call(ctx, "POST", "/containers/create?name="+p.name, req, &result)
		if e == ErrConflict {
			d, e = get(p.name)
		} else if e == nil {
			if !fullID.MatchString(result.ID) {
				return zero, ErrConflict
			}
			d, e = get(result.ID)
			if e == nil && d.ID != result.ID {
				return zero, ErrConflict
			}
		}
	}
	if e != nil {
		return zero, e
	}
	verify := func() (Observation, error) {
		if !c.matches(p, d) {
			return zero, ErrConflict
		}
		if err := c.checkVolume(ctx, p, false); err != nil {
			return zero, err
		}
		return Observation{d.ID, p.name, p.volume, d.Image, d.State.Status, d.State.Health.Status, d.State.Running, d.Config.Labels}, nil
	}
	o, e := verify()
	if e != nil || !ensure || o.Running {
		return o, e
	}
	if o.Status != "created" && o.Status != "exited" {
		return zero, ErrConflict
	}
	if e = c.call(ctx, "POST", "/containers/"+o.ContainerID+"/start", nil, nil); e != nil {
		return zero, e
	}
	d, e = get(o.ContainerID)
	if e != nil {
		return zero, e
	}
	if d.ID != o.ContainerID {
		return zero, ErrConflict
	}
	return verify()
}

// Docker Desktop maps WSL bind sources into its private mount namespace.
// Permit only an alias proven to be the same inode; never trust a prefix alone.
func sameBind(want, got string) bool {
	if want == got {
		return true
	}
	const base = "/run/desktop/mnt/host/wsl/docker-desktop-bind-mounts/"
	if !strings.HasPrefix(got, base) || filepath.Clean(got) != got {
		return false
	}
	parts := strings.Split(strings.TrimPrefix(got, base), "/")
	if len(parts) != 2 || parts[0] != os.Getenv("WSL_DISTRO_NAME") || !fullID.MatchString(parts[1]) {
		return false
	}
	x, e := os.Lstat(want)
	if e != nil {
		return false
	}
	y, e := os.Lstat(filepath.Join("/mnt/wsl/docker-desktop-bind-mounts", parts[0], parts[1]))
	return e == nil && y.Mode().IsRegular() && os.SameFile(x, y)
}

// Address is restricted to the single, validated local assignment. Callers never supply a URL.
func (c *Client) Address(ctx context.Context, a Assignment) (string, error) {
	p, err := c.prepare(ctx, a)
	if err != nil {
		return "", err
	}
	var d inspection
	if err = c.call(ctx, "GET", "/containers/"+p.name+"/json", nil, &d); err != nil {
		return "", err
	}
	if !d.State.Running || !c.matches(p, d) {
		return "", ErrConflict
	}
	if err = c.checkVolume(ctx, p, false); err != nil {
		return "", err
	}
	ip := net.ParseIP(d.NetworkSettings.Networks[c.cfg.Network].IPAddress)
	if ip.To4() == nil || !ip.IsPrivate() {
		return "", ErrConflict
	}
	return ip.String(), nil
}

func (c *Client) matches(p plan, d inspection) bool {
	w, h, n := d.Config, d.HostConfig, d.NetworkSettings
	const distroLabel = "desktop.docker.io/wsl-distro"
	if distro := os.Getenv("WSL_DISTRO_NAME"); distro != "" && w.Labels[distroLabel] == distro {
		labels := make(map[string]string, len(w.Labels))
		for k, v := range w.Labels {
			if k != distroLabel {
				labels[k] = v
			}
		}
		w.Labels = labels
	}
	h.Mounts = append([]mount(nil), h.Mounts...)
	for i, m := range h.Mounts {
		if m.Type == "bind" && m.Target == secret && sameBind(c.cfg.SlotWrapPath, m.Source) {
			h.Mounts[i].Source = c.cfg.SlotWrapPath
		}
	}
	if !fullID.MatchString(d.ID) || d.Name != "/"+p.name || d.Image != c.cfg.ImageID || w.Image != d.Image || w.User != "10001:10001" || !reflect.DeepEqual(w.Labels, p.labels) || !reflect.DeepEqual(w.Entrypoint, p.image.Entrypoint) || !reflect.DeepEqual(w.Cmd, p.image.Cmd) || w.WorkingDir != p.image.WorkingDir || !reflect.DeepEqual(w.Healthcheck, p.image.Healthcheck) {
		return false
	}
	expected := append(append([]string{}, c.env...), p.image.Env...)
	sort.Strings(expected)
	sort.Strings(w.Env)
	if !reflect.DeepEqual(expected, w.Env) {
		return false
	}
	if h.Limits != p.host.Limits || h.MemorySwap != p.host.MemorySwap || h.NetworkMode != p.host.NetworkMode || h.RestartPolicy != p.host.RestartPolicy || !h.Init || !h.ReadonlyRootfs || h.Privileged || h.PublishAllPorts || h.AutoRemove || h.PidMode != "" || h.UTSMode != "" || h.IpcMode != "private" || h.CgroupnsMode != "private" || h.UsernsMode != "" || len(h.Binds)+len(h.VolumesFrom)+len(h.CapAdd)+len(h.PortBindings)+len(h.Devices)+len(h.DeviceRequests)+len(h.DeviceCgroupRules)+len(h.GroupAdd) > 0 || !reflect.DeepEqual(h.CapDrop, p.host.CapDrop) || !reflect.DeepEqual(h.SecurityOpt, p.host.SecurityOpt) || !reflect.DeepEqual(h.Tmpfs, p.host.Tmpfs) || !reflect.DeepEqual(h.Mounts, p.host.Mounts) {
		return false
	}
	for _, bindings := range n.Ports {
		if len(bindings) > 0 {
			return false
		}
	}
	endpoint, ok := n.Networks[c.cfg.Network]
	if !ok || len(n.Networks) != 1 || (endpoint.NetworkID != p.networkID && (d.State.Running || endpoint.NetworkID != "")) {
		return false
	}
	if len(d.Mounts) != 2 {
		return false
	}
	var data, wrap bool
	for _, m := range d.Mounts {
		switch m.Destination {
		case "/data":
			data = m.Type == "volume" && m.Driver == "local" && m.Name == p.volume && m.RW
		case "/run/secrets":
			wrap = volumeKey(c.cfg.SlotWrapPath) && m.Type == "volume" && m.Driver == "local" && m.Name == strings.TrimSuffix(c.cfg.Network, "_managed")+"_nodewrap" && !m.RW
		case secret:
			wrap = !volumeKey(c.cfg.SlotWrapPath) && m.Type == "bind" && sameBind(c.cfg.SlotWrapPath, m.Source) && !m.RW
		}
	}
	return data && wrap
}
