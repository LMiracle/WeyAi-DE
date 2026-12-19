package main

import (
	"io"
	"net"
	"strings"
	"testing"
	"time"

	"golang.org/x/crypto/ssh"
)

func TestInstall(t *testing.T) {
	digest := strings.Repeat("a", 64)
	ack := `{"manifest":"` + digest + `", "stage":"installed"}` + "\n"
	for _, bad := range []string{"", strings.ToUpper(digest), digest + "\n", digest + ";id"} {
		if install(Target{}, nil, bad) != errPolicy {
			t.Fatal("digest policy")
		}
	}
	for _, tc := range []struct {
		name, out string
		status    uint32
		want      error
	}{
		{"ok", ack, 0, nil}, {"host", ack, 0, errHost}, {"exit", ack, 1, errInstall},
		{"stage", strings.Replace(ack, "installed", "verified", 1), 0, errInstall},
		{"digest", strings.Replace(ack, digest, strings.Repeat("b", 64), 1), 0, errInstall},
		{"duplicate", `{"stage":"installed",` + ack[1:], 0, errInstall},
		{"extra", `{"other":1,` + ack[1:], 0, errInstall},
		{"case", strings.Replace(ack, "stage", "Stage", 1), 0, errInstall},
		{"trailer", ack + "{}", 0, errInstall}, {"overflow", ack + strings.Repeat(" ", 513), 0, errInstall},
	} {
		t.Run(tc.name, func(t *testing.T) {
			host, key := signer(t), signer(t)
			cfg := &ssh.ServerConfig{PublicKeyCallback: func(c ssh.ConnMetadata, k ssh.PublicKey) (*ssh.Permissions, error) {
				if c.User() != "qa" || ssh.FingerprintSHA256(k) != ssh.FingerprintSHA256(key.PublicKey()) {
					return nil, errAuth
				}
				return nil, nil
			}}
			cfg.AddHostKey(host)
			ln, e := net.Listen("tcp4", "127.0.0.1:0")
			if e != nil {
				t.Fatal(e)
			}
			defer ln.Close()
			target := Target{ln.Addr().String(), "qa", ssh.FingerprintSHA256(host.PublicKey())}
			if tc.want == errHost {
				target.Fingerprint = ssh.FingerprintSHA256(key.PublicKey())
			}
			done := make(chan error, 1)
			go func() {
				socket, e := ln.Accept()
				if e != nil {
					done <- e
					return
				}
				defer socket.Close()
				socket.SetDeadline(time.Now().Add(5 * time.Second))
				conn, chans, requests, e := ssh.NewServerConn(socket, cfg)
				if e != nil {
					if tc.want == errHost {
						e = nil
					}
					done <- e
					return
				}
				defer conn.Close()
				go ssh.DiscardRequests(requests)
				ch := <-chans
				if ch == nil || ch.ChannelType() != "session" || tc.want == errHost {
					done <- errPolicy
					return
				}
				stream, reqs, e := ch.Accept()
				if e != nil {
					done <- e
					return
				}
				defer stream.Close()
				req := <-reqs
				var cmd struct{ Command string }
				if req == nil || req.Type != "exec" || ssh.Unmarshal(req.Payload, &cmd) != nil || cmd.Command != "/usr/local/libexec/weyai-node-install" {
					done <- errPolicy
					return
				}
				req.Reply(true, nil)
				data, e := io.ReadAll(stream)
				if e != nil || string(data) != digest+"\n" {
					done <- errPolicy
					return
				}
				io.WriteString(stream, tc.out)
				stream.SendRequest("exit-status", false, ssh.Marshal(struct{ Status uint32 }{tc.status}))
				done <- nil
			}()
			if e := install(target, key, digest); e != tc.want {
				t.Fatalf("got %v want %v", e, tc.want)
			}
			if e := <-done; e != nil {
				t.Fatal(e)
			}
		})
	}
}
