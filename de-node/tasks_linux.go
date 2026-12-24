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
	"path/filepath"
	"regexp"
	"strings"
	"time"
	"unicode/utf8"
	"weyai/de-node/internal/engine"
)

var (
	errSequence = errors.New("cannot reserve node sequence")
	errTask     = errors.New("invalid node task response")
	taskID      = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$`)
	imageID     = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)
)

type task struct {
	Tenant     string          `json:"tenantId,omitempty"`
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
	if t.Tenant != "" {
		if !regexp.MustCompile(`^[a-f0-9]{32}$`).MatchString(t.Tenant) {
			return nil, errTask
		}
		fields = append(fields, "tenantId")
	}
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
	case "restoreInspect":
		if _, ok := probePayload(t); !ok {
			return nil, errTask
		}
		fields = append(fields, "boot")
	case "restoreStage", "restoreAudit", "restoreMerge", "restoreSwitch":
		if _, ok := stagePayload(t); !ok {
			return nil, errTask
		}
		fields = append(fields, "boot")
	case "snapshotVerify":
		if _, ok := verifyPayload(t); !ok {
			return nil, errTask
		}
		fields = append(fields, "boot")
	case "upgradeApply":
		if _, ok := applyPayload(t); !ok {
			return nil, errTask
		}
		fields = append(fields, "boot")
	case "upgradeCheck", "upgradeSnapshot", "manualBackup":
		if _, ok := checkPayload(t); !ok {
			return nil, errTask
		}
		fields = append(fields, "boot")
	case "freeze", "restore":
		if freezeID(t.Boot) == "" {
			return nil, errTask
		}
		fields = append(fields, "boot")
	case "activate", "replaceKey", "repoApply", "repoProbe", "kbPolicy":
		if len(t.Boot) == 0 || t.Boot[0] != '{' {
			return nil, errTask
		}
		fields = append(fields, "boot")
	case "grantProbe":
		if !exactObject(t.Boot, "scope", "packet", "recipient") {
			return nil, errTask
		}
		fields = append(fields, "boot")
	case "pause", "resume", "resumeUpgrade", "state", "migrationImage":
	default:
		return nil, errTask
	}
	if !exactObject(reply.Task, fields...) {
		return nil, errTask
	}
	return &t, nil
}

type checkRequest struct{ ContainerID, Target string }

func checkPayload(t task) (checkRequest, bool) {
	var b checkRequest
	ok := exactObject(t.Boot, "containerId", "target") && json.Unmarshal(t.Boot, &b) == nil && imageID.MatchString("sha256:"+b.ContainerID) && imageID.MatchString(b.Target) && (b.Target == t.Image) == (t.Op == "manualBackup")
	return b, ok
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
func (n *nodeSession) heartbeat() error { return n.reportPool(nil) }
func (n *nodeSession) reportPool(result *poolResult) error {
	m := collect(n.c.ip)
	observe44(n, &m)
	m.Preparation = result
	if n.c.policy != "" {
		files, _ := filepath.Glob(n.c.policy + ".*")
		base, err := readPolicy(n.c.policy)
		networks, wraps, tokens := map[string]bool{base.Network: true}, map[string]bool{base.Wrap: true}, map[string]bool{base.Env["DE_INTERNAL_TOKEN"]: true}
		ctx, cancel := context.WithTimeout(context.Background(), 6*time.Second)
		defer cancel()
		for _, file := range files {
			tenant := strings.TrimPrefix(file, n.c.policy+".")
			if err != nil || len(m.Prepared) >= 128 || !regexp.MustCompile(`^[a-f0-9]{32}$`).MatchString(tenant) || tenant == n.id.Tenant {
				continue
			}
			isolated, e := readPolicy(file)
			if e != nil || isolated.Socket != base.Socket || isolated.Image != base.Image || networks[isolated.Network] || wraps[isolated.Wrap] || tokens[isolated.Env["DE_INTERNAL_TOKEN"]] {
				continue
			}
			if _, e = isolated.bind(identity{Node: n.id.Node, Tenant: tenant}); e != nil {
				continue
			}
			if isolated.Network == engine.Project42(n.id.Node, tenant)+"_managed" {
				owner, e := base.bind(*n.id)
				if e != nil {
					continue
				}
				hostname, e := os.Hostname()
				if e != nil {
					continue
				}
				if _, e = owner.engine.(*engine.Client).PreparePool(ctx, tenant, hostname, os.Getenv("DE_POOL_RELAY"), false); e != nil {
					continue
				}
			}
			networks[isolated.Network] = true
			wraps[isolated.Wrap] = true
			tokens[isolated.Env["DE_INTERNAL_TOKEN"]] = true
			m.Prepared = append(m.Prepared, tenant)
		}
	}
	if result != nil && result.Error == "" {
		found := false
		for _, tenant := range m.Prepared {
			if tenant == result.Tenant {
				found = true
			}
		}
		if !found {
			result.Public = ""
			result.Error = "PREPARE_FAILED"
		}
	}
	var b []byte
	if err := n.send("/node/report", &m, nil, &b); err != nil {
		return err
	}
	var ack struct {
		OK   bool   `json:"ok"`
		Node string `json:"nodeId"`
		Seq  uint64 `json:"seq"`
	}
	if (!exactObject(b, "ok", "nodeId", "seq") && !exactObject(b, "ok", "nodeId", "seq", "prepare")) || json.Unmarshal(b, &ack) != nil || !ack.OK || ack.Node != n.id.Node || ack.Seq != n.id.Seq {
		return errors.New("report not acknowledged")
	}
	if result == nil && exactObject(b, "ok", "nodeId", "seq", "prepare") {
		var reply struct{ Prepare json.RawMessage }
		var request poolRequest
		if json.Unmarshal(b, &reply) != nil || !exactObject(reply.Prepare, "tenantId", "requestId") || json.Unmarshal(reply.Prepare, &request) != nil || !poolID.MatchString(request.Tenant) || !poolID.MatchString(request.ID) || request.Tenant == n.id.Tenant {
			return errTask
		}
		outcome := n.preparePool(request)
		return n.reportPool(&outcome)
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
	scope := identity{Node: n.id.Node, Tenant: n.id.Tenant}
	if t.Tenant != "" {
		if t.Tenant == n.id.Tenant || n.c.policy == "" {
			return errTask
		}
		switch t.Op {
		case "activate", "pause", "resume", "state", "replaceKey", "repoApply", "repoProbe", "kbPolicy", "resumeUpgrade", "upgradeCheck", "upgradeApply", "upgradeSnapshot", "snapshotVerify", "manualBackup", "restoreStage", "restoreAudit", "restoreMerge", "restoreSwitch", "restoreInspect", "migrationImage":
		default:
			return errTask
		}
		scope.Tenant = t.Tenant
		// Each tenant must have an independently provisioned, private execution policy.
		base, err := readPolicy(n.c.policy)
		if err != nil {
			return err
		}
		isolated, err := readPolicy(n.c.policy + "." + t.Tenant)
		if err != nil {
			return err
		}
		if isolated.Network == base.Network || isolated.Wrap == base.Wrap || isolated.Env["DE_INTERNAL_TOKEN"] == base.Env["DE_INTERNAL_TOKEN"] || isolated.Image != base.Image || isolated.Socket != base.Socket {
			return errPolicy
		}
		x, err = isolated.bind(scope)
		if err != nil {
			return err
		}
		if t.Op == "activate" {
			var packet struct{ Tenant, Employee, Assignment string }
			if json.Unmarshal(t.Boot, &packet) != nil || packet.Tenant != scope.Tenant || packet.Employee != t.Employee || packet.Assignment != t.Assignment {
				return errTask
			}
		}
	}
	// Server delivers the oldest pending task until acknowledged. Persist only
	// its sanitized result with the receipt sequence, never boot or policy.
	// Only an explicitly reissued, identical failed upgrade may re-enter the
	// fenced recovery path. Terminal successful receipts are always replayed.
	if last := n.id.Last; last != nil && last.ID == t.ID && last.Employee == t.Employee && last.Assignment == t.Assignment && last.Status == "failed" && last.Code == "UPGRADE_UNKNOWN" && t.Op == "upgradeApply" {
		n.id.Last = nil
	}
	if last := n.id.Last; last != nil && last.ID == t.ID {
		if last.Employee != t.Employee || last.Assignment != t.Assignment {
			return errTask
		}
	} else if t.Op == "grantProbe" {
		r := receipt{ID: t.ID, Employee: t.Employee, Assignment: t.Assignment, Status: "failed", Code: "TARGET_GRANT_INVALID"}
		ctx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
		if client, ok := x.engine.(*engine.Client); ok && t.Image == x.image && client.VerifyRecipient(ctx, engine.Assignment{TenantID: scope.Tenant, NodeID: scope.Node, EmployeeID: t.Employee, AssignmentID: t.Assignment, ImageID: t.Image}, t.Boot) == nil {
			r.Status = "ready"
			r.Code = ""
		}
		cancel()
		n.id.Last = &r
	} else if t.Op == "migrationImage" {
		r := receipt{ID: t.ID, Employee: t.Employee, Assignment: t.Assignment, Status: "failed", Code: "NODE_IMAGE_DRIFT"}
		if client, ok := x.engine.(*engine.Client); ok && x.image == t.Image {
			check := func() string {
				ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
				defer cancel()
				return client.CheckMigrationImage(ctx, t.Image)
			}
			r.Code = check()
			if r.Code == "TARGET_MISSING" {
				r.Code = n.fetchImage(*t, t.Image, client, ticks)
				if r.Code == "" {
					r.Code = check()
				}
			}
			if r.Code == "" {
				if e := n.heartbeat(); e != nil {
					return e
				}
				r.Status = "ready"
			}
		}
		n.id.Last = &r
	} else if t.Op == "restoreInspect" {
		ctx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
		result := n.inspectSwitch(ctx, x, *t, scope)
		cancel()
		n.id.Last = &result
	} else if t.Op == "snapshotVerify" {
		result := n.verifySnapshot(*t, scope)
		n.id.Last = &result
	} else if t.Op == "upgradeApply" {
		ctx, cancel := context.WithTimeout(context.Background(), 150*time.Second)
		defer cancel()
		done := make(chan receipt, 1)
		local := scope
		go func() { done <- n.applyUpgrade(ctx, x, *t, local) }()
		for n.id.Last == nil || n.id.Last.ID != t.ID {
			select {
			case r := <-done:
				n.id.Last = &r
			case <-ticks:
				_ = n.heartbeat()
			}
		}
	} else if t.Op == "export" || t.Op == "import" {
		result, err := n.copyTask(x, *t, ticks)
		if err != nil {
			return err
		}
		n.id.Last = &result
	} else {
		var err error
		baseExecutor := x
		x, err = n.forEmployee(x, *t)
		if err != nil {
			return err
		}
		ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
		defer cancel()
		done := make(chan receipt, 1)
		go func() {
			if t.Op == "restoreStage" || t.Op == "restoreAudit" || t.Op == "restoreMerge" || t.Op == "restoreSwitch" {
				done <- n.stageHistory(ctx, x, baseExecutor, *t, scope)
				return
			}
			if t.Op == "upgradeSnapshot" || t.Op == "manualBackup" {
				done <- n.coldSnapshot(ctx, x, *t, scope)
				return
			}
			done <- x.execute(ctx, scope, *t)
		}()
	wait:
		for {
			select {
			case r := <-done:
				if t.Op == "upgradeCheck" && r.Code == "TARGET_MISSING" {
					req, ok := checkPayload(*t)
					client, valid := x.engine.(*engine.Client)
					if ok && valid {
						if reason := n.fetchImage(*t, req.Target, client, ticks); reason != "" {
							r.Code = reason
						} else {
							// Re-inspect source ownership and health after a potentially long transfer.
							verify, stop := context.WithTimeout(context.Background(), 30*time.Second)
							r = x.execute(verify, scope, *t)
							stop()
						}
					}
				}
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
