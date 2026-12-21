//go:build linux

package engine

import (
	"context"
	"os"
	"os/exec"
	"strings"
	"testing"
	"time"
)

// Run only against a fresh dedicated internal QA network and disposable key.
func TestReplacementStage(t *testing.T) {
	network := os.Getenv("DE_QA_NET")
	if network == "" {
		t.Skip("requires isolated engine fixture")
	}
	if !strings.HasPrefix(network, "denodeqa-") {
		t.Fatal("fixture scope")
	}
	id := os.Getenv("DE_QA_IMAGE")
	c, err := New(Config{Socket: "/var/run/docker.sock", NodeID: network, TenantID: "isolated", Network: network, ImageID: id, SlotWrapPath: os.Getenv("DE_QA_WRAP"), Limits: Limits{NanoCPUs: 1000000000, Memory: 512 << 20, PidsLimit: 128}, Env: map[string]string{"DE_INTERNAL_TOKEN": "isolated-test-internal-0000000000000000", "DE_IM_URL": "http://im:8080", "DE_MODEL_URL": "http://model:11434"}})
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 100*time.Second)
	defer cancel()
	a := Assignment{NodeID: network, TenantID: "isolated", EmployeeID: "employee-demo", AssignmentID: "assignment-a", ImageID: id}
	target := os.Getenv("DE_QA_TARGET")
	o, err := c.Ensure(ctx, a)
	if err != nil {
		t.Fatal(err)
	}
	for !o.Ready() && ctx.Err() == nil {
		time.Sleep(time.Second)
		o, err = c.Observe(ctx, a)
		if err != nil {
			t.Fatal(err)
		}
	}
	if err = exec.CommandContext(ctx, "docker", "exec", o.ContainerID, "python3", "-IB", "-c", `open('/data/qa-marker','x').write('original-volume')`).Run(); err != nil {
		t.Fatal(err)
	}
	if _, err = c.StageReplacement(ctx, a, o.ContainerID, target); err == nil {
		t.Fatal("live source accepted")
	}
	if code := c.CheckReplacement(ctx, a, o.ContainerID, target); code != "" {
		t.Fatal(code)
	}
	if _, err = c.StopPinned(ctx, a, o.ContainerID); err != nil {
		t.Fatal(err)
	}
	next, err := c.StageReplacement(ctx, a, o.ContainerID, target)
	if err != nil {
		t.Fatal(err)
	}
	if next.ContainerID == o.ContainerID || next.ImageID != target || next.Volume != o.Volume || next.Status != "created" {
		t.Fatal("stage identity")
	}
	again, err := c.StageReplacement(ctx, a, o.ContainerID, target)
	if err != nil || again.ContainerID != next.ContainerID {
		t.Fatal("retry", err)
	}
	raw, err := c.migrationArchive(ctx, next.ContainerID, nil)
	if err != nil || !strings.Contains(string(raw), "original-volume") {
		t.Fatal("marker", err)
	}
	if _, err = c.AbortReplacement(ctx, a, o.ContainerID, target, next.ContainerID); err != nil {
		t.Fatal(err)
	}
	restored, err := c.Observe(ctx, a)
	if err != nil || !restored.Running || restored.ContainerID != o.ContainerID {
		t.Fatal("source not restored", err)
	}
	t.Log("PASS same volume, marker, idempotent stage, fenced abort, original container restored")
}
