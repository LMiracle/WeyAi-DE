//go:build linux

package engine

import (
	"context"
	"reflect"
	"strings"
)

// CheckReplacement is read-only. A successful probe never authorizes a cutover.
func (c *Client) CheckReplacement(ctx context.Context, a Assignment, expected, target string) string {
	if !fullID.MatchString(expected) || !strings.HasPrefix(target, "sha256:") || !fullID.MatchString(strings.TrimPrefix(target, "sha256:")) || target == a.ImageID {
		return "INVALID_TARGET"
	}
	current, err := c.Observe(ctx, a)
	if err != nil || current.ContainerID != expected || !current.Ready() {
		return "SOURCE_DRIFT"
	}
	return c.inspectTarget(ctx, target)
}

// CheckMigrationImage accepts only the image fixed by the local execution policy.
func (c *Client) CheckMigrationImage(ctx context.Context, image string) string {
	if image != c.cfg.ImageID {
		return "NODE_IMAGE_DRIFT"
	}
	return c.inspectTarget(ctx, image)
}
func (c *Client) inspectTarget(ctx context.Context, target string) string {
	var img struct {
		ID, Os, Architecture string
		Config               worker
	}
	err := c.call(ctx, "GET", "/images/"+target+"/json", nil, &img)
	if err == ErrNotFound {
		return "TARGET_MISSING"
	}
	if err != nil {
		return "ENGINE_FAILED"
	}
	cfg := img.Config
	_, data := cfg.Volumes["/data"]
	if img.ID != target || img.Os != "linux" || img.Architecture != "amd64" || cfg.User != "10001:10001" || !data || len(cfg.Volumes) != 1 || len(cfg.Healthcheck.Test) == 0 || cfg.Healthcheck.Test[0] == "NONE" || !reflect.DeepEqual(cfg.Entrypoint, []string{"/usr/bin/python3", "-B", "de-client/enterprise16/worker16.py"}) {
		return "TARGET_INCOMPATIBLE"
	}
	for _, value := range cfg.Env {
		if strings.HasPrefix(value, "DE_") {
			return "TARGET_INCOMPATIBLE"
		}
	}
	return ""
}

// Stage only a stopped candidate. Neither live traffic nor a write-capable
// process may be switched until the controller confirms the snapshot.
func (c *Client) replacementPlans(ctx context.Context, a Assignment, source, target string) (*Client, plan, plan, error) {
	var z plan
	if !fullID.MatchString(source) || len(target) != 71 || !strings.HasPrefix(target, "sha256:") || !fullID.MatchString(target[7:]) || target == a.ImageID {
		return nil, z, z, ErrInvalid
	}
	old, err := c.prepare(ctx, a)
	if err != nil {
		return nil, z, z, err
	}
	m, err := c.migrationInspect(ctx, old, source)
	if err != nil || !m.exited() || !m.fenced {
		return nil, z, z, ErrConflict
	}
	if c.inspectTarget(ctx, target) != "" {
		return nil, z, z, ErrConflict
	}
	next := *c
	next.cfg.ImageID = target
	a.ImageID = target
	p, err := next.prepare(ctx, a)
	if err != nil {
		return nil, z, z, err
	}
	if p.volume != old.volume || next.checkVolume(ctx, p, false) != nil {
		return nil, z, z, ErrConflict
	}
	p.name += "-stage-" + source[:16] + "-" + target[7:23]
	return &next, old, p, nil
}
func (c *Client) StageReplacement(ctx context.Context, a Assignment, source, target string) (Observation, error) {
	var zero Observation
	next, old, p, err := c.replacementPlans(ctx, a, source, target)
	if err != nil {
		return zero, err
	}
	m, err := next.migrationInspect(ctx, p, "")
	if err == ErrNotFound {
		p.host.RestartPolicy.Name = "no"
		req := map[string]any{"Image": target, "User": "10001:10001", "Env": next.env, "Labels": p.labels, "HostConfig": p.host}
		var created struct{ ID string }
		if err = next.call(ctx, "POST", "/containers/create?name="+p.name, req, &created); err != nil {
			return zero, err
		}
		if !fullID.MatchString(created.ID) {
			return zero, ErrConflict
		}
		m, err = next.migrationInspect(ctx, p, created.ID)
	}
	if err != nil || m.Status != "created" || m.Running || !m.fenced {
		return zero, ErrConflict
	}
	before, err := c.migrationInspect(ctx, old, source)
	if err != nil || !before.exited() || !before.fenced {
		return zero, ErrConflict
	}
	return m.Observation, nil
}

// AbortReplacement cannot roll back after the candidate has ever run.
func (c *Client) AbortReplacement(ctx context.Context, a Assignment, source, target, staged string) (Observation, error) {
	var zero Observation
	if !fullID.MatchString(staged) || source == staged {
		return zero, ErrInvalid
	}
	next, _, p, err := c.replacementPlans(ctx, a, source, target)
	if err != nil {
		return zero, err
	}
	m, err := next.migrationInspect(ctx, p, staged)
	if err != nil || m.Status != "created" || m.Running || !m.fenced {
		return zero, ErrConflict
	}
	// No force, no volume deletion. A concurrent start must fail closed.
	if err = next.call(ctx, "DELETE", "/containers/"+staged+"?force=false&v=false", nil, nil); err != nil {
		return zero, err
	}
	var check inspection
	if next.call(ctx, "GET", "/containers/"+p.name+"/json", nil, &check) != ErrNotFound {
		return zero, ErrConflict
	}
	return c.RestorePinned(ctx, a, source)
}
func (c *Client) StoppedForSnapshot(ctx context.Context, a Assignment, id string) bool {
	if !fullID.MatchString(id) {
		return false
	}
	p, e := c.prepare(ctx, a)
	if e != nil {
		return false
	}
	m, e := c.migrationInspect(ctx, p, id)
	return e == nil && m.fenced && m.exited()
}

// Replacement volumes are isolated so a failed startup cannot mutate the previous data.
func (c *Client) Generation(target, generation string) (*Client, error) {
	if len(generation) != 32 || !fullID.MatchString(generation+generation) || len(target) != 71 || !strings.HasPrefix(target, "sha256:") || !fullID.MatchString(target[7:]) {
		return nil, ErrInvalid
	}
	next := *c
	next.cfg.ImageID = target
	next.cfg.generation = generation
	return &next, nil
}
func (c *Client) FenceCandidate(ctx context.Context, a Assignment, id string) error {
	p, e := c.prepare(ctx, a)
	if e != nil {
		return e
	}
	m, e := c.migrationInspect(ctx, p, id)
	if e != nil {
		return e
	}
	if !m.fenced {
		if e = c.call(ctx, "POST", "/containers/"+id+"/update", map[string]any{"RestartPolicy": map[string]string{"Name": "no"}}, nil); e != nil {
			return e
		}
	}
	if m.Running {
		if e = c.call(ctx, "POST", "/containers/"+id+"/stop?t=10", nil, nil); e != nil {
			return e
		}
	}
	m, e = c.migrationInspect(ctx, p, id)
	if e != nil || !m.fenced || m.Running || (m.Status != "exited" && m.Status != "created") {
		return ErrConflict
	}
	return nil
}
