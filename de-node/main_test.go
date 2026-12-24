//go:build linux

package main

import (
	"bytes"
	"crypto/ed25519"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"errors"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

func fixture(t *testing.T, h http.HandlerFunc) config {
	s := httptest.NewTLSServer(h)
	t.Cleanup(s.Close)
	d := t.TempDir()
	c := config{server: s.URL, state: d + "/state", enroll: d + "/secret", ca: d + "/root.pem", once: true}
	for p, b := range map[string][]byte{c.ca: pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: s.Certificate().Raw}), c.enroll: []byte(`{"tenantId":"t","nodeId":"n","token":"secret_value"}`)} {
		if err := os.WriteFile(p, b, 0600); err != nil {
			t.Fatal(err)
		}
	}
	return c
}
func TestRestart(t *testing.T) {
	var first []byte
	var pub []byte
	var c config
	reports := 0
	c = fixture(t, func(w http.ResponseWriter, r *http.Request) {
		raw, _ := io.ReadAll(r.Body)
		var m map[string]any
		if r.Method != "POST" || r.Header.Get("Content-Type") != "application/json" || json.Unmarshal(raw, &m) != nil || m["tenantId"] != "t" || m["nodeId"] != "n" {
			t.Error("bad envelope")
		}
		path := filepath.Join(c.state, "identity.json")
		st, e := os.Stat(path)
		if e != nil || st.Mode().Perm() != 0600 {
			t.Error("missing private identity")
		}
		b, _ := os.ReadFile(path)
		var saved identity
		if json.Unmarshal(b, &saved) != nil || bytes.Contains(b, []byte("secret_value")) {
			t.Error("bad state")
		}
		switch r.URL.Path {
		case "/node/register":
			if len(m) != 5 || m["token"] != "secret_value" || !regexp.MustCompile(`^[a-f0-9]{32}$`).MatchString(m["requestId"].(string)) {
				t.Error("registration")
			}
			pub, e = base64.StdEncoding.DecodeString(m["publicKey"].(string))
			if e != nil || len(pub) != 32 {
				t.Error("pubkey")
			}
			if first == nil {
				first = raw
				panic(http.ErrAbortHandler)
			}
			if !bytes.Equal(raw, first) {
				t.Error("changed retry")
			}
			io.WriteString(w, `{"ok":true,"nodeId":"n"}`)
		case "/node/report":
			reports++
			sig, e := base64.StdEncoding.DecodeString(r.Header.Get("X-Node-Signature"))
			if e != nil || !ed25519.Verify(pub, raw, sig) || len(m) != 4 || m["seq"] != float64(reports) || saved.Seq != uint64(reports) {
				t.Error("signature or sequence")
			}
			a := m["report"].(map[string]any)
			if len(a) != 25 || a["repoProbe"] != true || a["grantProbe"] != true || a["migrationImage"] != true || a["restoreInspect"] != true || a["restoreSwitch"] != true || a["restoreMerge"] != true || a["restoreAudit"] != true || a["restoreStage"] != true || a["manualBackup"] != true || a["snapshotVerify"] != true || a["ip"] != "" || a["os"] != "linux" || a["kernel"] == "" || a["hostname"] == "" {
				t.Errorf("report %v", a)
			}
			for _, k := range strings.Fields("hostname os kernel arch ip dockerVersion dockerStatus version") {
				if _, ok := a[k].(string); !ok {
					t.Error(k)
				}
			}
			for _, k := range strings.Fields("cpuCount memoryTotal memoryAvailable diskTotal diskAvailable uptime cpuPercent") {
				if n, ok := a[k].(float64); !ok || n < 0 || (k == "cpuPercent" && n > 100) {
					t.Error(k)
				}
			}
			if reports == 1 {
				w.WriteHeader(503)
				return
			}
			io.WriteString(w, `{"ok":true,"nodeId":"n","seq":2}`)
		default:
			t.Error(r.URL.Path)
		}
	})
	if run(c) == nil {
		t.Fatal("lost ack")
	}
	if _, e := os.Stat(c.enroll); e != nil {
		t.Fatal(e)
	}
	if run(c) == nil {
		t.Fatal("failed report")
	}
	if _, e := os.Stat(c.enroll); !os.IsNotExist(e) {
		t.Fatal("secret retained")
	}
	c.enroll = ""
	if e := run(c); e != nil || reports != 2 {
		t.Fatal(e, reports)
	}
}
func TestTrust(t *testing.T) {
	hits := 0
	c := fixture(t, func(w http.ResponseWriter, r *http.Request) { hits++; http.Redirect(w, r, "/other", 307) })
	if run(c) == nil || hits != 1 {
		t.Fatal("redirect")
	}
	c.server = "http://example.invalid"
	if run(c) == nil {
		t.Fatal("plaintext")
	}
	if _, err := os.Stat(c.enroll); err != nil {
		t.Fatal(err)
	}
	if localIP("192.0.2.250") || !localIP("127.0.0.1") {
		t.Fatal("IP validation")
	}
}
func TestRejectWrongNodeAndUnsafeEnrollment(t *testing.T) {
	c := fixture(t, func(w http.ResponseWriter, r *http.Request) {
		io.WriteString(w, `{"ok":true,"nodeId":"someone-else"}`)
	})
	if err := run(c); err == nil || err.Error() != "registration not acknowledged" {
		t.Fatal(err)
	}
	original, err := os.ReadFile(c.enroll)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(c.enroll, c.enroll+".link"); err != nil {
		t.Fatal(err)
	}
	c.enroll += ".link"
	if run(c) == nil {
		t.Fatal("accepted symlink")
	}
	if b, err := os.ReadFile(c.enroll); err != nil || !bytes.Equal(original, b) {
		t.Fatal("credential changed")
	}
}

