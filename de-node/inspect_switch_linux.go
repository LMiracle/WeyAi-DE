//go:build linux

package main

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"weyai/de-node/internal/engine"
)

type switchProbe struct{ SwitchID, Original, Generation, Merged string }

func probePayload(t task) (switchProbe, bool) {
	var b switchProbe
	ok := exactObject(t.Boot, "switchId", "original", "generation", "merged") && json.Unmarshal(t.Boot, &b) == nil && taskID.MatchString(b.SwitchID) && taskID.MatchString(b.Generation) && imageID.MatchString("sha256:"+b.Original) && imageID.MatchString("sha256:"+b.Merged) && b.Original != b.Merged
	return b, ok
}

// Inspection is not a retry of restoreSwitch. Never create, fence or start a container here.
func (n *nodeSession) inspectSwitch(ctx context.Context, base *executor, t task, id identity) receipt {
	r := receipt{ID: t.ID, Employee: t.Employee, Assignment: t.Assignment, Status: "failed", Code: "SWITCH_UNKNOWN"}
	b, ok := probePayload(t)
	client, valid := base.engine.(*engine.Client)
	if !ok || !valid {
		return r
	}
	old := t
	old.ID = b.SwitchID
	raw, e := privateRead(n.checkpoint(old)+".switch", 2048)
	var prior deploymentPin
	if e != nil || json.Unmarshal(raw, &prior) != nil || prior.Image != t.Image || prior.Container != b.Original || prior.Generation == b.Generation {
		return r
	}
	source := client
	if prior.Generation != "" {
		source, e = client.Generation(t.Image, prior.Generation)
		if e != nil {
			return r
		}
	} else if base.image != t.Image {
		return r
	}
	dest, e := client.Generation(t.Image, b.Generation)
	if e != nil {
		return r
	}
	pin := deploymentPin{}
	saved, e := privateRead(n.pinFile(t), 2048)
	if errors.Is(e, os.ErrNotExist) && prior.Generation == "" {
		pin = prior
	} else if e != nil || json.Unmarshal(saved, &pin) != nil {
		return r
	}
	a := engine.Assignment{TenantID: id.Tenant, EmployeeID: t.Employee, NodeID: id.Node, AssignmentID: t.Assignment, ImageID: t.Image}
	active, other, expected, inactive := source, dest, b.Original, b.Merged
	if pin == (deploymentPin{t.Image, b.Generation, b.Merged}) {
		active, other, expected, inactive = dest, source, b.Merged, b.Original
	} else if pin != prior {
		return r
	}
	fenced := func() bool {
		if other.StoppedForSnapshot(ctx, a, inactive) {
			return true
		}
		if inactive != b.Merged {
			return false
		}
		got, err := other.VerifyInactive(ctx, a)
		return err == nil && got == inactive
	}
	if !fenced() {
		return r
	}
	obs, e := active.Observe(ctx, a)
	if e != nil || obs.ContainerID != expected || !obs.Ready() {
		return r
	}
	local := *base
	local.engine = active
	local.image = t.Image
	state := t
	state.Op = "state"
	state.Boot = nil
	got := local.execute(ctx, id, state)
	if got.Status != "paused" || got.Container != expected || !fenced() {
		return r
	}
	r.Status = "paused"
	r.Code = ""
	r.Container = expected
	return r
}
