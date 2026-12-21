package main

import (
	"crypto/ed25519"
	"crypto/rand"
	"encoding/pem"
	"golang.org/x/crypto/ssh"
	"net"
	"testing"
	"time"
)

// Bind a temporary peer only to this test host. It accepts the fixed read-only probe only.
func TestManaged44(t *testing.T) {
	var ip string
	addrs, _ := net.InterfaceAddrs()
	for _, a := range addrs {
		if n, ok := a.(*net.IPNet); ok && n.IP.To4() != nil && n.IP.IsPrivate() {
			ip = n.IP.String()
			break
		}
	}
	if ip == "" {
		t.Skip("no private interface")
	}
	ln, e := net.Listen("tcp4", net.JoinHostPort(ip, "0"))
	if e != nil {
		t.Fatal(e)
	}
	defer ln.Close()
	host := signer(t)
	pub, priv, _ := ed25519.GenerateKey(rand.Reader)
	pubSSH, _ := ssh.NewPublicKey(pub)
	block, _ := ssh.MarshalPrivateKeyWithPassphrase(priv, "qa", []byte("test-only"))
	cfg := &ssh.ServerConfig{PasswordCallback: func(c ssh.ConnMetadata, p []byte) (*ssh.Permissions, error) {
		if c.User() == "qa" && string(p) == "only-for-unit-test" {
			return nil, nil
		}
		return nil, errAuth
	}, PublicKeyCallback: func(c ssh.ConnMetadata, k ssh.PublicKey) (*ssh.Permissions, error) {
		if c.User() == "qa" && ssh.FingerprintSHA256(k) == ssh.FingerprintSHA256(pubSSH) {
			return nil, nil
		}
		return nil, errAuth
	}}
	cfg.AddHostKey(host)
	go func() {
		for {
			sock, e := ln.Accept()
			if e != nil {
				return
			}
			go func() {
				defer sock.Close()
				sock.SetDeadline(time.Now().Add(10 * time.Second))
				conn, chans, requests, e := ssh.NewServerConn(sock, cfg)
				if e != nil {
					return
				}
				defer conn.Close()
				go ssh.DiscardRequests(requests)
				for ch := range chans {
					channel, reqs, e := ch.Accept()
					if e != nil {
						return
					}
					for req := range reqs {
						var payload struct{ Command string }
						if req.Type != "exec" || ssh.Unmarshal(req.Payload, &payload) != nil || payload.Command != inspect44 {
							req.Reply(false, nil)
							return
						}
						req.Reply(true, nil)
						channel.Write([]byte("qa-linux x86_64 16000000 no no yes no\n"))
						channel.SendRequest("exit-status", false, ssh.Marshal(struct{ Status uint32 }{0}))
						channel.Close()
						break
					}
				}
			}()
		}
	}()
	in := managedInput{Target: Target{Address: ln.Addr().String(), User: "qa", Fingerprint: ssh.FingerprintSHA256(host.PublicKey())}, Method: "password", Secret: "only-for-unit-test"}
	t.Setenv("DE_SSH_ALLOW", in.Address)
	for _, method := range []string{"password", "key"} {
		if method == "key" {
			in.Method = method
			in.Secret = string(pem.EncodeToMemory(block))
			in.Passphrase = "test-only"
		}
		c, e := managedConnect(in)
		if e != nil {
			t.Fatal(e)
		}
		res, e := check44(c)
		c.Close()
		if e != nil || res["hostname"] != "qa-linux" || res["admin"] != true {
			t.Fatal(e, res)
		}
		t.Log(method, "PASS")
	}
	in.Fingerprint = ssh.FingerprintSHA256(signer(t).PublicKey())
	if _, e = managedConnect(in); e != errHost {
		t.Fatal("pin mismatch accepted", e)
	}
}
