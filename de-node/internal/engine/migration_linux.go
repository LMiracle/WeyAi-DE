package engine

import (
	"archive/tar"
	"bytes"
	"context"
	"crypto/sha256"
	"errors"
	"io"
	"net/http"
	"path"
	"reflect"
	"strings"
)

// Migration is serialized by the assignment owner. A disabled restart policy
// is the durable fence: normal Ensure must continue to reject this worker.
type migrationWorker struct {
	Observation
	fenced bool
}

func (c *Client) migrationInspect(ctx context.Context, p plan, id string) (migrationWorker, error) {
	var zero migrationWorker
	target := id
	if target == "" {
		target = p.name
	}
	var reply struct {
		inspection
		State struct {
			Status                   string
			Running                  *bool
			Paused, Restarting, Dead bool
			Health                   struct{ Status string }
		}
	}
	if err := c.call(ctx, "GET", "/containers/"+target+"/json", nil, &reply); err != nil {
		return zero, err
	}
	state := reply.State
	if state.Running == nil || state.Paused || state.Restarting || state.Dead {
		return zero, ErrConflict
	}
	d := reply.inspection
	d.State.Running, d.State.Status, d.State.Health = *state.Running, state.Status, state.Health
	fenced := d.HostConfig.RestartPolicy.Name == "no"
	if fenced {
		p.host.RestartPolicy.Name = "no"
	}
	if (id != "" && d.ID != id) || !c.matches(p, d) {
		return zero, ErrConflict
	}
	if err := c.checkVolume(ctx, p, false); err != nil {
		return zero, err
	}
	return migrationWorker{Observation{d.ID, p.name, p.volume, d.Image, d.State.Status, d.State.Health.Status, d.State.Running, d.Config.Labels}, fenced}, nil
}

func (m migrationWorker) exited() bool { return !m.Running && m.Status == "exited" }
func (m migrationWorker) active() bool { return m.Running && m.Status == "running" }

// StopForMigration accepts only a healthy source or an already exited one.
// Retry after an uncertain response; do not infer a stop from HTTP success.
func (c *Client) StopForMigration(ctx context.Context, a Assignment) (Observation, error) {
	return c.migrationTransition(ctx, a, true, "")
}

func (c *Client) RestorePinned(ctx context.Context, a Assignment, id string) (Observation, error) {
	if !fullID.MatchString(id) {
		return Observation{}, ErrInvalid
	}
	return c.migrationTransition(ctx, a, false, id)
}

// ResumeAfterAbort restores the operator policy and starts only the verified
// existing worker. Like Ensure, it does not wait for the health probe.
func (c *Client) ResumeAfterAbort(ctx context.Context, a Assignment) (Observation, error) {
	return c.migrationTransition(ctx, a, false, "")
}

// Only a signed takeover may start a never-run verified destination.
func (c *Client) StartVerified(ctx context.Context, a Assignment, id string) (Observation, error) {
	if !fullID.MatchString(id) {
		return Observation{}, ErrInvalid
	}
	return c.transitionPinned(ctx, a, false, id, true)
}
func (c *Client) migrationTransition(ctx context.Context, a Assignment, stop bool, expected string) (Observation, error) {
	return c.transitionPinned(ctx, a, stop, expected, false)
}
func (c *Client) transitionPinned(ctx context.Context, a Assignment, stop bool, expected string, destination bool) (Observation, error) {
	var zero Observation
	p, err := c.prepare(ctx, a)
	if err != nil {
		return zero, err
	}
	m, err := c.migrationInspect(ctx, p, expected)
	if err != nil {
		return zero, err
	}
	eligible := func() bool {
		return (destination && !m.Running && m.Status == "created") || m.exited() || m.Ready() || (!stop && m.active())
	}
	if !eligible() {
		return zero, ErrConflict
	}
	id := m.ContainerID
	base := "/containers/" + id
	if m.fenced != stop {
		policy := p.host.RestartPolicy
		if stop {
			policy.Name = "no"
		}
		if err = c.call(ctx, "POST", base+"/update", map[string]any{"RestartPolicy": policy}, nil); err != nil {
			return zero, err
		}
		m, err = c.migrationInspect(ctx, p, id)
		if err != nil {
			return zero, err
		}
		if m.fenced != stop || !eligible() {
			return zero, ErrConflict
		}
	}
	if (stop && m.exited()) || (!stop && m.active()) {
		return m.Observation, nil
	}
	action := "/start"
	if stop {
		action = "/stop?t=10"
	}
	if err = c.call(ctx, "POST", base+action, nil, nil); err != nil {
		return zero, err
	}
	m, err = c.migrationInspect(ctx, p, id)
	if err != nil {
		return zero, err
	}
	if m.fenced != stop || (stop && !m.exited()) || (!stop && !m.active()) {
		return zero, ErrConflict
	}
	return m.Observation, nil
}

