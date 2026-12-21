//go:build linux

package main

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"os"
	"path/filepath"
	"syscall"
	"time"
	"weyai/de-node/internal/engine"
	"weyai/de-node/internal/transfer"
)

// An operation retry uses the same immutable encrypted snapshot. Node-local
// snapshot key is separate from registration, IM, model and transport keys.
func (n *nodeSession) snapshotKey() ([]byte, error) {
	file := filepath.Join(n.dir.Name(), "snapshot.key")
	key, err := privateRead(file, 32)
	if errors.Is(err, os.ErrNotExist) {
		key = make([]byte, 32)
		if _, err = rand.Read(key); err != nil {
			return nil, err
		}
		if err = n.commitFile(file, key); err != nil {
			return nil, err
		}
		key, err = privateRead(file, 32)
	}
	if err != nil || len(key) != 32 {
		return nil, errTask
	}
	return key, nil
}
func (n *nodeSession) coldSnapshot(ctx context.Context, x *executor, t task, scopeID identity) receipt {
	r := receipt{ID: t.ID, Employee: t.Employee, Assignment: t.Assignment, Status: "failed", Code: "SOURCE_DRIFT"}
	req, ok := checkPayload(t)
	c, valid := x.engine.(*engine.Client)
	if !valid || !ok || x.image != t.Image {
		return r
	}
	a := engine.Assignment{TenantID: scopeID.Tenant, NodeID: scopeID.Node, EmployeeID: t.Employee, AssignmentID: t.Assignment, ImageID: t.Image}
	scope := transfer.Scope{Tenant: a.TenantID, Employee: t.Employee, Source: a.NodeID, Target: req.Target, Assignment: t.Assignment, Migration: t.ID + ":" + req.ContainerID + ":" + t.Image}
	digest := sha256.Sum256([]byte(scope.Migration))
	path := filepath.Join(n.dir.Name(), "snapshot-"+hex.EncodeToString(digest[:])+".sealed")
	key, err := n.snapshotKey()
	if err != nil {
		r.Code = "SNAPSHOT_KEY"
		return r
	}
	defer clear(key)
	existing, err := privateRead(path, 130<<20)
	fresh := errors.Is(err, os.ErrNotExist)
	if !fresh && err != nil {
		r.Code = "SNAPSHOT_STORAGE"
		return r
	}
	if fresh {
		var st syscall.Statfs_t
		if syscall.Statfs(n.dir.Name(), &st) != nil || st.Bavail*uint64(st.Bsize) < 150<<20 {
			r.Code = "SNAPSHOT_SPACE"
			return r
		}
	}
	// Verify pinned container and paused application before stopping it. On a
	// replay the container can already be fenced by this operation.
	if obs, e := c.Observe(ctx, a); e == nil {
		if obs.ContainerID != req.ContainerID || !obs.Ready() {
			return r
		}
		state := t
		state.Op = "state"
		state.Boot = nil
		if got := x.execute(ctx, scopeID, state); got.Container != req.ContainerID || got.Status != "paused" {
			r.Code = "NOT_PAUSED"
			return r
		}
	} else if !c.StoppedForSnapshot(ctx, a, req.ContainerID) {
		return r
	}
	if _, err = c.StopPinned(ctx, a, req.ContainerID); err != nil {
		return r
	}
	r.Container = req.ContainerID
	r.Code = "SNAPSHOT_INVALID"
	if fresh {
		var buf bytes.Buffer
		if c.ExportEncrypted(ctx, a, req.ContainerID, &buf, key, scope) == nil && n.commitFile(path, buf.Bytes()) == nil {
			existing, err = privateRead(path, 130<<20)
		}
	}
	good := err == nil && len(existing) > 0 && transfer.Open(io.Discard, bytes.NewReader(existing), key, scope) == nil
	restoreCtx, cancel := context.WithTimeout(context.Background(), 65*time.Second)
	defer cancel()
	if _, err = c.RestorePinned(restoreCtx, a, req.ContainerID); err != nil {
		r.Code = "RESTORE_FAILED"
		return r
	}
	state := t
	state.Op = "state"
	state.Boot = nil
	if got := x.execute(restoreCtx, scopeID, state); got.Container != req.ContainerID || got.Status != "paused" {
		r.Code = "RESTORE_FAILED"
		return r
	}
	if good {
		r.Status = "snapshotted"
		r.Code = ""
	}
	return r
}
