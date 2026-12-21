package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"weyai/de-node/internal/engine"
)

func TestPoolPolicyReload(t *testing.T) {
	p := localPolicy{Limits: engine.Limits{NanoCPUs: 1000000000, Memory: 1073741824, PidsLimit: 256}}
	file := filepath.Join(t.TempDir(), "policy")
	b, e := json.Marshal(p)
	if e != nil {
		t.Fatal(e)
	}
	if e = os.WriteFile(file, b, 0600); e != nil {
		t.Fatal(e)
	}
	q, e := readPolicy(file)
	if e != nil || p.Limits != q.Limits {
		t.Fatal("stored policy rejected", e)
	}
}
