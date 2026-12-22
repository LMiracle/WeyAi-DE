//go:build linux

package engine

import (
	"encoding/json"
	"testing"
)

func TestRestoreFields53(t *testing.T) {
	a := Assignment{TenantID: "t", EmployeeID: "e", AssignmentID: "a"}
	expected := RestoreExpect{Owner: "o", Computer: "c", KeyRevision: 2, KBRevision: 3}
	makeState := func() map[string]any {
		return map[string]any{"status": "paused", "boot": map[string]any{"tenant": "t", "employee": "e", "assignment": "a", "owner": "o", "computer": "c"}, "keyRevision": json.Number("2"), "kbRevision": json.Number("3"), "cursor": json.Number("4")}
	}
	if compareRestoreState(a, expected, makeState(), makeState()) != "" {
		t.Fatal("identical rejected")
	}
	for field, want := range map[string]string{"assignment": "IDENTITY_DRIFT", "computer": "IDENTITY_DRIFT", "keyRevision": "AUTH_DRIFT", "kbRevision": "AUTH_DRIFT", "kbPolicy": "AUTH_DRIFT", "cursor": "CURSOR_DRIFT", "joinedCursors": "CURSOR_DRIFT", "extra": "CONTROL_DRIFT"} {
		old := makeState()
		if field == "assignment" || field == "computer" {
			old["boot"].(map[string]any)[field] = "changed"
		} else {
			old[field] = json.Number("0")
		}
		if got := compareRestoreState(a, expected, makeState(), old); got != want {
			t.Errorf("%s: %s", field, got)
		}
	}
	expected.KeyRevision++
	if compareRestoreState(a, expected, makeState(), makeState()) != "AUTH_DRIFT" {
		t.Fatal("stale server revision accepted")
	}
}
