//go:build linux

package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"weyai/de-node/internal/transfer"
)

type verifyGrant struct{ Snapshot, ContainerID, Source, Target string }

func verifyPayload(t task) (verifyGrant, bool) {
	var b verifyGrant
	ok := exactObject(t.Boot, "containerId", "source", "target", "snapshot") && json.Unmarshal(t.Boot, &b) == nil && regexp.MustCompile(`^[a-f0-9]{32}$`).MatchString(b.Snapshot) && imageID.MatchString("sha256:"+b.ContainerID) && imageID.MatchString(b.Source) && imageID.MatchString(b.Target)
	return b, ok
}

// Never generate a replacement key or stop a running worker during an audit.
func (n *nodeSession) verifySnapshot(t task, id identity) receipt {
	r := receipt{ID: t.ID, Employee: t.Employee, Assignment: t.Assignment, Status: "failed", Code: "SNAPSHOT_INVALID"}
	b, ok := verifyPayload(t)
	if !ok {
		return r
	}
	r.Container = b.ContainerID
	scope := transfer.Scope{Tenant: id.Tenant, Employee: t.Employee, Source: id.Node, Target: b.Target, Assignment: t.Assignment, Migration: b.Snapshot + ":" + b.ContainerID + ":" + b.Source}
	digest := sha256.Sum256([]byte(scope.Migration))
	path := filepath.Join(n.dir.Name(), "snapshot-"+hex.EncodeToString(digest[:])+".sealed")
	key, err := privateRead(filepath.Join(n.dir.Name(), "snapshot.key"), 32)
	if err != nil || len(key) != 32 {
		r.Code = "SNAPSHOT_KEY"
		return r
	}
	defer clear(key)
	data, err := privateRead(path, 130<<20)
	if errors.Is(err, os.ErrNotExist) {
		r.Code = "SNAPSHOT_MISSING"
		return r
	}
	if err != nil {
		r.Code = "SNAPSHOT_STORAGE"
		return r
	}
	if len(data) == 0 || transfer.Open(io.Discard, bytes.NewReader(data), key, scope) != nil {
		return r
	}
	r.Status = "verified"
	r.Code = ""
	return r
}
