package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"time"
	"weyai/de-node/internal/engine"
	"weyai/de-node/internal/transfer"
)

const chunkSize = 45000

type copyGrant struct {
	Source, Target, Key, ContainerID, MigrationID, Epoch string
	Grant                                                json.RawMessage
}

func grantFor(t task) (copyGrant, bool) {
	var g copyGrant
	if t.Op == "import" && exactObject(t.Boot, "source", "target", "key", "containerId", "migrationId", "epoch", "grant") {
		if json.Unmarshal(t.Boot, &g) != nil || g.Epoch == "" || !exactObject(g.Grant, "scope", "packet", "recipient") {
			return g, false
		}
	} else if !exactObject(t.Boot, "source", "target", "key", "containerId", "migrationId") || json.Unmarshal(t.Boot, &g) != nil {
		return g, false
	}
	_, e := hex.DecodeString(g.MigrationID)
	return g, e == nil && len(g.MigrationID) == 32 && g.Source != g.Target && taskID.MatchString(g.Source) && taskID.MatchString(g.Target) && imageID.MatchString("sha256:"+g.ContainerID) && imageID.MatchString("sha256:"+g.Key)
}

type chunkReply struct {
	OK    bool
	Index int
	Last  bool
	Data  []byte
}

func (n *nodeSession) chunk(t task, i int, data []byte, last bool) (chunkReply, error) {
	var reply chunkReply
	if n.id.Seq == ^uint64(0) {
		return reply, errSequence
	}
	n.id.Seq++
	if save(n.dir, *n.id) != nil {
		return reply, errSequence
	}
	body := struct {
		envelopeFields
		Task  string `json:"taskId"`
		Index int    `json:"index"`
		Last  bool   `json:"last"`
		Data  []byte `json:"data"`
	}{envelopeFields{n.id.Tenant, n.id.Node, n.id.Seq}, t.ID, i, last, data}
	var raw []byte
	if e := exchange(n.http, n.c.server+"/node/chunk", body, n.key, n.id.Node, &raw); e != nil {
		return reply, e
	}
	if !exactObject(raw, "ok", "index", "last", "data") || json.Unmarshal(raw, &reply) != nil || !reply.OK || reply.Index != i {
		return reply, errTask
	}
	return reply, nil
}

// Synchronous transfers keep sequence reservations and heartbeat on the session goroutine.
func (n *nodeSession) copyTask(x *executor, t task, ticks <-chan time.Time) (receipt, error) {
	r := receipt{ID: t.ID, Employee: t.Employee, Assignment: t.Assignment, Status: "failed", Code: "COPY_FAILED"}
	g, valid := grantFor(t)
	c, ok := x.engine.(*engine.Client)
	export := t.Op == "export"
	if !valid || !ok || t.Image != x.image || (export && n.id.Node != g.Source) || (!export && n.id.Node != g.Target) {
		return r, nil
	}
	key, e := hex.DecodeString(g.Key)
	if e != nil {
		return r, nil
	}
	defer clear(key)
	scope := transfer.Scope{Tenant: n.id.Tenant, Employee: t.Employee, Source: g.Source, Target: g.Target, Assignment: t.Assignment, Migration: g.MigrationID}
	a := engine.Assignment{NodeID: n.id.Node, TenantID: n.id.Tenant, EmployeeID: t.Employee, AssignmentID: t.Assignment, ImageID: t.Image}
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
	defer cancel()
	var buf bytes.Buffer
	start := 0
	var partial *os.File
	var digest [32]byte
	if export {
		cached, next, err := n.resumeUpload(t)
		if err != nil {
			return r, nil
		}
		if cached == nil {
			if c.ExportEncrypted(ctx, a, g.ContainerID, &buf, key, scope) != nil {
				return r, nil
			}
			cached = buf.Bytes()
			if err = n.commitFile(n.checkpoint(t), cached); err != nil {
				return r, err
			}
		} else {
			// Revalidate the pinned source after restart; never reseal a partial stream.
			obs, err := c.StopPinned(ctx, a, g.ContainerID)
			if err != nil || obs.Running {
				return r, nil
			}
		}
		digest = sha256.Sum256(cached)
		start = next
		buf = *bytes.NewBuffer(cached[next*chunkSize:])
		r.Container = g.ContainerID
	} else {
		file, cached, err := n.partialDownload(t)
		if err != nil {
			return r, err
		}
		partial = file
		defer partial.Close()
		buf.Write(cached)
		start = len(cached) / chunkSize
	}
	for i := start; i < 3100; i++ {
		if ctx.Err() != nil {
			return r, nil
		}
		select {
		case <-ticks:
			if e = n.heartbeat(); e != nil {
				return r, e
			}
		default:
		}
		if export {
			data := buf.Next(chunkSize)
			last := buf.Len() == 0
			reply, err := n.chunk(t, i, data, last)
			if err != nil {
				return r, err
			}
			if reply.Last != last || len(reply.Data) != 0 {
				return r, errTask
			}
			if last {
				r.Status = "exported"
				r.Code = ""
				return r, nil
			}
			raw, _ := json.Marshal(progress{digest, i + 1})
			if err = n.commitFile(n.checkpoint(t)+".pos", raw); err != nil {
				return r, err
			}
		} else {
			reply, err := n.chunk(t, i, []byte{}, false)
			if err != nil {
				return r, err
			}
			if len(reply.Data) == 0 || len(reply.Data) > chunkSize || (!reply.Last && len(reply.Data) != chunkSize) {
				return r, errTask
			}
			buf.Write(reply.Data)
			if !reply.Last {
				if _, err = partial.Write(reply.Data); err != nil {
					return r, err
				}
				if err = partial.Sync(); err != nil {
					return r, err
				}
				continue
			}
			target, err := c.PrepareDestination(ctx, a)
			if err != nil {
				return r, nil
			}
			r.Container = target.ContainerID
			if len(g.Grant) > 0 {
				err = c.ImportRebound(ctx, a, r.Container, &buf, key, scope, g.Epoch, g.Grant)
				if err == engine.ErrTargetGrant {
					r.Code = "TARGET_GRANT_INVALID"
				}
			} else {
				err = c.ImportEncrypted(ctx, a, r.Container, &buf, key, scope)
			}
			if err != nil {
				return r, nil
			}
			r.Status = "verified"
			r.Code = ""
			return r, nil
		}
	}
	return r, nil
}
