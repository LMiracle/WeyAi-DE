//go:build linux

package engine

import (
	"bytes"
	"context"
	"crypto/rand"
	"os"
	"os/exec"
	"strings"
	"testing"
	"time"
	"weyai/de-node/internal/transfer"
)

func TestLocalMigration(t *testing.T) {
	n := os.Getenv("DE_QA_NET")
	if n == "" {
		t.Skip("disposable Docker only")
	}
	if !strings.HasPrefix(n, "denodeqa-") {
		t.Fatal("scope")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 100*time.Second)
	defer cancel()
	cfg := Config{Socket: "/var/run/docker.sock", NodeID: n, TenantID: "isolated", Network: n, ImageID: os.Getenv("DE_QA_IMAGE"), SlotWrapPath: os.Getenv("DE_QA_WRAP"), Limits: Limits{NanoCPUs: 1000000000, Memory: 512 << 20, PidsLimit: 128}, Env: map[string]string{"DE_INTERNAL_TOKEN": "isolated-worker-key-000000000000000000", "DE_MODEL_URL": "http://model:11434", "DE_IM_URL": "http://im:8080"}}
	a := Assignment{TenantID: cfg.TenantID, NodeID: n, ImageID: cfg.ImageID, EmployeeID: "demo", AssignmentID: "a"}
	src, e := New(cfg)
	if e != nil {
		t.Fatal(e)
	}
	o, e := src.Ensure(ctx, a)
	if e != nil {
		t.Fatal(e)
	}
	for !o.Ready() && ctx.Err() == nil {
		time.Sleep(time.Second)
		o, e = src.Observe(ctx, a)
		if e != nil {
			t.Fatal(e)
		}
	}
	if !o.Ready() {
		t.Fatal("source health")
	}
	cfg.NodeID = n + "-target"
	dst, e := New(cfg)
	if e != nil {
		t.Fatal(e)
	}
	b := a
	b.NodeID = cfg.NodeID
	b.AssignmentID = "b"
	marker := "synthetic-office-record-23456789"
	if err := exec.CommandContext(ctx, "docker", "exec", o.ContainerID, "python3", "-IB", "-c", `open('/data/marker','x').write('`+marker+`')`).Run(); err != nil {
		t.Fatal(err)
	}
	if _, e = src.StopPinned(ctx, a, strings.Repeat("f", 64)); e == nil {
		t.Fatal("foreign container accepted")
	}
	stopped, e := src.StopPinned(ctx, a, o.ContainerID)
	if e != nil || stopped.Running {
		t.Fatalf("stop: %v", e)
	}
	if _, e = src.Ensure(ctx, a); e == nil {
		t.Fatal("restarted fenced source")
	}
	target, e := dst.PrepareDestination(ctx, b)
	if e != nil || target.Status != "created" {
		t.Fatalf("stage: %v", e)
	}
	scope := transfer.Scope{Tenant: a.TenantID, Employee: a.EmployeeID, Assignment: a.AssignmentID, Source: n, Target: b.NodeID, Migration: "test-1"}
	key := make([]byte, 32)
	if _, e = rand.Read(key); e != nil {
		t.Fatal(e)
	}
	var buf bytes.Buffer
	if e = src.ExportEncrypted(ctx, a, o.ContainerID, &buf, key, scope); e != nil {
		t.Fatalf("export: %v", e)
	}
	if bytes.Contains(buf.Bytes(), []byte(marker)) {
		t.Fatal("plain marker")
	}
	data := buf.Bytes()
	data[len(data)-1] ^= 1
	if e = dst.ImportEncrypted(ctx, b, target.ContainerID, bytes.NewReader(data), key, scope); e == nil {
		t.Fatal("tamper")
	}
	checkMarker := func(want bool) {
		raw, err := dst.migrationArchive(ctx, target.ContainerID, nil)
		if err != nil || bytes.Contains(raw, []byte(marker)) != want {
			t.Fatalf("destination marker want=%v: %v", want, err)
		}
		again, err := dst.PrepareDestination(ctx, b)
		if err != nil || again.ContainerID != target.ContainerID || again.Running {
			t.Fatalf("target fence: %v", err)
		}
	}
	checkMarker(false)
	data[len(data)-1] ^= 1
	for i := 0; i < 2; i++ {
		if e = dst.ImportEncrypted(ctx, b, target.ContainerID, bytes.NewReader(data), key, scope); e != nil {
			t.Fatalf("import %d: %v", i, e)
		}
	}
	if _, e = dst.Ensure(ctx, b); e == nil {
		t.Fatal("premature activation")
	}
	checkMarker(true)
	t.Log("verified stopped source, tamper left target empty, restored marker on unstarted target, encrypted bytes", buf.Len())
}
