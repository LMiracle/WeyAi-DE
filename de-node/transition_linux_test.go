//go:build linux

package main

import (
	"context"
	"os"
	"regexp"
	"testing"
	"time"
	"weyai/de-node/internal/engine"
)

// Only the ephemeral RC transition harness mounts /node-state and supplies this scope.
func TestRCWorkerEnsure(t *testing.T) {
	project := os.Getenv("DE_TRANSITION_QA")
	if project == "" {
		t.Skip("requires a disposable project")
	}
	if !regexp.MustCompile(`^derc2[a-f0-9]{12}$`).MatchString(project) {
		t.Fatal("scope")
	}
	policy, err := readPolicy("/node-state/policy")
	if err != nil || policy.Network != project+"_managed" || policy.Wrap != "/node-keys/de_slot_wrap" || policy.Socket != "/var/run/docker.sock" || policy.Image != os.Getenv("QA_IMAGE") {
		t.Fatal("policy")
	}
	id := identity{Node: os.Getenv("QA_NODE"), Tenant: os.Getenv("QA_TENANT")}
	x, err := policy.bind(id)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	a := engine.Assignment{NodeID: id.Node, TenantID: id.Tenant, EmployeeID: os.Getenv("QA_EMPLOYEE"), AssignmentID: os.Getenv("QA_ASSIGNMENT"), ImageID: policy.Image}
	o, err := x.engine.Ensure(ctx, a)
	if err != nil || !o.Running {
		t.Fatal("worker creation", err)
	}
}
