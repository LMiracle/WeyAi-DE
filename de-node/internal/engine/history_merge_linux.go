//go:build linux

package engine

import (
	"archive/tar"
	"bytes"
	"context"
	"io"
	"reflect"
	"regexp"
	"strings"
	"weyai/de-node/internal/transfer"
)

// The learning outbox, request journal, boot credentials and routing always come from the guard.
var personal53 = regexp.MustCompile(`^employee/dsh-state/memos/[a-f0-9]{24}/personal-v2(/|$)`)

func historical53(name string) bool {
	return name == "employee/files" || strings.HasPrefix(name, "employee/files/") || personal53.MatchString(name)
}

func compose53(live, old []byte) ([]byte, error) {
	var result boundedStage
	w := tar.NewWriter(&result)
	want := map[string]migrationEntry{}
	for i, data := range [][]byte{live, old} {
		manifest, e := migrationManifest(data)
		if e != nil {
			return nil, e
		}
		if _, ok := manifest["employee/files"]; !ok {
			return nil, ErrInvalid
		}
		tr := tar.NewReader(bytes.NewReader(data))
		for {
			h, err := tr.Next()
			if err == io.EOF {
				break
			}
			if err != nil {
				return nil, err
			}
			name := strings.TrimSuffix(strings.TrimPrefix(h.Name, "./"), "/")
			if h.Name == "./" {
				name = "."
			}
			if historical53(name) != (i == 1) {
				continue
			}
			if i == 1 && personal53.MatchString(name) {
				scope := strings.Split(name, "/")[3]
				if _, ok := want["employee/dsh-state/memos/"+scope]; !ok {
					return nil, ErrConflict
				}
			}
			want[name] = manifest[name]
			if err = w.WriteHeader(h); err != nil {
				return nil, err
			}
			if _, err = io.Copy(w, tr); err != nil {
				return nil, err
			}
		}
	}
	if e := w.Close(); e != nil {
		return nil, e
	}
	got, e := migrationManifest(result.Bytes())
	if e != nil || !reflect.DeepEqual(got, want) {
		return nil, ErrConflict
	}
	return result.Bytes(), nil
}

// A fresh generation is never started. Replay verifies the same volume rather than overlaying it.
func (c *Client) MergeHistory(ctx context.Context, stage *Client, a Assignment, original, candidate, generation string, expected RestoreExpect, key, guard, history []byte, gs, hs transfer.Scope) (string, string) {
	audit := func() string {
		return c.AuditHistory(ctx, stage, a, original, candidate, expected, key, guard, history, gs, hs)
	}
	switch code := audit(); code {
	case "", "CURSOR_DRIFT", "CONTROL_DRIFT", "LEDGER_DRIFT":
	default:
		return "", code
	}
	var live, old boundedStage
	if transfer.Open(&live, bytes.NewReader(guard), key, gs) != nil || transfer.Open(&old, bytes.NewReader(history), key, hs) != nil {
		return "", "SNAPSHOT_INVALID"
	}
	ctl, e := restoreControl(live.Bytes())
	if e != nil || compareRestoreState(a, expected, ctl, ctl) != "" {
		return "", "AUTH_DRIFT"
	}
	base, e := migrationManifest(live.Bytes())
	if e != nil {
		return "", "SNAPSHOT_INVALID"
	}
	if _, ok := base["employee/requests.sqlite"]; !ok {
		return "", "LEDGER_DRIFT"
	}
	data, e := compose53(live.Bytes(), old.Bytes())
	if e != nil {
		return "", "MERGE_INVALID"
	}
	if generation == stage.cfg.generation || generation == c.cfg.generation {
		return "", "DESTINATION_CONFLICT"
	}
	next, e := c.Generation(a.ImageID, generation)
	if e != nil {
		return "", "DESTINATION_CONFLICT"
	}
	dest, e := next.PrepareDestination(ctx, a)
	if e != nil || dest.ContainerID == original || dest.ContainerID == candidate {
		return "", "DESTINATION_CONFLICT"
	}
	if e = next.importPinned(ctx, a, dest.ContainerID, bytes.NewReader(data)); e != nil {
		return "", "MERGE_IMPORT_FAILED"
	}
	switch code := audit(); code {
	case "", "CURSOR_DRIFT", "CONTROL_DRIFT", "LEDGER_DRIFT":
	default:
		return "", code
	}
	if id, e := next.VerifyInactive(ctx, a); e != nil || id != dest.ContainerID {
		return "", "CANDIDATE_DRIFT"
	}
	return dest.ContainerID, ""
}

// Verify the exact merged manifest without re-importing into a possibly changed destination.
func (c *Client) CheckSwitch(ctx context.Context, next *Client, a Assignment, source, dest string, key, guard, history []byte, gs, hs transfer.Scope) string {
	var current, old boundedStage
	if transfer.Open(&current, bytes.NewReader(guard), key, gs) != nil || transfer.Open(&old, bytes.NewReader(history), key, hs) != nil {
		return "SNAPSHOT_INVALID"
	}
	merged, e := compose53(current.Bytes(), old.Bytes())
	if e != nil {
		return "MERGE_INVALID"
	}
	matches := func(client *Client, id string, data []byte) bool {
		actual, e := client.migrationArchive(ctx, id, nil)
		if e != nil {
			return false
		}
		got, e := migrationManifest(actual)
		if e != nil {
			return false
		}
		want, e := migrationManifest(data)
		return e == nil && reflect.DeepEqual(got, want)
	}
	if !matches(c, source, current.Bytes()) {
		return "SOURCE_CHANGED"
	}
	if id, e := next.VerifyInactive(ctx, a); e != nil || id != dest || !matches(next, dest, merged) {
		return "CANDIDATE_DRIFT"
	}
	return ""
}
