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
	"testing"
	"time"
)

func signer(t *testing.T) ssh.Signer {
	t.Helper()
	_, k, e := ed25519.GenerateKey(rand.Reader)
	if e != nil {
		t.Fatal(e)
	}
	s, e := ssh.NewSignerFromKey(k)
	if e != nil {
		t.Fatal(e)
	}
	return s
}

// Ephemeral, loopback only. This peer cannot run arbitrary SSH commands.
func TestPreflight(t *testing.T) {
	server, key := signer(t), signer(t)
	cfg := &ssh.ServerConfig{PublicKeyCallback: func(c ssh.ConnMetadata, k ssh.PublicKey) (*ssh.Permissions, error) {
		if c.User() != "qa" || ssh.FingerprintSHA256(k) != ssh.FingerprintSHA256(key.PublicKey()) {
			return nil, errAuth
		}
		return nil, nil
	}}
	cfg.AddHostKey(server)
	ln, e := net.Listen("tcp4", "127.0.0.1:0")
	if e != nil {
		t.Fatal(e)
	}
	defer ln.Close()
	done := make(chan int, 1)
	go func() {
		count := 0
		defer func() { done <- count }()
		for i := 0; i < 3; i++ {
			socket, e := ln.Accept()
			if e != nil {
				return
			}
			socket.SetDeadline(time.Now().Add(12 * time.Second))
			conn, chans, requests, e := ssh.NewServerConn(socket, cfg)
			if e != nil {
				socket.Close()
				continue
			}
			go ssh.DiscardRequests(requests)
			for ch := range chans {
				if ch.ChannelType() != "session" {
					ch.Reject(ssh.Prohibited, "session only")
					continue
				}
				c, reqs, _ := ch.Accept()
				for req := range reqs {
					var cmd struct{ Command string }
					if req.Type != "exec" || ssh.Unmarshal(req.Payload, &cmd) != nil || cmd.Command != probe {
						req.Reply(false, nil)
						continue
					}
					count++
					req.Reply(true, nil)
					p := exec.Command("/bin/sh", "-c", probe)
					p.Stdout = c
					status := uint32(0)
					if p.Run() != nil {
						status = 1
					}
					c.SendRequest("exit-status", false, ssh.Marshal(struct{ Status uint32 }{status}))
					c.Close()
					break
				}
			}
			conn.Close()
		}
	}()
	target := Target{Address: ln.Addr().String(), User: "qa", Fingerprint: ssh.FingerprintSHA256(server.PublicKey())}
	bad := target
	bad.Fingerprint = ssh.FingerprintSHA256(signer(t).PublicKey())
	if _, e := inspect(bad, key); e != errHost {
		t.Fatalf("wrong host key: %v", e)
	}
	if _, e := inspect(target, signer(t)); e != errAuth {
		t.Fatalf("wrong user key: %v", e)
	}
	out, e := inspect(target, key)
	if e != nil {
		t.Fatal(e)
	}
	if out.OS != "Linux" || out.Arch != "x86_64" || out.FreeKiB == 0 {
		t.Fatal(out)
	}
	if n := <-done; n != 1 {
		t.Fatalf("pre-auth exec: %d", n)
	}
	b, _ := json.Marshal(out)
	t.Log(string(b))
}
func TestPolicy(t *testing.T) {
	for _, addr := range []string{"host:22", "192.168.1.1:0", "0.0.0.0:22", "169.254.169.254:22", "127.0.0.1:22", "10.0.0.1:22;echo"} {
		if allowed(addr) {
			t.Fatal(addr)
		}
	}
	if !allowed("192.168.1.2:22") {
		t.Fatal("private endpoint denied")
	}
	if _, e := parse([]byte("Linux x86_64 99999999 1 1 1 1 1 injected")); e == nil {
		t.Fatal("unbounded reply")
	}
	p := t.TempDir() + "/key"
	os.WriteFile(p, []byte("invalid"), 0644)
	if _, e := loadKey(p); e == nil {
		t.Fatal("key policy")
	}
}

// Disposable same-container SSH peer for the real administrative UI test.
func TestConsolePeer(t *testing.T) {
	if os.Getenv("DE_QA_SSH") != "fixture" {
		t.Skip("isolated only")
	}
	ip := os.Getenv("DE_QA_IP")
	if !allowed(ip + ":2222") {
		t.Fatal("fixture IP")
	}
	ln, e := net.Listen("tcp4", ip+":2222")
	if e != nil {
		t.Fatal(e)
	}
	defer ln.Close()
	server := signer(t)
	_, key, e := ed25519.GenerateKey(rand.Reader)
	if e != nil {
		t.Fatal(e)
	}
	priv, e := ssh.MarshalPrivateKey(key, "fixture")
	if e != nil {
		t.Fatal(e)
	}
	pub, _ := ssh.NewSignerFromKey(key)
	cfg := &ssh.ServerConfig{PublicKeyCallback: func(c ssh.ConnMetadata, k ssh.PublicKey) (*ssh.Permissions, error) {
		if c.User() == "qa" && ssh.FingerprintSHA256(k) == ssh.FingerprintSHA256(pub.PublicKey()) {
			return nil, nil
		}
		return nil, errAuth
	}}
	cfg.AddHostKey(server)
	dir := "/data/targets/" + os.Getenv("DE_QA_TENANT")
	if e = os.MkdirAll(dir, 0700); e != nil {
		t.Fatal(e)
	}
	b, _ := json.Marshal(Target{Address: ln.Addr().String(), User: "qa", Fingerprint: ssh.FingerprintSHA256(server.PublicKey())})
	if os.WriteFile(dir+"/fixture.key", pem.EncodeToMemory(priv), 0600) != nil || os.WriteFile(dir+"/fixture.json", b, 0600) != nil {
		t.Fatal("fixture policy")
	}
	s, e := ln.Accept()
	if e != nil {
		t.Fatal(e)
	}
	defer s.Close()
	s.SetDeadline(time.Now().Add(12 * time.Second))
	c, channels, reqs, e := ssh.NewServerConn(s, cfg)
	if e != nil {
		t.Fatal(e)
	}
	defer c.Close()
	go ssh.DiscardRequests(reqs)
	ch := <-channels
	if ch.ChannelType() != "session" {
		t.Fatal("channel")
	}
	stream, requests, e := ch.Accept()
	if e != nil {
		t.Fatal(e)
	}
	defer stream.Close()
	r := <-requests
	var cmd struct{ Command string }
	if r.Type != "exec" || ssh.Unmarshal(r.Payload, &cmd) != nil || cmd.Command != probe {
		t.Fatal("not the fixed probe")
	}
	r.Reply(true, nil)
	proc := exec.Command("/bin/sh", "-c", probe)
	proc.Stdout = stream
	if proc.Run() != nil {
		t.Fatal("probe")
	}
	stream.SendRequest("exit-status", false, ssh.Marshal(struct{ Status uint32 }{0}))
}
