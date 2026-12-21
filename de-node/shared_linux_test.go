package main

import (
	"fmt"
	"strings"
	"testing"
)

func TestSharedWire(t *testing.T) {
	tenant := strings.Repeat("a", 32)
	packet := fmt.Sprintf(`{"ok":true,"nodeId":"node","task":{"taskId":"job","employeeId":"e","assignmentId":"a","imageId":"sha256:%s","op":"state","tenantId":"%s"}}`, strings.Repeat("1", 64), tenant)
	if _, e := decodePoll([]byte(packet), "node"); e != nil {
		t.Fatal(e)
	}
	for _, v := range []string{"", "../other", "a", "null"} {
		if _, e := decodePoll([]byte(strings.Replace(packet, tenant, v, 1)), "node"); e == nil {
			t.Fatal("invalid tenant accepted")
		}
	}
}