// Bound plaintext in memory; never stage it on the node filesystem.
const migrationMaxBytes = 128 << 20

type migrationEntry struct {
	Kind     byte
	Mode     int64
	UID, GID int
	Digest   [32]byte
}

// Compare logical contents, not Docker's tar ordering or timestamp encoding.
// Reject links, special files, ambiguous names and concatenated archives.
func migrationManifest(data []byte) (map[string]migrationEntry, error) {
	if len(data) < 1024 || len(data) > migrationMaxBytes || len(data)%512 != 0 {
		return nil, ErrInvalid
	}
	r := bytes.NewReader(data)
	tr := tar.NewReader(r)
	entries := make(map[string]migrationEntry)
	for {
		before := r.Len()
		h, err := tr.Next()
		if err == io.EOF {
			if before-r.Len() < 1024 || len(bytes.Trim(data[len(data)-r.Len()-1024:], "\x00")) != 0 {
				return nil, ErrInvalid
			}
			return entries, nil
		}
		if err != nil || len(entries) >= 100000 || h.Linkname != "" || h.Mode&^0777 != 0 || len(h.Xattrs) != 0 {
			return nil, ErrInvalid
		}
		name := strings.TrimPrefix(h.Name, "./")
		switch h.Typeflag {
		case tar.TypeDir:
			name = strings.TrimSuffix(name, "/")
			if h.Size != 0 {
				return nil, ErrInvalid
			}
			if h.Name == "./" {
				name = "."
			}
		case tar.TypeReg:
			if name == "." {
				return nil, ErrInvalid
			}
		default:
			return nil, ErrInvalid
		}
		if path.Clean(name) != name || path.IsAbs(name) || name == ".." || strings.HasPrefix(name, "../") || strings.Contains(name, `\`) {
			return nil, ErrInvalid
		}
		if _, ok := entries[name]; ok {
			return nil, ErrInvalid
		}
		for k := range h.PAXRecords {
			switch k {
			case "path", "size", "mtime", "atime", "ctime", "uid", "gid", "uname", "gname":
			default:
				return nil, ErrInvalid
			}
		}
		hash := sha256.New()
		if n, e := io.Copy(hash, tr); e != nil || n != h.Size {
			return nil, ErrInvalid
		}
		item := migrationEntry{Kind: h.Typeflag, Mode: h.Mode, UID: h.Uid, GID: h.Gid}
		copy(item.Digest[:], hash.Sum(nil))
		entries[name] = item
	}
}

func (c *Client) migrationArchive(ctx context.Context, id string, body []byte) ([]byte, error) {
	method, suffix := "GET", "?path=/data/."
	if body != nil {
		method, suffix = "PUT", "?path=/data&noOverwriteDirNonDir=1&copyUIDGID=1"
	}
	req, err := http.NewRequestWithContext(ctx, method, "http://docker/v1.44/containers/"+id+"/archive"+suffix, bytes.NewReader(body))
	if err != nil {
		return nil, ErrInvalid
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/x-tar")
	}
	resp, err := c.http.Do(req)
	if err != nil {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		return nil, errors.New("engine: Docker archive unavailable")
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return nil, ErrConflict
	}
	if body != nil {
		return nil, nil
	}
	b, err := io.ReadAll(io.LimitReader(resp.Body, migrationMaxBytes+1))
	if err != nil || len(b) > migrationMaxBytes {
		return nil, ErrInvalid
	}
	return b, nil
}

// ArchiveForMigration exports only the fenced worker's /data contents.
func (c *Client) ArchiveForMigration(ctx context.Context, a Assignment, w io.Writer) error {
	return c.archivePinned(ctx, a, "", w)
}
func (c *Client) archivePinned(ctx context.Context, a Assignment, expected string, w io.Writer) error {
	p, err := c.prepare(ctx, a)
	if err != nil {
		return err
	}
	m, err := c.migrationInspect(ctx, p, expected)
	if err != nil {
		return err
	}
	if !m.fenced || !m.exited() {
		return ErrConflict
	}
	b, err := c.migrationArchive(ctx, m.ContainerID, nil)
	if err != nil {
		return err
	}
	if _, err = migrationManifest(b); err != nil {
		return err
	}
	m, err = c.migrationInspect(ctx, p, m.ContainerID)
	if err != nil {
		return err
	}
	if !m.fenced || !m.exited() {
		return ErrConflict
	}
	_, err = io.Copy(w, bytes.NewReader(b))
	return err
}

// ImportForMigration takes fully authenticated plaintext. The destination
// must be created, never started, and fenced. A partial restore is retained
// and refused, never overwritten. An exact retry needs no PUT.
func (c *Client) ImportForMigration(ctx context.Context, a Assignment, r io.Reader) error {
	return c.importPinned(ctx, a, "", r)
}
func (c *Client) importPinned(ctx context.Context, a Assignment, id string, r io.Reader) error {
	b, err := io.ReadAll(io.LimitReader(r, migrationMaxBytes+1))
	if err != nil {
		return err
	}
	want, err := migrationManifest(b)
	if err != nil {
		return err
	}
	p, err := c.prepare(ctx, a)
	if err != nil {
		return err
	}
	verify := func() error {
		m, e := c.migrationInspect(ctx, p, id)
		if e != nil {
			return e
		}
		if !m.fenced || m.Running || m.Status != "created" {
			return ErrConflict
		}
		id = m.ContainerID
		return nil
	}
	if err = verify(); err != nil {
		return err
	}
	for attempt := 0; attempt < 2; attempt++ {
		data, e := c.migrationArchive(ctx, id, nil)
		if e != nil {
			return e
		}
		got, e := migrationManifest(data)
		if e != nil {
			return e
		}
		if e = verify(); e != nil {
			return e
		}
		if reflect.DeepEqual(got, want) {
			return nil
		}
		delete(got, ".")
		if attempt != 0 || len(got) != 0 {
			return ErrConflict
		}
		if _, e = c.migrationArchive(ctx, id, b); e != nil {
			return e
		}
	}
	return ErrConflict
}

// Inspect only. Never stop a running destination or create a missing worker during rollback.
func (c *Client) VerifyInactive(ctx context.Context, a Assignment) (string, error) {
	p, err := c.prepare(ctx, a)
	if err != nil {
		return "", err
	}
	var probe struct{ ID string }
	err = c.call(ctx, "GET", "/containers/"+p.name+"/json", nil, &probe)
	if err == ErrNotFound {
		return "", nil
	}
	if err != nil || !fullID.MatchString(probe.ID) {
		return "", ErrConflict
	}
	worker, err := c.migrationInspect(ctx, p, probe.ID)
	if err != nil || !worker.fenced || worker.Running || worker.Status != "created" {
		return "", ErrConflict
	}
	return worker.ContainerID, nil
}
