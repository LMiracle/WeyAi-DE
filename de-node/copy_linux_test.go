package main

import (
	"fmt"
	"strings"
	"testing"
)

func TestCopyWire(t *testing.T) {
	for _, op := range []string{"export", "import"} {
		payload := fmt.Sprintf(`{"ok":true,"nodeId":"src","task":{"taskId":"one","employeeId":"e","assignmentId":"a","imageId":"sha256:%s","op":"%s","boot":{"source":"src","target":"dst","key":"%s","containerId":"%s","migrationId":"%s"}}}`, strings.Repeat("a", 64), op, strings.Repeat("d", 64), strings.Repeat("b", 64), strings.Repeat("c", 32))
		if _, e := decodePoll([]byte(payload), "src"); e != nil {
			t.Fatal(e)
		}
		if _, e := decodePoll([]byte(strings.Replace(payload, "key", "path", 1)), "src"); e == nil {
			t.Fatal("invalid field")
		}
	}
}
