//go:build linux

package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"os"
	"testing"
	"time"
	"weyai/de-node/internal/engine"
	"weyai/de-node/internal/transfer"
)

// Only deploy.py's disposable node runs this. Never start the imported instance.
func TestBackupVolume53(t *testing.T) {
	if os.Getenv("DE_QA53") != "isolated" {
		t.Skip("requires disposable node")
	}
	dir, e := os.Open("/state")
	if e != nil {
		t.Fatal(e)
	}
	defer dir.Close()
	id, e := load(dir)
	if e != nil {
		t.Fatal(e)
	}
	policy, e := readPolicy("/state/policy")
	if e != nil {
		t.Fatal(e)
	}
	x, e := policy.bind(id)
	if e != nil {
		t.Fatal(e)
	}
	a := engine.Assignment{TenantID: id.Tenant, NodeID: id.Node, EmployeeID: os.Getenv("QA_EMPLOYEE"), AssignmentID: os.Getenv("QA_ASSIGNMENT"), ImageID: x.image}
	sid := os.Getenv("QA_SNAPSHOT")
	scope := transfer.Scope{Tenant: id.Tenant, Employee: a.EmployeeID, Source: id.Node, Target: x.image, Assignment: a.AssignmentID, Migration: sid + ":" + os.Getenv("QA_SOURCE") + ":" + x.image}
	hash := sha256.Sum256([]byte(scope.Migration))
	data, e := privateRead("/state/snapshot-"+hex.EncodeToString(hash[:])+".sealed", 130<<20)
	if e != nil {
		t.Fatal(e)
	}
	key, e := privateRead("/state/snapshot.key", 32)
	if e != nil {
		t.Fatal(e)
	}
	defer clear(key)
	next, e := x.engine.(*engine.Client).Generation(x.image, sid)
	if e != nil {
		t.Fatal(e)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
	defer cancel()
	dest, e := next.PrepareDestination(ctx, a)
	if e != nil {
		t.Fatal(e)
	}
	if dest.ContainerID == os.Getenv("QA_SOURCE") {
		t.Fatal("source reused")
	}
	wrong := scope
	wrong.Migration += "-wrong"
	if next.ImportSnapshot(ctx, a, dest.ContainerID, bytes.NewReader(data), key, wrong) == nil {
		t.Fatal("wrong binding accepted")
	}
	if e = next.ImportSnapshot(ctx, a, dest.ContainerID, bytes.NewReader(data), key, scope); e != nil {
		t.Fatal(e)
	}
	if got, e := next.VerifyInactive(ctx, a); e != nil || got != dest.ContainerID {
		t.Fatal("destination not fenced")
	}
	t.Log("PASS authenticated import, manifest readback, inactive destination")
}
