//go:build linux

package engine

import (
	"archive/tar"
	"bytes"
	"context"
	"encoding/json"
	"io"
	"reflect"
	"weyai/de-node/internal/transfer"
)

type RestoreExpect struct {
	Owner, Computer         string
	KeyRevision, KBRevision int
}

func restoreControl(raw []byte) (map[string]any, error) {
	tr := tar.NewReader(bytes.NewReader(raw))
	for {
		h, err := tr.Next()
		if err != nil {
			return nil, ErrInvalid
		}
		if h.Name != "control.json" && h.Name != "./control.json" {
			continue
		}
		if h.Size > 4<<20 || h.Typeflag != tar.TypeReg {
			return nil, ErrInvalid
		}
		var obj map[string]any
		decoder := json.NewDecoder(tr)
		decoder.UseNumber()
		if decoder.Decode(&obj) != nil || decoder.Decode(new(any)) != io.EOF || obj["status"] != "paused" {
			return nil, ErrInvalid
		}
		return obj, nil
	}
}

func compareRestoreState(a Assignment, expected RestoreExpect, live, old map[string]any) string {
	b, ok := live["boot"].(map[string]any)
	prior, valid := old["boot"].(map[string]any)
	if !ok || !valid || b["tenant"] != a.TenantID || b["employee"] != a.EmployeeID || b["assignment"] != a.AssignmentID || b["owner"] != expected.Owner || b["computer"] != expected.Computer {
		return "IDENTITY_DRIFT"
	}
	for _, name := range []string{"tenant", "employee", "owner", "computer", "assignment", "workspace", "group", "direct", "nativeOwner"} {
		if !reflect.DeepEqual(b[name], prior[name]) {
			return "IDENTITY_DRIFT"
		}
	}
	for name, want := range map[string]int{"keyRevision": expected.KeyRevision, "kbRevision": expected.KBRevision} {
		value := int64(0)
		if x, found := live[name]; found {
			n, ok := x.(json.Number)
			if !ok {
				return "AUTH_DRIFT"
			}
			var err error
			value, err = n.Int64()
			if err != nil {
				return "AUTH_DRIFT"
			}
		}
		if value != int64(want) || !reflect.DeepEqual(live[name], old[name]) {
			return "AUTH_DRIFT"
		}
	}
	for _, name := range []string{"keyPin", "kbPolicy", "target"} {
		if !reflect.DeepEqual(live[name], old[name]) {
			return "AUTH_DRIFT"
		}
	}
	if !reflect.DeepEqual(b["profile"], prior["profile"]) {
		return "AUTH_DRIFT"
	}
	for _, name := range []string{"cursor", "joinedCursors"} {
		if !reflect.DeepEqual(live[name], old[name]) {
			return "CURSOR_DRIFT"
		}
	}
	if !reflect.DeepEqual(live, old) {
		return "CONTROL_DRIFT"
	}
	return ""
}

// Compare read-only Docker archives. No state change is authorized by this observation.
func (c *Client) AuditHistory(ctx context.Context, next *Client, a Assignment, original, candidate string, expected RestoreExpect, key, guard, history []byte, guardScope, historyScope transfer.Scope) string {
	if next.cfg.generation == "" || original == candidate || !fullID.MatchString(original) || !fullID.MatchString(candidate) {
		return "SOURCE_DRIFT"
	}
	compare := func(client *Client, id string, sealed []byte, scope transfer.Scope, drift string) (map[string]migrationEntry, map[string]any, string) {
		if !validScope(a, id, scope) || scope.Source != a.NodeID || scope.Assignment != a.AssignmentID || scope.Target != a.ImageID {
			return nil, nil, "IDENTITY_DRIFT"
		}
		var buf boundedStage
		if transfer.Open(&buf, bytes.NewReader(sealed), key, scope) != nil {
			return nil, nil, "SNAPSHOT_INVALID"
		}
		want, e := migrationManifest(buf.Bytes())
		if e != nil {
			return nil, nil, "SNAPSHOT_INVALID"
		}
		data, e := client.migrationArchive(ctx, id, nil)
		if e != nil {
			return nil, nil, "ARCHIVE_UNAVAILABLE"
		}
		got, e := migrationManifest(data)
		if e != nil || !reflect.DeepEqual(got, want) {
			return nil, nil, drift
		}
		ctl, e := restoreControl(data)
		if e != nil {
			return nil, nil, "CONTROL_DRIFT"
		}
		return got, ctl, ""
	}
	if obs, e := c.Observe(ctx, a); e != nil || obs.ContainerID != original || !obs.Ready() {
		return "SOURCE_DRIFT"
	}
	if id, e := next.VerifyInactive(ctx, a); e != nil || id != candidate {
		return "CANDIDATE_DRIFT"
	}
	live, control, code := compare(c, original, guard, guardScope, "SOURCE_CHANGED")
	if code != "" {
		return code
	}
	old, prior, code := compare(next, candidate, history, historyScope, "CANDIDATE_DRIFT")
	if code != "" {
		return code
	}
	if id, e := next.VerifyInactive(ctx, a); e != nil || id != candidate {
		return "CANDIDATE_DRIFT"
	}
	if code = compareRestoreState(a, expected, control, prior); code != "" && code != "CONTROL_DRIFT" {
		return code
	}
	for _, suffix := range []string{"", "-wal", "-journal"} {
		name := "employee/requests.sqlite" + suffix
		if live[name] != old[name] {
			return "LEDGER_DRIFT"
		}
	}
	if _, ok := live["employee/requests.sqlite"]; !ok {
		return "LEDGER_DRIFT"
	}
	return code
}
