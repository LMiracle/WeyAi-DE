package main

import (
	"context"
	"crypto/ed25519"
	"encoding/base64"
	"encoding/json"
	"io"
	"net/http"
	"os"
	"strings"
	"testing"
	"time"
	"weyai/de-node/internal/engine"
)

const taskJSON = `{"taskId":"job","employeeId":"emp","assignmentId":"lease","imageId":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","op":"activate","boot":{"opaque":  "secret"}}`

func envelope(raw string) string { return `{"ok":true,"nodeId":"n","task":` + raw + `}` }
func TestTaskSchema(t *testing.T) {
	for _, s := range []string{envelope(`null`), envelope(taskJSON), envelope(strings.Split(taskJSON, `"activate"`)[0] + `"state"}`)} {
		if _, err := decodePoll([]byte(s), "n"); err != nil {
			t.Fatal(err)
		}
	}
	for _, s := range []string{envelope(`{}`), envelope(taskJSON) + `{}`, strings.Replace(envelope(taskJSON), `"n"`, `"x"`, 1), envelope(strings.Replace(taskJSON, `"op"`, `"socket":"/tmp","op"`, 1)), envelope(strings.Replace(taskJSON, `"op"`, `"op":"pause","op"`, 1)), envelope(strings.Replace(taskJSON, `"op"`, `"Op"`, 1)), envelope(strings.Replace(taskJSON, "activate", "resume", 1)), envelope(strings.Replace(taskJSON, "activate", "retire", 1)), envelope(strings.Replace(taskJSON, `{"opaque":  "secret"}`, `[]`, 1))} {
		if _, err := decodePoll([]byte(s), "n"); err == nil {
			t.Error(s)
		}
	}
}

type fakeEngine struct {
	n  int
	ip string
}

func (f *fakeEngine) Ensure(ctx context.Context, a engine.Assignment) (engine.Observation, error) {
	f.n++
	return engine.Observation{Running: true, Status: "running", Health: "starting", ContainerID: strings.Repeat("c", 64)}, nil
}
func (f *fakeEngine) Observe(ctx context.Context, a engine.Assignment) (engine.Observation, error) {
	return engine.Observation{Running: true, Status: "running", Health: "healthy", ContainerID: strings.Repeat("c", 64)}, nil
}
func (f *fakeEngine) Address(ctx context.Context, a engine.Assignment) (string, error) {
	return f.ip, nil
}

type roundTrip func(*http.Request) (*http.Response, error)

func (f roundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }
func TestWorker(t *testing.T) {
	task, _ := decodePoll([]byte(envelope(taskJSON)), "n")
	f := &fakeEngine{ip: "10.0.0.7"}
	hits := 0
	x := executor{engine: f, token: "test", image: task.Image, interval: time.Millisecond, http: &http.Client{CheckRedirect: noRedirect, Transport: roundTrip(func(r *http.Request) (*http.Response, error) {
		hits++
		b, _ := io.ReadAll(r.Body)
		if r.Method != "POST" || r.URL.String() != "http://10.0.0.7:8080/activate" || r.Header.Get("Authorization") != "Bearer test" || string(b) != `{"opaque":  "secret"}` {
			t.Error("scope or payload")
		}
		code, body := 200, `{"ok":true,"status":"running","employee":"emp"}`
		if hits == 1 {
			code, body = 400, `{"ok":false,"error":"SLOT_BUSY"}`
		}
		return &http.Response{StatusCode: code, Body: io.NopCloser(strings.NewReader(body))}, nil
	})}}
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	id := identity{Tenant: "t", Node: "n"}
	if r := x.execute(ctx, id, *task); r.Status != "running" || r.Container == "" || hits != 2 {
		t.Fatal(r, hits)
	}
	f.ip = "127.0.0.1"
	if r := x.execute(ctx, id, *task); r.Status != "failed" || hits != 2 {
		t.Fatal(r)
	}
}
func TestHeartbeatDuringTaskAndReplay(t *testing.T) {
	release := make(chan struct{})
	ticks := make(chan time.Time, 1)
	f := &fakeEngine{ip: "10.0.0.7"}
	job, _ := decodePoll([]byte(envelope(taskJSON)), "n")
	x := executor{engine: f, image: job.Image, interval: time.Millisecond, http: &http.Client{Transport: roundTrip(func(r *http.Request) (*http.Response, error) {
		ticks <- time.Now()
		select {
		case <-release:
		case <-time.After(4 * time.Second):
			t.Error("heartbeat blocked")
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(`{"ok":true,"employee":"emp","status":"running"}`))}, nil
	})}}
	seq := 0
	c := fixture(t, func(w http.ResponseWriter, r *http.Request) {
		seq++
		var body map[string]any
		json.NewDecoder(r.Body).Decode(&body)
		if body["seq"] != float64(seq) {
			t.Error("sequence gap")
		}
		switch r.URL.Path {
		case "/node/poll":
			io.WriteString(w, envelope(taskJSON))
			return
		case "/node/report":
			close(release)
			json.NewEncoder(w).Encode(map[string]any{"ok": true, "nodeId": "n", "seq": seq})
			return
		case "/node/receipt":
			if body["status"] != "running" || body["containerId"] != strings.Repeat("c", 64) {
				t.Error(body)
			}
		default:
			t.Error("unexpected request")
		}
		io.WriteString(w, `{"ok":true,"nodeId":"n","taskId":"job"}`)
	})
	dir, err := os.Open(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	defer dir.Close()
	h, err := client(c)
	if err != nil {
		t.Fatal(err)
	}
	defer h.CloseIdleConnections()
	id := identity{Tenant: "t", Node: "n", RequestID: strings.Repeat("a", 32), Seed: make([]byte, 32), Registered: true}
	n := nodeSession{c, h, dir, &id, ed25519.NewKeyFromSeed(id.Seed)}
	if err = n.poll(&x, ticks); err != nil {
		t.Fatal(err)
	}
	id, err = load(dir)
	if err != nil {
		t.Fatal(err)
	}
	if err = n.poll(&x, ticks); err != nil || seq != 5 || f.n != 1 {
		t.Fatal(err, seq, f.n)
	}
}

