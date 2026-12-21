//go:build linux

package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"time"
	"weyai/de-node/internal/engine"
	"weyai/de-node/internal/transfer"
)

type upgradeGrant struct{ ContainerID, Target, Snapshot string }
type deploymentPin struct{ Image, Generation, Container string }

func applyPayload(t task) (upgradeGrant, bool) {
	var b upgradeGrant
	ok := exactObject(t.Boot, "containerId", "target", "snapshot") && json.Unmarshal(t.Boot, &b) == nil && imageID.MatchString("sha256:"+b.ContainerID) && imageID.MatchString(b.Target) && b.Target != t.Image && len(b.Snapshot) == 32 && imageID.MatchString("sha256:"+b.Snapshot+b.Snapshot)
	return b, ok
}
func (n *nodeSession) pinFile(t task) string {
	prefix := ""
	if t.Tenant != "" {
		prefix = t.Tenant + "\x00"
	}
	k := sha256.Sum256([]byte(prefix + t.Employee + "\x00" + t.Assignment))
	return filepath.Join(n.dir.Name(), "deployment-"+hex.EncodeToString(k[:])+".json")
}
func (n *nodeSession) forEmployee(x *executor, t task) (*executor, error) {
	data, e := privateRead(n.pinFile(t), 2048)
	if errors.Is(e, os.ErrNotExist) {
		return x, nil
	}
	var p deploymentPin
	if e != nil || json.Unmarshal(data, &p) != nil || p.Image != t.Image {
		return nil, errTask
	}
	c, ok := x.engine.(*engine.Client)
	if !ok {
		return nil, errTask
	}
	next, e := c.Generation(p.Image, p.Generation)
	if e != nil {
		return nil, e
	}
	local := *x
	local.image = p.Image
	local.engine = next
	return &local, nil
}
func (n *nodeSession) applyUpgrade(ctx context.Context, x *executor, t task, id identity) receipt {
	r := receipt{ID: t.ID, Employee: t.Employee, Assignment: t.Assignment, Status: "failed", Code: "UPGRADE_UNKNOWN"}
	req, ok := applyPayload(t)
	if !ok {
		return r
	}
	var prior deploymentPin
	if raw, e := privateRead(n.pinFile(t), 2048); e == nil {
		if json.Unmarshal(raw, &prior) != nil {
			return r
		}
		if prior.Generation == t.ID && prior.Image == req.Target {
			r.Status = "upgraded"
			r.Container = prior.Container
			r.Code = ""
			return r
		}
		if prior.Container != req.ContainerID {
			return r
		}
	} else if !errors.Is(e, os.ErrNotExist) {
		return r
	}
	current, e := n.forEmployee(x, t)
	if e != nil || current.image != t.Image {
		return r
	}
	c, ok := current.engine.(*engine.Client)
	if !ok {
		return r
	}
	a := engine.Assignment{TenantID: id.Tenant, NodeID: id.Node, EmployeeID: t.Employee, AssignmentID: t.Assignment, ImageID: t.Image}
	scope := transfer.Scope{Tenant: id.Tenant, Employee: t.Employee, Source: id.Node, Target: req.Target, Assignment: t.Assignment, Migration: req.Snapshot + ":" + req.ContainerID + ":" + t.Image}
	sum := sha256.Sum256([]byte(scope.Migration))
	file := filepath.Join(n.dir.Name(), "snapshot-"+hex.EncodeToString(sum[:])+".sealed")
	secret, e := privateRead(filepath.Join(n.dir.Name(), "snapshot.key"), 32)
	if e != nil || len(secret) != 32 {
		return r
	}
	defer clear(secret)
	data, e := privateRead(file, 130<<20)
	if e != nil || transfer.Open(io.Discard, bytes.NewReader(data), secret, scope) != nil {
		r.Code = "SNAPSHOT_INVALID"
		return r
	}
	state := t
	state.Op = "state"
	state.Boot = nil
	if !c.StoppedForSnapshot(ctx, a, req.ContainerID) {
		if c.CheckReplacement(ctx, a, req.ContainerID, req.Target) != "" {
			return r
		}
		if got := current.execute(ctx, id, state); got.Status != "paused" || got.Container != req.ContainerID {
			return r
		}
		if _, e = c.StopPinned(ctx, a, req.ContainerID); e != nil {
			return r
		}
	}
	next, e := c.Generation(req.Target, t.ID)
	if e != nil {
		return r
	}
	b := a
	b.ImageID = req.Target
	replacement := *current
	replacement.engine = next
	replacement.image = req.Target
	state.Image = req.Target
	// A lost process may have left an already started candidate. Only inspect it, never re-import over it.
	candidate, err := next.Observe(ctx, b)
	if err != nil || !candidate.Running {
		candidate, err = next.PrepareDestination(ctx, b)
		if err != nil {
			return r
		}
		err = next.ImportSnapshot(ctx, b, candidate.ContainerID, bytes.NewReader(data), secret, scope)
		if err == nil {
			_, err = next.StartVerified(ctx, b, candidate.ContainerID)
		}
	}
	if err == nil {
		probe, cancel := context.WithTimeout(ctx, 50*time.Second)
		got := replacement.execute(probe, id, state)
		cancel()
		if got.Status == "paused" && got.Container == candidate.ContainerID && c.StoppedForSnapshot(ctx, a, req.ContainerID) {
			payload, _ := json.Marshal(deploymentPin{req.Target, t.ID, candidate.ContainerID})
			if n.commitFile(n.pinFile(t), payload) != nil {
				return r
			}
			r.Status = "upgraded"
			r.Container = got.Container
			r.Code = ""
			return r
		}
	}
	// Do not revive the original until the failed candidate is proven inactive.
	recoverCtx, cancel := context.WithTimeout(context.Background(), 65*time.Second)
	defer cancel()
	if next.FenceCandidate(recoverCtx, b, candidate.ContainerID) != nil {
		return r
	}
	if _, e = c.RestorePinned(recoverCtx, a, req.ContainerID); e != nil {
		return r
	}
	state.Image = t.Image
	if got := current.execute(recoverCtx, id, state); got.Status == "paused" && got.Container == req.ContainerID {
		r.Code = "ROLLED_BACK"
		r.Container = got.Container
	}
	return r
}
