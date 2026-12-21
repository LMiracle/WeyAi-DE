package engine

import (
	"bytes"
	"context"
	"io"
	"weyai/de-node/internal/transfer"
)

func (c *Client) StopPinned(ctx context.Context, a Assignment, id string) (Observation, error) {
	if !fullID.MatchString(id) {
		return Observation{}, ErrInvalid
	}
	return c.migrationTransition(ctx, a, true, id)
}

// PrepareDestination never starts a process. An existing volume must pass
// the same ownership checks and the subsequent full archive comparison.
func (c *Client) PrepareDestination(ctx context.Context, a Assignment) (Observation, error) {
	var zero Observation
	p, e := c.prepare(ctx, a)
	if e != nil {
		return zero, e
	}
	m, e := c.migrationInspect(ctx, p, "")
	if e == ErrNotFound {
		if e = c.checkVolume(ctx, p, true); e != nil {
			return zero, e
		}
		p.host.RestartPolicy.Name = "no"
		req := map[string]any{"Image": a.ImageID, "User": "10001:10001", "Env": c.env, "Labels": p.labels, "HostConfig": p.host}
		var result struct{ ID string }
		if e = c.call(ctx, "POST", "/containers/create?name="+p.name, req, &result); e != nil {
			return zero, e
		}
		if !fullID.MatchString(result.ID) {
			return zero, ErrConflict
		}
		m, e = c.migrationInspect(ctx, p, result.ID)
	}
	if e != nil {
		return zero, e
	}
	if !m.fenced || m.Running || m.Status != "created" {
		return zero, ErrConflict
	}
	return m.Observation, nil
}

func validScope(a Assignment, id string, s transfer.Scope) bool {
	return fullID.MatchString(id) && s.Source != s.Target && a.TenantID == s.Tenant && a.EmployeeID == s.Employee
}
func (c *Client) ExportEncrypted(ctx context.Context, a Assignment, id string, dst io.Writer, key []byte, s transfer.Scope) error {
	if !validScope(a, id, s) || s.Source != a.NodeID || s.Assignment != a.AssignmentID {
		return ErrInvalid
	}
	var b bytes.Buffer
	if e := c.archivePinned(ctx, a, id, &b); e != nil {
		return e
	}
	return transfer.Seal(dst, &b, key, s)
}

type boundedStage struct{ bytes.Buffer }

func (b *boundedStage) Write(p []byte) (int, error) {
	if len(p) > migrationMaxBytes-b.Len() {
		return 0, ErrInvalid
	}
	return b.Buffer.Write(p)
}

// No Docker write until authentication of the final record and EOF.
func (c *Client) ImportEncrypted(ctx context.Context, a Assignment, id string, src io.Reader, key []byte, s transfer.Scope) error {
	if !validScope(a, id, s) || s.Target != a.NodeID {
		return ErrInvalid
	}
	var b boundedStage
	if e := transfer.Open(&b, src, key, s); e != nil {
		return e
	}
	return c.importPinned(ctx, a, id, &b.Buffer)
}

// ImportSnapshot authenticates a local image transition, never a cross-node transfer.
func (c *Client) ImportSnapshot(ctx context.Context, a Assignment, id string, src io.Reader, key []byte, s transfer.Scope) error {
	if c.cfg.generation == "" || !validScope(a, id, s) || s.Source != a.NodeID || s.Target != a.ImageID || s.Assignment != a.AssignmentID {
		return ErrInvalid
	}
	var b boundedStage
	if e := transfer.Open(&b, src, key, s); e != nil {
		return e
	}
	return c.importPinned(ctx, a, id, &b.Buffer)
}