func TestWorkerControls(t *testing.T) {
	f := &fakeEngine{ip: "172.17.0.5"}
	job, _ := decodePoll([]byte(envelope(taskJSON)), "n")
	job.Boot = nil
	for _, tc := range []struct{ op, reply, want string }{
		{"pause", `{"ok":true,"status":"paused","employee":"emp"}`, "paused"},
		{"resume", `{"ok":true,"status":"running","employee":"emp"}`, "running"},
		{"state", `{"ok":true,"status":"idle"}`, "idle"},
		{"state", `{"ok":true,"status":"running","employee":"wrong"}`, "failed"},
	} {
		job.Op = tc.op
		x := executor{engine: f, image: job.Image, http: &http.Client{Transport: roundTrip(func(r *http.Request) (*http.Response, error) {
			b, _ := io.ReadAll(r.Body)
			if string(b) != "{}" || r.URL.Path != "/"+tc.op {
				t.Error("wrong control")
			}
			return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(tc.reply))}, nil
		})}}
		if r := x.execute(context.Background(), identity{}, *job); r.Status != tc.want || f.n != 0 {
			t.Fatal(r)
		}
	}
	job.Op = "activate"
	ctx, cancel := context.WithTimeout(context.Background(), time.Millisecond)
	defer cancel()
	x := executor{engine: f, image: job.Image, interval: time.Second}
	if r := x.execute(ctx, identity{}, *job); r.Code != "TASK_TIMEOUT" {
		t.Fatal(r)
	}
}

func TestSignedN2(t *testing.T) {
	var pub []byte
	seq, receipts := 0, 0
	c := fixture(t, func(w http.ResponseWriter, r *http.Request) {
		raw, _ := io.ReadAll(r.Body)
		var m map[string]any
		json.Unmarshal(raw, &m)
		if r.URL.Path == "/node/register" {
			pub, _ = base64.StdEncoding.DecodeString(m["publicKey"].(string))
			io.WriteString(w, `{"ok":true,"nodeId":"n"}`)
			return
		}
		seq++
		sig, _ := base64.StdEncoding.DecodeString(r.Header.Get("X-Node-Signature"))
		if !ed25519.Verify(pub, raw, sig) || m["seq"] != float64(seq) || m["nodeId"] != "n" || m["tenantId"] != "t" || strings.Contains(string(raw), "secret") {
			t.Error("signature, privacy or sequence")
		}
		switch r.URL.Path {
		case "/node/poll":
			if len(m) != 3 {
				t.Error("poll")
			}
			io.WriteString(w, envelope(taskJSON))
			return
		case "/node/receipt":
			receipts++
			if len(m) != 9 || m["status"] != "failed" || m["errorCode"] != "IMAGE_MISMATCH" || m["containerId"] != "" || m["taskId"] != "job" {
				t.Error(m)
			}
			if receipts == 1 {
				w.WriteHeader(503)
				return
			}
		case "/node/report":
			json.NewEncoder(w).Encode(map[string]any{"ok": true, "nodeId": "n", "seq": seq})
			return
		default:
			t.Error(r.URL.Path)
		}
		io.WriteString(w, `{"ok":true,"nodeId":"n","taskId":"job"}`)
	})
	c.policy = c.ca + ".json"
	body := `{"network":"internal","imageId":"sha256:` + strings.Repeat("b", 64) + `","socket":"/nonexistent","slotWrapPath":"` + c.ca + `","env":{"DE_INTERNAL_TOKEN":"secret_fake_123456789","DE_MODEL_URL":"test","DE_IM_URL":"test"},"nanoCPUs":1,"memory":9999999,"pidsLimit":1}`
	if err := os.WriteFile(c.policy, []byte(body), 0644); err != nil {
		t.Fatal(err)
	}
	os.Chmod(c.policy, 0644)
	if run(c) == nil || pub != nil {
		t.Fatal("unsafe policy")
	}
	os.Chmod(c.policy, 0600)
	if run(c) == nil || receipts != 1 {
		t.Fatal("lost receipt")
	}
	if err := run(c); err != nil || receipts != 2 || seq != 6 {
		t.Fatal(err, receipts, seq)
	}
	b, _ := os.ReadFile(c.state + "/identity.json")
	if strings.Contains(string(b), "secret") {
		t.Fatal("retained boot or policy")
	}
}
