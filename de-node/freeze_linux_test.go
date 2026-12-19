package main

import (
	"fmt"
	"strings"
	"testing"
)

func TestFreezeWire(t *testing.T) {
	payload := fmt.Sprintf(`{"ok":true,"nodeId":"src","task":{"taskId":"one","employeeId":"e","assignmentId":"a","imageId":"sha256:%s","op":"freeze","boot":{"containerId":"%s","migrationId":"%s"}}}`, strings.Repeat("a", 64), strings.Repeat("b", 64), strings.Repeat("c", 32))
	if _, e := decodePoll([]byte(payload), "src"); e != nil {
		t.Fatal(e)
	}
	for _, bad := range []string{strings.Replace(payload, "containerId", "path", 1), strings.Replace(payload, strings.Repeat("b", 64), "short", 1), strings.Replace(payload, `"migrationId":`, `"extra":1,"migrationId":`, 1)} {
		if _, e := decodePoll([]byte(bad), "src"); e == nil {
			t.Fatal("bad freeze accepted")
		}
	}
}