func TestRejectUntrustedCertificate(t *testing.T) {
	c := fixture(t, func(w http.ResponseWriter, r *http.Request) { t.Error("request reached untrusted peer") })
	h, err := client(c)
	if err != nil {
		t.Fatal(err)
	}
	h.Transport.(*http.Transport).TLSClientConfig.RootCAs = x509.NewCertPool()
	err = post(h, c.server+"/node/register", enrollment{}, nil, "n")
	var untrusted x509.UnknownAuthorityError
	if !errors.As(err, &untrusted) {
		t.Fatal(err)
	}
}

func TestDocker(t *testing.T) {
	sock := t.TempDir() + "/docker.sock"
	l, e := net.Listen("unix", sock)
	if e != nil {
		t.Fatal(e)
	}
	defer l.Close()
	go http.Serve(l, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "GET" || r.RequestURI != "/version" {
			t.Error("unexpected call")
		}
		io.WriteString(w, `{"Version":"27.0"}`)
	}))
	if v, s := docker(sock); v != "27.0" || s != "running" {
		t.Fatal(v, s)
	}
	if v, s := docker(sock + ".missing"); v != "" || s != "unavailable" {
		t.Fatal(v, s)
	}
}

func TestOnceRejectsInvalidReportAck(t *testing.T) {
	for _, ack := range []string{"", `{}`, `{"ok":true}`, `{"ok":false,"nodeId":"n","seq":1}`, `{"ok":true,"nodeId":"x","seq":1}`, `{"ok":true,"nodeId":"n","seq":2}`, `{"ok":true,"nodeId":"n","seq":"1"}`, `{"ok":true,"nodeId":"n","seq":2,"seq":1}`, `{"OK":true,"nodeId":"n","seq":1}`, `{"ok":true,"nodeId":"n","seq":1,"extra":true}`} {
		t.Run(ack, func(t *testing.T) {
			c := fixture(t, func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path == "/node/register" {
					io.WriteString(w, `{"ok":true,"nodeId":"n"}`)
					return
				}
				io.WriteString(w, ack)
			})
			if err := run(c); err == nil || err.Error() != "report not acknowledged" {
				t.Fatal(err)
			}
		})
	}
}

