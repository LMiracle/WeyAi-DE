//go:build linux

package engine

import (
	"context"
	"errors"
	"os"
	"strings"
	"testing"
	"time"
)

// Run only against a fresh dedicated internal QA network and disposable key.
func TestLocalEngine(t *testing.T) {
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
	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Second)
	defer cancel()
	a := Assignment{NodeID: network, TenantID: "isolated", EmployeeID: "employee-demo", AssignmentID: "assignment-a", ImageID: id}
	if _, err = c.Observe(ctx, a); !errors.Is(err, ErrNotFound) {
		t.Fatalf("preflight %v", err)
	}
	o, err := c.Ensure(ctx, a)
	if err != nil {
		p, _ := c.prepare(ctx, a)
		var d inspection
		if e := c.call(ctx, "GET", "/containers/"+p.name+"/json", nil, &d); e != nil {
			t.Fatal(e)
		}
		for _, m := range d.Mounts {
			if m.Type == "bind" {
				t.Log("sameBind", sameBind(c.cfg.SlotWrapPath, m.Source), m.Source)
			}
		}
		t.Log("inspection", d.Config.User, d.Config.Image == p.image.Image, len(d.Config.Env), len(c.env)+len(p.image.Env), d.Config.Labels, d.Config.Healthcheck, p.image.Healthcheck, d.Config.WorkingDir, d.State.Status)
		t.Log("volume", c.checkVolume(ctx, p, false), "matches", c.matches(p, d))
		t.Fatalf("first Ensure %v", err)
	}
	for !o.Ready() && ctx.Err() == nil {
		time.Sleep(time.Second)
		o, err = c.Observe(ctx, a)
		if err != nil {
			t.Fatal(err)
		}
	}
	if !o.Ready() {
		t.Fatal("health timeout")
	}
	if ip, err := c.Address(ctx, a); err != nil || ip == "" {
		t.Fatalf("no validated address: %v", err)
	}
	next, err := c.Ensure(ctx, a)
	if err != nil || next.ContainerID != o.ContainerID || next.Volume != o.Volume {
		t.Fatalf("retry %v", err)
	}
	a.AssignmentID = "assignment-b"
	if _, err = c.Ensure(ctx, a); !errors.Is(err, ErrConflict) {
		t.Fatal("conflicting assignment")
	}
	t.Log("verified", o.Name, o.Volume, o.Health)
}
