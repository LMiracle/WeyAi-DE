package main

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"regexp"
	"time"
	"unicode/utf8"
)

var (
	errSequence = errors.New("cannot reserve node sequence")
	errTask     = errors.New("invalid node task response")
	taskID      = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$`)
	imageID     = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)
)

type task struct {
	ID         string          `json:"taskId"`
	Employee   string          `json:"employeeId"`
	Assignment string          `json:"assignmentId"`
	Image      string          `json:"imageId"`
	Op         string          `json:"op"`
	Boot       json.RawMessage `json:"boot"`
}
type receipt struct {
	ID         string `json:"taskId"`
	Employee   string `json:"employeeId"`
	Assignment string `json:"assignmentId"`
	Container  string `json:"containerId"`
	Status     string `json:"status"`
	Code       string `json:"errorCode"`
}

// encoding/json alone accepts duplicate and case-folded field names. Only
// inspect the control envelope: boot is the worker's opaque JSON object.
func exactObject(b []byte, fields ...string) bool {
	if !utf8.Valid(b) || !json.Valid(b) {
		return false
	}
	d := json.NewDecoder(bytes.NewReader(b))
	if tok, _ := d.Token(); tok != json.Delim('{') {
		return false
	}
	want := map[string]bool{}
	for _, k := range fields {
		want[k] = true
	}
	for d.More() {
		k, e := d.Token()
		if e != nil || !want[k.(string)] || d.Decode(new(json.RawMessage)) != nil {
			return false
		}
		delete(want, k.(string))
	}
	return len(want) == 0
}
func decodePoll(b []byte, node string) (*task, error) {
	var reply struct {
		OK   bool
		Node string `json:"nodeId"`
		Task json.RawMessage
	}
	if !exactObject(b, "ok", "nodeId", "task") || json.Unmarshal(b, &reply) != nil || !reply.OK || reply.Node != node {
		return nil, errTask
	}
	if string(reply.Task) == "null" {
		return nil, nil
	}
	var t task
	if json.Unmarshal(reply.Task, &t) != nil || !taskID.MatchString(t.ID) || !taskID.MatchString(t.Employee) || !taskID.MatchString(t.Assignment) || !imageID.MatchString(t.Image) {
		return nil, errTask
	}
	fields := []string{"taskId", "employeeId", "assignmentId", "imageId", "op"}
	switch t.Op {
	case "takeover":
		if _, ok := takeoverFor(t, node); !ok {
			return nil, errTask
		}
		fields = append(fields, "boot")
	case "export", "import":
		if _, valid := grantFor(t); !valid {
			return nil, errTask
		}
		fields = append(fields, "boot")
	case "isolate":
		var b struct{ ImportID, MigrationID string }
		valid := regexp.MustCompile(`^[a-f0-9]{32}$`)
		if !exactObject(t.Boot, "importId", "migrationId") || json.Unmarshal(t.Boot, &b) != nil || !valid.MatchString(b.ImportID) || !valid.MatchString(b.MigrationID) {
			return nil, errTask
		}
		fields = append(fields, "boot")
	case "freeze", "restore":
		if freezeID(t.Boot) == "" {
			return nil, errTask
		}
		fields = append(fields, "boot")
	case "activate", "replaceKey", "kbPolicy":
		if len(t.Boot) == 0 || t.Boot[0] != '{' {
			return nil, errTask
		}
		fields = append(fields, "boot")
	case "pause", "resume", "state":
	default:
		return nil, errTask
	}
	if !exactObject(reply.Task, fields...) {
		return nil, errTask
	}
	return &t, nil
}

func freezeID(raw []byte) string {
	var b struct{ ContainerID, MigrationID string }
	if !exactObject(raw, "containerId", "migrationId") || json.Unmarshal(raw, &b) != nil || !imageID.MatchString("sha256:"+b.ContainerID) || !regexp.MustCompile(`^[a-f0-9]{32}$`).MatchString(b.MigrationID) {
		return ""
	}
	return b.ContainerID
}

type takeoverGrant struct {
	ContainerID string
	Packet      json.RawMessage
}

func takeoverFor(t task, node string) (takeoverGrant, bool) {
	var g takeoverGrant
	var p struct{ TargetNode, Employee, PreviousAssignment, Assignment string }
	if !exactObject(t.Boot, "containerId", "packet") || json.Unmarshal(t.Boot, &g) != nil || !imageID.MatchString("sha256:"+g.ContainerID) || json.Unmarshal(g.Packet, &p) != nil {
		return g, false
	}
	return g, p.TargetNode == node && p.Employee == t.Employee && taskID.MatchString(p.PreviousAssignment) && taskID.MatchString(p.Assignment) && p.Assignment != p.PreviousAssignment
}

type nodeSession struct {
	c    config
	http *http.Client
	dir  *os.File
	id   *identity
	key  ed25519.PrivateKey
}
type envelopeFields struct {
	Tenant string `json:"tenantId"`
	Node   string `json:"nodeId"`
	Seq    uint64 `json:"seq"`
}

// The session goroutine owns both the durable counter and all signed I/O.
func (n *nodeSession) send(path string, metrics *report, result *receipt, reply *[]byte) error {
	id := n.id
	if id.Seq == ^uint64(0) {
		return errSequence
	}
	id.Seq++
	if save(n.dir, *id) != nil {
		return errSequence
	}
	payload := struct {
		envelopeFields
		Report *report `json:"report,omitempty"`
		*receipt
	}{envelopeFields{id.Tenant, id.Node, id.Seq}, metrics, result}
	return exchange(n.http, n.c.server+path, payload, n.key, id.Node, reply)
}
func (n *nodeSession) heartbeat() error {
	m := collect(n.c.ip)
	var b []byte
	if err := n.send("/node/report", &m, nil, &b); err != nil {
		return err
	}
	var ack struct {
		OK   bool   `json:"ok"`
		Node string `json:"nodeId"`
		Seq  uint64 `json:"seq"`
	}
	if !exactObject(b, "ok", "nodeId", "seq") || json.Unmarshal(b, &ack) != nil || !ack.OK || ack.Node != n.id.Node || ack.Seq != n.id.Seq {
		return errors.New("report not acknowledged")
	}
	return nil
}
func (n *nodeSession) poll(x *executor, ticks <-chan time.Time) error {
	var b []byte
	if e := n.send("/node/poll", nil, nil, &b); e != nil {
		return e
	}
	t, e := decodePoll(b, n.id.Node)
	if e != nil || t == nil {
		return e
	}
	// Server delivers the oldest pending task until acknowledged. Persist only
	// its sanitized result with the receipt sequence, never boot or policy.
	if last := n.id.Last; last != nil && last.ID == t.ID {
		if last.Employee != t.Employee || last.Assignment != t.Assignment {
			return errTask
		}
	} else if t.Op == "export" || t.Op == "import" {
		result, err := n.copyTask(x, *t, ticks)
		if err != nil {
			return err
		}
		n.id.Last = &result
	} else {
		ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
		defer cancel()
		done := make(chan receipt, 1)
		scope := identity{Node: n.id.Node, Tenant: n.id.Tenant}
		go func() { done <- x.execute(ctx, scope, *t) }()
	wait:
		for {
			select {
			case r := <-done:
				n.id.Last = &r
				break wait
			case <-ticks:
				if errors.Is(n.heartbeat(), errSequence) {
					return errSequence
				}
			}
		}
	}
	if t.Op == "export" || t.Op == "import" {
		if save(n.dir, *n.id) != nil {
			return errSequence
		}
		n.cleanupCopy(*t)
	}
	if t.Op == "isolate" && n.id.Last.Status == "isolated" {
		var b struct{ ImportID string }
		if json.Unmarshal(t.Boot, &b) != nil {
			return errTask
		}
		n.cleanupCopy(task{ID: b.ImportID})
	}
	if e = n.send("/node/receipt", nil, n.id.Last, &b); e != nil {
		return e
	}
	var ack struct {
		OK   bool
		Node string `json:"nodeId"`
		ID   string `json:"taskId"`
	}
	if json.Unmarshal(b, &ack) != nil || !ack.OK || ack.Node != n.id.Node || ack.ID != t.ID {
		return errors.New("receipt not acknowledged")
	}
	return nil
}

func bounded(r io.Reader, max int64) ([]byte, bool) {
	b, e := io.ReadAll(io.LimitReader(r, max+1))
	return b, e == nil && int64(len(b)) <= max
}
