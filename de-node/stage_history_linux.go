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
	"regexp"
	"syscall"
	"time"
	"weyai/de-node/internal/engine"
	"weyai/de-node/internal/transfer"
)

type stageGrant struct {
	Merged, Generation                                                                     string
	Snapshot, Protection, Original, ContainerID, Target, Stage, Candidate, Computer, Owner string
	KeyRevision, KBRevision                                                                int
}

func stagePayload(t task) (stageGrant, bool) {
	var b stageGrant
	valid := regexp.MustCompile(`^[a-f0-9]{32}$`)
	fields := []string{"snapshot", "protection", "original", "containerId", "target"}
	if json.Unmarshal(t.Boot, &b) != nil {
		return b, false
	}
	if t.Op == "restoreAudit" || t.Op == "restoreMerge" || t.Op == "restoreSwitch" {
		if t.Op == "restoreSwitch" {
			fields = append(fields, "merged", "generation")
			if !valid.MatchString(b.Generation) || !imageID.MatchString("sha256:"+b.Merged) || b.Generation == b.Stage || b.Merged == b.Original || b.Merged == b.Candidate {
				return b, false
			}
		}
		fields = append(fields, "stage", "candidate", "computer", "owner", "keyRevision", "kbRevision")
		if !valid.MatchString(b.Stage) || !imageID.MatchString("sha256:"+b.Candidate) || b.Owner == "" || b.Computer == "" || b.KeyRevision < 0 || b.KBRevision < 0 {
			return b, false
		}
	}
	ok := exactObject(t.Boot, fields...) && valid.MatchString(b.Snapshot) && valid.MatchString(b.Protection) && b.Snapshot != b.Protection && imageID.MatchString("sha256:"+b.ContainerID) && imageID.MatchString("sha256:"+b.Original) && imageID.MatchString(b.Target)
	return b, ok
}

