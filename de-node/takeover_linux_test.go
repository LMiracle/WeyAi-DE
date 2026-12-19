package main

import (
	"fmt"
	"strings"
	"testing"
)

func TestTakeoverWire(t *testing.T) {
	payload := fmt.Sprintf(`{"ok":true,"nodeId":"dst","task":{"taskId":"one","employeeId":"e","assignmentId":"a","imageId":"sha256:%s","op":"takeover","boot":{"containerId":"%s","packet":{"targetNode":"dst","employee":"e","previousAssignment":"a","assignment":"b"}}}}`, strings.Repeat("a", 64), strings.Repeat("b", 64))
	if _, e := decodePoll([]byte(payload), "dst"); e != nil {
		t.Fatal(e)
	}
	for _, bad := range []string{strings.Replace(payload, "containerId", "path", 1), strings.Replace(payload, `"targetNode":"dst"`, `"targetNode":"other"`, 1)} {
		if _, e := decodePoll([]byte(bad), "dst"); e == nil {
			t.Fatal("invalid takeover")
		}
	}
}
