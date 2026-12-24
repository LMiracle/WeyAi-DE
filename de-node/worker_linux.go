package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"net"
	"net/http"
	"net/netip"
	"os"
	"syscall"
	"time"

	"weyai/de-node/internal/engine"
)

type localPolicy struct {
	Network string            `json:"network"`
	Image   string            `json:"imageId"`
	Socket  string            `json:"socket"`
	Wrap    string            `json:"slotWrapPath"`
	Env     map[string]string `json:"env"`
	engine.Limits
}

func (p localPolicy) MarshalJSON() ([]byte, error) {
	return json.Marshal(map[string]any{"network": p.Network, "imageId": p.Image, "socket": p.Socket, "slotWrapPath": p.Wrap, "env": p.Env, "nanoCPUs": p.NanoCPUs, "memory": p.Memory, "pidsLimit": p.PidsLimit})
}

var errPolicy = errors.New("invalid private node policy")

func readPolicy(path string) (localPolicy, error) {
	var p localPolicy
	f, e := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if e != nil {
		return p, errPolicy
	}
	defer f.Close()
	st, e := f.Stat()
	if e != nil || !st.Mode().IsRegular() || st.Mode().Perm() != 0600 {
		return p, errPolicy
	}
	b, ok := bounded(f, 65536)
	if !ok || !exactObject(b, "network", "imageId", "socket", "slotWrapPath", "env", "nanoCPUs", "memory", "pidsLimit") || json.Unmarshal(b, &p) != nil {
		return p, errPolicy
	}
	return p, nil
}

type localEngine interface {
	engine.Allocator
	Address(context.Context, engine.Assignment) (string, error)
}
type executor struct {
	engine       localEngine
	image, token string
	http         *http.Client
	interval     time.Duration
}