func TestRecoverExpiredRetry(t *testing.T) {
	var pub []byte
	var request string
	attempts, recoveries := 0, 0
	c := fixture(t, func(w http.ResponseWriter, r *http.Request) {
		b, _ := io.ReadAll(r.Body)
		var m map[string]any
		json.Unmarshal(b, &m)
		switch r.URL.Path {
		case "/node/register":
			attempts++
			if attempts == 1 {
				pub, _ = base64.StdEncoding.DecodeString(m["publicKey"].(string))
				request = m["requestId"].(string)
				panic(http.ErrAbortHandler)
			}
			w.WriteHeader(403)
		case "/node/recover":
			recoveries++
			sig, _ := base64.StdEncoding.DecodeString(r.Header.Get("X-Node-Signature"))
			if !ed25519.Verify(pub, b, sig) || !exactObject(b, "tenantId", "nodeId", "requestId") || m["tenantId"] != "t" || m["nodeId"] != "n" || m["requestId"] != request {
				t.Error("wrong recovery proof")
			}
			if recoveries == 1 {
				io.WriteString(w, `{"ok":true,"nodeId":"other"}`)
				return
			}
			io.WriteString(w, `{"ok":true,"nodeId":"n"}`)
		case "/node/report":
			io.WriteString(w, `{"ok":true,"nodeId":"n","seq":1}`)
		default:
			t.Error(r.URL.Path)
		}
	})
	if run(c) == nil || run(c) == nil || recoveries != 1 {
		t.Fatal("missing or invalid recovery ack accepted", recoveries)
	}
	if _, err := os.Stat(c.enroll); err != nil {
		t.Fatal(err)
	}
	if err := run(c); err != nil || recoveries != 2 {
		t.Fatal(err, recoveries)
	}
	if _, err := os.Stat(c.enroll); !os.IsNotExist(err) {
		t.Fatal("invite retained")
	}
}

func TestEnrollmentLifecycle(t *testing.T) {
	var c config
	hits := 0
	c = fixture(t, func(w http.ResponseWriter, r *http.Request) {
		hits++
		if r.URL.Path == "/node/register" {
			io.WriteString(w, `{"ok":true,"nodeId":"n"}`)
			return
		}
		var msg envelopeFields
		json.NewDecoder(r.Body).Decode(&msg)
		json.NewEncoder(w).Encode(map[string]any{"ok": true, "nodeId": "n", "seq": msg.Seq})
	})
	for _, mode := range []os.FileMode{0644, 0620, 0666} {
		if err := os.Chmod(c.enroll, mode); err != nil {
			t.Fatal(err)
		}
		if run(c) == nil || hits != 0 {
			t.Fatal("unsafe enrollment accepted")
		}
	}
	if err := os.Chmod(c.enroll, 0600); err != nil {
		t.Fatal(err)
	}
	if err := run(c); err != nil {
		t.Fatal(err)
	}
	if err := run(c); err != nil {
		t.Fatal(err)
	} // same explicit path now missing
	if err := os.WriteFile(c.enroll, []byte("new invite"), 0600); err != nil {
		t.Fatal(err)
	}
	if run(c) == nil || hits != 3 {
		t.Fatal("new enrollment silently ignored")
	}
	if b, _ := os.ReadFile(c.enroll); string(b) != "new invite" {
		t.Fatal("replacement lost")
	}
}

func TestReplacedEnrollmentSurvivesRestart(t *testing.T) {
	var c config
	c = fixture(t, func(w http.ResponseWriter, r *http.Request) {
		b, err := os.ReadFile(c.enroll)
		if err != nil || os.WriteFile(c.enroll+".new", b, 0600) != nil || os.Rename(c.enroll+".new", c.enroll) != nil {
			t.Error("replace failed")
		}
		io.WriteString(w, `{"ok":true,"nodeId":"n"}`)
	})
	for i := 0; i < 2; i++ {
		if run(c) == nil {
			t.Fatal("replacement accepted")
		}
		if _, err := os.Stat(c.enroll); err != nil {
			t.Fatal(err)
		}
	}
}