// Import only. No pin change, no start and no write to the active volume.
func (n *nodeSession) stageHistory(ctx context.Context, x, base *executor, t task, id identity) receipt {
	r := receipt{ID: t.ID, Employee: t.Employee, Assignment: t.Assignment, Status: "failed", Code: "SOURCE_DRIFT"}
	b, ok := stagePayload(t)
	c, valid := x.engine.(*engine.Client)
	if !ok || !valid || x.image != t.Image {
		return r
	}
	a := engine.Assignment{TenantID: id.Tenant, EmployeeID: t.Employee, NodeID: id.Node, AssignmentID: t.Assignment, ImageID: t.Image}
	paused := func() bool {
		state := t
		state.Op = "state"
		state.Boot = nil
		got := x.execute(ctx, id, state)
		return got.Status == "paused" && got.Container == b.Original
	}
	journal := n.checkpoint(t) + ".switch"
	if t.Op == "restoreSwitch" {
		raw, err := privateRead(journal, 2048)
		if err == nil {
			r.Code = "SWITCH_UNKNOWN"
			var prior deploymentPin
			if json.Unmarshal(raw, &prior) != nil || prior.Container != b.Original || prior.Image != t.Image {
				return r
			}
			var pin deploymentPin
			saved, readErr := privateRead(n.pinFile(t), 2048)
			if readErr == nil {
				if json.Unmarshal(saved, &pin) != nil {
					return r
				}
			} else if !errors.Is(readErr, os.ErrNotExist) || prior.Generation != "" {
				return r
			}
			source, valid := base.engine.(*engine.Client)
			if !valid {
				return r
			}
			if prior.Generation != "" {
				source, err = c.Generation(t.Image, prior.Generation)
				if err != nil {
					return r
				}
			}
			state := t
			state.Op = "state"
			state.Boot = nil
			if pin == (deploymentPin{t.Image, b.Generation, b.Merged}) {
				// A durable pin is a commit point, not permission to start either instance.
				if !source.StoppedForSnapshot(ctx, a, b.Original) {
					return r
				}
				got := x.execute(ctx, id, state)
				if got.Status == "paused" && got.Container == b.Merged && source.StoppedForSnapshot(ctx, a, b.Original) {
					r.Status = "paused"
					r.Container = b.Merged
					r.Code = ""
				}
				return r
			}
			if readErr == nil && pin != prior {
				return r
			}
			dest, e := c.Generation(t.Image, b.Generation)
			if e != nil || dest.FenceCandidate(ctx, a, b.Merged) != nil {
				return r
			}
			if source.StoppedForSnapshot(ctx, a, b.Original) {
				if _, e = source.RestorePinned(ctx, a, b.Original); e != nil {
					return r
				}
			}
			if paused() {
				r.Code = "ROLLED_BACK"
			}
			return r
		}
		if !errors.Is(err, os.ErrNotExist) || c.StoppedForSnapshot(ctx, a, b.Original) {
			r.Code = "SWITCH_UNKNOWN"
			return r
		}
	}
	if !paused() {
		return r
	}
	var disk syscall.Statfs_t
	if syscall.Statfs(n.dir.Name(), &disk) != nil || disk.Bavail*uint64(disk.Bsize) < 256<<20 {
		r.Code = "SNAPSHOT_SPACE"
		return r
	}
	key, err := privateRead(filepath.Join(n.dir.Name(), "snapshot.key"), 32)
	if err != nil || len(key) != 32 {
		r.Code = "SNAPSHOT_KEY"
		return r
	}
	defer clear(key)
	read := func(sid, container, target string) (transfer.Scope, []byte) {
		scope := transfer.Scope{Tenant: id.Tenant, Employee: t.Employee, Source: id.Node, Target: target, Assignment: t.Assignment, Migration: sid + ":" + container + ":" + t.Image}
		hash := sha256.Sum256([]byte(scope.Migration))
		path := filepath.Join(n.dir.Name(), "snapshot-"+hex.EncodeToString(hash[:])+".sealed")
		data, e := privateRead(path, 130<<20)
		if e != nil || transfer.Open(io.Discard, bytes.NewReader(data), key, scope) != nil {
			return scope, nil
		}
		return scope, data
	}
	guardScope, guard := read(b.Protection, b.Original, t.Image)
	if guard == nil {
		r.Code = "PROTECTION_INVALID"
		return r
	}
	scope, history := read(b.Snapshot, b.ContainerID, b.Target)
	if history == nil {
		r.Code = "SNAPSHOT_INVALID"
		return r
	}
	generation := t.ID
	if t.Op == "restoreAudit" || t.Op == "restoreMerge" || t.Op == "restoreSwitch" {
		generation = b.Stage
	}
	next, err := c.Generation(t.Image, generation)
	if err != nil {
		return r
	}
	if t.Op == "restoreAudit" || t.Op == "restoreMerge" || t.Op == "restoreSwitch" {
		expected := engine.RestoreExpect{Owner: b.Owner, Computer: b.Computer, KeyRevision: b.KeyRevision, KBRevision: b.KBRevision}
		if t.Op == "restoreSwitch" {
			switch code := c.AuditHistory(ctx, next, a, b.Original, b.Candidate, expected, key, guard, history, guardScope, scope); code {
			case "", "CURSOR_DRIFT", "CONTROL_DRIFT", "LEDGER_DRIFT":
			default:
				r.Code = code
				return r
			}
			dest, e := c.Generation(t.Image, b.Generation)
			if e != nil {
				return r
			}
			if code := c.CheckSwitch(ctx, dest, a, b.Original, b.Merged, key, guard, history, guardScope, scope); code != "" {
				r.Code = code
				return r
			}
			if !paused() {
				return r
			}
			prior := deploymentPin{Image: t.Image, Container: b.Original}
			if raw, readErr := privateRead(n.pinFile(t), 2048); readErr == nil {
				if json.Unmarshal(raw, &prior) != nil || prior.Container != b.Original || prior.Image != t.Image || prior.Generation == "" {
					return r
				}
			} else if !errors.Is(readErr, os.ErrNotExist) {
				return r
			}
			record, _ := json.Marshal(prior)
			if n.commitFile(journal, record) != nil {
				return r
			}
			r.Code = "SWITCH_UNKNOWN"
			if _, e = c.StopPinned(ctx, a, b.Original); e != nil {
				return r
			}
			state := t
			state.Op = "state"
			state.Boot = nil
			if code := c.CheckSwitch(ctx, dest, a, b.Original, b.Merged, key, guard, history, guardScope, scope); code == "" && c.StoppedForSnapshot(ctx, a, b.Original) {
				if _, e = dest.StartVerified(ctx, a, b.Merged); e == nil {
					replacement := *x
					replacement.engine = dest
					probe, cancel := context.WithTimeout(ctx, 50*time.Second)
					got := replacement.execute(probe, id, state)
					cancel()
					if got.Status == "paused" && got.Container == b.Merged && c.StoppedForSnapshot(ctx, a, b.Original) {
						pin, _ := json.Marshal(deploymentPin{t.Image, b.Generation, b.Merged})
						if n.commitFile(n.pinFile(t), pin) != nil {
							return r
						}
						r.Status = "paused"
						r.Code = ""
						r.Container = b.Merged
						return r
					}
				}
			}
			recovery, stop := context.WithTimeout(context.Background(), 70*time.Second)
			defer stop()
			if dest.FenceCandidate(recovery, a, b.Merged) != nil {
				return r
			}
			if _, e = c.RestorePinned(recovery, a, b.Original); e != nil {
				return r
			}
			if got := x.execute(recovery, id, state); got.Status == "paused" && got.Container == b.Original {
				r.Code = "ROLLED_BACK"
			}
			return r
		}
		if t.Op == "restoreMerge" {
			dest, code := c.MergeHistory(ctx, next, a, b.Original, b.Candidate, t.ID, expected, key, guard, history, guardScope, scope)
			if code != "" {
				r.Code = code
				return r
			}
			if !paused() {
				return r
			}
			r.Status = "verified"
			r.Code = ""
			r.Container = dest
			return r
		}
		if code := c.AuditHistory(ctx, next, a, b.Original, b.Candidate, expected, key, guard, history, guardScope, scope); code != "" {
			r.Code = code
			return r
		}
		if !paused() {
			return r
		}
		r.Status = "verified"
		r.Code = ""
		r.Container = b.Candidate
		return r
	}
	dest, err := next.PrepareDestination(ctx, a)
	if err != nil || dest.ContainerID == b.Original || dest.ContainerID == b.ContainerID {
		r.Code = "DESTINATION_CONFLICT"
		return r
	}
	if err = next.ImportSnapshot(ctx, a, dest.ContainerID, bytes.NewReader(history), key, scope); err != nil {
		r.Code = "HISTORY_IMPORT_FAILED"
		return r
	}
	if got, e := next.VerifyInactive(ctx, a); e != nil || got != dest.ContainerID || !paused() {
		return r
	}
	r.Status = "verified"
	r.Code = ""
	r.Container = dest.ContainerID
	return r
}
