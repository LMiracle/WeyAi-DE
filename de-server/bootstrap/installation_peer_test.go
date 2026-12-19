package main

import (
	"crypto/ed25519"
	"crypto/rand"
	"encoding/json"
	"encoding/pem"
	"golang.org/x/crypto/ssh"
	"net"
	"os"
	"os/exec"
	"regexp"
	"testing"
	"time"
)

// Opt-in disposable fixture. Only fixed operations; no shell requests from the caller.
func TestInstallationPeer(t *testing.T) {
	if os.Getenv("DE_INSTALL_FIXTURE") != "isolated" {
		t.Skip("isolated only")
	}
	tenant := os.Getenv("DE_QA_TENANT")
	ip := os.Getenv("DE_QA_IP")
	if !regexp.MustCompile(`^[A-Za-z0-9_-]{1,80}$`).MatchString(tenant) || !allowed(ip+":2223") || os.Geteuid() != 65534 {
		t.Fatal("scope")
	}
	host := signer(t)
	_, key, e := ed25519.GenerateKey(rand.Reader)
	if e != nil {
		t.Fatal(e)
	}
	priv, e := ssh.MarshalPrivateKey(key, "qa")
	if e != nil {
		t.Fatal(e)
	}
	user, _ := ssh.NewSignerFromKey(key)
	cfg := &ssh.ServerConfig{PublicKeyCallback: func(c ssh.ConnMetadata, k ssh.PublicKey) (*ssh.Permissions, error) {
		if c.User() == "qa" && ssh.FingerprintSHA256(k) == ssh.FingerprintSHA256(user.PublicKey()) {
			return nil, nil
		}
		return nil, errAuth
	}}
	cfg.AddHostKey(host)
	ln, e := net.Listen("tcp4", ip+":2223")
	if e != nil {
		t.Fatal(e)
	}
	defer ln.Close()
	dir := "/data/targets/" + tenant
	if e = os.MkdirAll(dir, 0700); e != nil {
		t.Fatal(e)
	}
	b, _ := json.Marshal(Target{Address: ln.Addr().String(), User: "qa", Fingerprint: ssh.FingerprintSHA256(host.PublicKey())})
	if os.WriteFile(dir+"/stage.key", pem.EncodeToMemory(priv), 0600) != nil || os.WriteFile(dir+"/stage.json", b, 0600) != nil {
		t.Fatal("policy")
	}
	for _, commands := range [][]string{{probe}, {probe, nativeStage}, {installCommand}} {
		sock, e := ln.Accept()
		if e != nil {
			t.Fatal(e)
		}
		sock.SetDeadline(time.Now().Add(45 * time.Second))
		sc, chans, requests, e := ssh.NewServerConn(sock, cfg)
		if e != nil {
			t.Fatal(e)
		}
		go ssh.DiscardRequests(requests)
		for _, op := range commands {
			ch := <-chans
			if ch == nil || ch.ChannelType() != "session" {
				t.Fatal("missing session")
			}
			c, reqs, e := ch.Accept()
			if e != nil {
				t.Fatal(e)
			}
			r := <-reqs
			var cmd struct{ Command string }
			if r == nil || r.Type != "exec" || ssh.Unmarshal(r.Payload, &cmd) != nil || cmd.Command != op {
				t.Fatal("command mismatch")
			}
			r.Reply(true, nil)
			var p *exec.Cmd
			switch op {
			case probe:
				// The test container has no systemd. Advertise the two simulated prerequisites only here.
				c.Write([]byte("Linux x86_64 2097152 1 0 1 0 0\n"))
			case nativeStage:
				p = exec.Command("/node-install", "--receive-stage", "--root", "/data/staged")
			case installCommand:
				p = exec.Command("/node-install", "--receive-install", "--root", "/data/staged")
			}
			if p != nil {
				p.Env = []string{"PATH=/no-interpreters", "HOME=/data/staged"}
				p.Stdin = c
				p.Stdout = c
				p.Stderr = os.Stderr
				if e = p.Run(); e != nil {
					t.Fatal(e)
				}
			}
			c.SendRequest("exit-status", false, ssh.Marshal(struct{ Status uint32 }{0}))
			c.Close()
		}
		sc.Wait()
		sc.Close()
	}
}