func (p localPolicy) bind(id identity) (*executor, error) {
	c, e := engine.New(engine.Config{Socket: p.Socket, TenantID: id.Tenant, NodeID: id.Node, Network: p.Network, ImageID: p.Image, SlotWrapPath: p.Wrap, Env: p.Env, Limits: p.Limits})
	if e != nil {
		return nil, errPolicy
	}
	// Never route through a gateway if the Docker bridge isn't directly reachable
	// (e.g. a separate Docker Desktop network namespace). No proxy or redirects.
	dialer := net.Dialer{Timeout: 5 * time.Second, Control: func(_, _ string, conn syscall.RawConn) error {
		var sockErr error
		if err := conn.Control(func(fd uintptr) {
			sockErr = syscall.SetsockoptInt(int(fd), syscall.SOL_SOCKET, syscall.SO_DONTROUTE, 1)
		}); err != nil {
			return err
		}
		return sockErr
	}}
	h := &http.Client{CheckRedirect: noRedirect, Transport: &http.Transport{DisableKeepAlives: true, DialContext: dialer.DialContext, DisableCompression: true}}
	return &executor{c, p.Image, p.Env["DE_INTERNAL_TOKEN"], h, time.Second}, nil
}
func (x *executor) wait(ctx context.Context) bool {
	select {
	case <-ctx.Done():
		return false
	case <-time.After(x.interval):
		return true
	}
}
func (x *executor) execute(ctx context.Context, id identity, t task) (r receipt) {
	r = receipt{ID: t.ID, Employee: t.Employee, Assignment: t.Assignment, Status: "failed", Code: "ENGINE_FAILED"}
	defer func() {
		if ctx.Err() != nil && r.Status == "failed" {
			r.Code = "TASK_TIMEOUT"
		}
	}()
	if t.Image != x.image {
		r.Code = "IMAGE_MISMATCH"
		return
	}
	if len(t.Boot) > 131072 {
		r.Code = "BOOT_TOO_LARGE"
		return
	}
	a := engine.Assignment{NodeID: id.Node, TenantID: id.Tenant, EmployeeID: t.Employee, AssignmentID: t.Assignment, ImageID: x.image}
	if t.Op == "upgradeCheck" {
		c, ok := x.engine.(*engine.Client)
		req, valid := checkPayload(t)
		if !ok || !valid {
			return
		}
		r.Code = c.CheckReplacement(ctx, a, req.ContainerID, req.Target)
		if r.Code == "" {
			r.Status = "ready"
			r.Container = req.ContainerID
		}
		return
	}
	if t.Op == "isolate" {
		c, ok := x.engine.(*engine.Client)
		if !ok {
			return
		}
		id, err := c.VerifyInactive(ctx, a)
		if err == nil {
			r.Container = id
			r.Code = ""
			r.Status = "isolated"
		}
		return
	}
	if t.Op == "freeze" {
		freezer, ok := x.engine.(interface {
			StopPinned(context.Context, engine.Assignment, string) (engine.Observation, error)
		})
		expected := freezeID(t.Boot)
		if !ok || expected == "" {
			return
		}
		obs, err := freezer.StopPinned(ctx, a, expected)
		if err == nil && obs.ContainerID == expected && !obs.Running && obs.Status == "exited" {
			r.Container, r.Status, r.Code = expected, "stopped", ""
		}
		return
	}
	var o engine.Observation
	var e error
	if t.Op == "restore" {
		c, ok := x.engine.(*engine.Client)
		expected := freezeID(t.Boot)
		if !ok || expected == "" {
			return
		}
		o, e = c.RestorePinned(ctx, a, expected)
	} else if t.Op == "takeover" {
		c, ok := x.engine.(*engine.Client)
		g, valid := takeoverFor(t, id.Node)
		if !ok || !valid {
			return
		}
		o, e = c.StartVerified(ctx, a, g.ContainerID)
		t.Boot = g.Packet
	} else if t.Op == "activate" {
		o, e = x.engine.Ensure(ctx, a)
	} else {
		o, e = x.engine.Observe(ctx, a)
	}
	if e != nil || o.ContainerID == "" {
		return
	}
	r.Container = o.ContainerID
	for {
		if o.Ready() {
			addr, err := x.engine.Address(ctx, a)
			ip, parseErr := netip.ParseAddr(addr)
			if err != nil || parseErr != nil || !ip.Is4() || !ip.IsPrivate() {
				r.Code = "ADDRESS_INVALID"
				return
			}
			// First resume after cutover must preserve the paused inbox cursor.
			cmd := t
			if t.Op == "resumeUpgrade" {
				cmd.Op = "restore"
			}
			status, busy := x.command(ctx, addr, cmd)
			if !busy {
				if status == "repo-drift" {
					r.Code = "REPO_DRIFT"
					return
				}
				if status == "repo-rollback" {
					r.Code = "REPO_ROLLED_BACK"
					return
				}
				if status == "" {
					r.Code = "WORKER_FAILED"
					return
				}
				r.Status = status
				r.Code = ""
				return
			}
		}
		if !x.wait(ctx) {
			return
		}
		o, e = x.engine.Observe(ctx, a)
		if e != nil || o.ContainerID != r.Container {
			return
		}
	}
}
func (x *executor) command(ctx context.Context, addr string, t task) (string, bool) {
	body := []byte(`{}`)
	switch t.Op {
	case "activate", "takeover", "repoApply", "replaceKey", "kbPolicy":
		body = t.Boot
	case "pause", "resume", "state", "restore", "repoProbe":
	default:
		return "", false
	}
	route := t.Op
	if route == "repoProbe" {
		route = "state"
	}
	req, e := http.NewRequestWithContext(ctx, "POST", "http://"+net.JoinHostPort(addr, "8080")+"/"+route, bytes.NewReader(body))
	if e != nil {
		return "", false
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+x.token)
	resp, e := x.http.Do(req)
	if e != nil {
		return "", false
	}
	defer resp.Body.Close()
	var reply struct {
		OK                                    bool
		RepoRolledBack                        bool
		PluginStatus                          string
		Status, Employee, Error               string
		KeyRevision, KBRevision, RepoRevision int
		RepositoryHashes                      []string
	}
	b, ok := bounded(resp.Body, 131072)
	if !ok || json.Unmarshal(b, &reply) != nil {
		return "", false
	}
	if (resp.StatusCode == 400 || resp.StatusCode == 409 || resp.StatusCode == 503) && !reply.OK && (reply.Error == "SLOT_BUSY" || reply.Error == "BUSY") {
		return "", true
	}
	if resp.StatusCode != 200 || !reply.OK {
		return "", false
	}
	if t.Op == "repoProbe" {
		var expected struct {
			Revision    int
			Hashes      []string
			ContainerID string
		}
		if json.Unmarshal(t.Boot, &expected) != nil || len(expected.Hashes) == 0 || reply.Employee != t.Employee || (reply.Status != "running" && reply.Status != "paused") {
			return "", false
		}
		if reply.RepoRevision != expected.Revision || len(expected.Hashes) != len(reply.RepositoryHashes) {
			return "repo-drift", false
		}
		for i, digest := range expected.Hashes {
			if len(digest) != 64 || digest != reply.RepositoryHashes[i] {
				return "repo-drift", false
			}
		}
		switch reply.PluginStatus {
		case "active":
			return "ready", false
		case "pending":
			return "verified", false
		}
		return "", false
	}
	if t.Op == "repoApply" && reply.RepoRolledBack {
		var before struct {
			Revision       int
			Employee       string
			PreviousHashes []string
		}
		if json.Unmarshal(t.Boot, &before) != nil || before.Employee != t.Employee || reply.Employee != t.Employee || reply.Status != "paused" || reply.RepoRevision != before.Revision || before.PreviousHashes == nil || len(before.PreviousHashes) != len(reply.RepositoryHashes) {
			return "", false
		}
		for i, hash := range before.PreviousHashes {
			if len(hash) != 64 || reply.RepositoryHashes[i] != hash {
				return "", false
			}
		}
		return "repo-rollback", false
	}
	if t.Op == "activate" || t.Op == "repoApply" {
		var expected struct{ Repository []struct{ SHA256 string } }
		if json.Unmarshal(t.Boot, &expected) != nil || len(expected.Repository) != len(reply.RepositoryHashes) {
			return "", false
		}
		for i, item := range expected.Repository {
			if len(item.SHA256) != 64 || item.SHA256 != reply.RepositoryHashes[i] {
				return "", false
			}
		}
	}
	if t.Op == "replaceKey" || t.Op == "kbPolicy" || t.Op == "repoApply" {
		if t.Op == "repoApply" {
			reply.KeyRevision = reply.RepoRevision
		}
		if t.Op == "kbPolicy" {
			reply.KeyRevision = reply.KBRevision
		}
		var req struct {
			Revision         int
			Tenant, Employee string
		}
		if json.Unmarshal(t.Boot, &req) != nil || req.Employee != t.Employee || reply.Status != "paused" || reply.KeyRevision != req.Revision+1 {
			return "", false
		}
	}
	switch reply.Status {
	case "running", "paused":
		if reply.Employee != t.Employee {
			return "", false
		}
	case "idle":
		if t.Op != "state" || reply.Employee != "" {
			return "", false
		}
	default:
		return "", false
	}
	return reply.Status, false
}
