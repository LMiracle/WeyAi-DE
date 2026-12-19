package main

import (
	"bytes"
	"crypto/sha256"
	"fmt"
	"golang.org/x/crypto/ssh"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
	"time"
)

func TestUpload(t *testing.T) {
	dir := t.TempDir()
	if err := os.Chmod(dir, 0700); err != nil {
		t.Fatal(err)
	}
	host, user := signer(t), signer(t)
	cfg := &ssh.ServerConfig{PublicKeyCallback: func(c ssh.ConnMetadata, k ssh.PublicKey) (*ssh.Permissions, error) {
		if c.User() == "qa" && ssh.FingerprintSHA256(k) == ssh.FingerprintSHA256(user.PublicKey()) {
			return nil, nil
		}
		return nil, errAuth
	}}
	cfg.AddHostKey(host)
	ln, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	done := make(chan error, 1)
	go func() {
		conn, e := ln.Accept()
		if e != nil {
			done <- e
			return
		}
		defer conn.Close()
		conn.SetDeadline(time.Now().Add(60 * time.Second))
		sc, chans, requests, e := ssh.NewServerConn(conn, cfg)
		if e != nil {
			done <- e
			return
		}
		defer sc.Close()
		go ssh.DiscardRequests(requests)
		for _, command := range []string{probe, receiveCommand} {
			ch := <-chans
			if ch == nil || ch.ChannelType() != "session" {
				done <- errPolicy
				return
			}
			stream, reqs, e := ch.Accept()
			if e != nil {
				done <- e
				return
			}
			r := <-reqs
			var cmd struct{ Command string }
			if r == nil || r.Type != "exec" || ssh.Unmarshal(r.Payload, &cmd) != nil || cmd.Command != command {
				done <- errPolicy
				return
			}
			r.Reply(true, nil)
			p := exec.Command("/bin/sh", "-c", command)
			p.Dir = dir
			p.Env = []string{"PATH=/usr/bin:/bin", "HOME=" + dir}
			p.Stdout = stream
			if command == receiveCommand {
				p.Stdin = stream
			}
			p.Stderr = os.Stderr
			e = p.Run()
			code := uint32(0)
			if e != nil {
				code = 1
			}
			stream.SendRequest("exit-status", false, ssh.Marshal(struct{ Status uint32 }{code}))
			stream.Close()
			if e != nil {
				done <- e
				return
			}
		}
		done <- nil
	}()
	src := os.Getenv("NODE_QA_BUNDLE")
	if src == "" {
		src = t.TempDir()
		os.Chmod(src, 0700)
		manifest := ""
		for _, n := range []string{"de-node", "de-node.service", "ca.pem", "server.env", "enroll.json"} {
			body := []byte("fixture-" + n)
			if e := os.WriteFile(filepath.Join(src, n), body, 0600); e != nil {
				t.Fatal(e)
			}
			manifest += fmt.Sprintf("%x  %s\n", sha256.Sum256(body), n)
		}
		os.WriteFile(filepath.Join(src, "SHA256SUMS"), []byte(manifest), 0600)
	}
	manifest, e := os.ReadFile(filepath.Join(src, "SHA256SUMS"))
	if e != nil {
		t.Fatal(e)
	}
	digest := fmt.Sprintf("%x", sha256.Sum256(manifest))
	target := Target{Address: ln.Addr().String(), User: "qa", Fingerprint: ssh.FingerprintSHA256(host.PublicKey())}
	if _, e := upload(target, user, src, "bad"); e == nil {
		t.Fatal("unverified manifest")
	}
	ack, e := upload(target, user, src, digest)
	if e != nil {
		t.Fatal(e)
	}
	if err := <-done; err != nil {
		t.Fatal(err)
	}
	dest := filepath.Join(dir, ".weyai-node-inbox", digest)
	if ack != digest {
		t.Fatal("wrong ack")
	}
	for _, name := range []string{"de-node", "de-node.service", "ca.pem", "server.env", "enroll.json", "SHA256SUMS"} {
		a, e := os.ReadFile(filepath.Join(src, name))
		b, err := os.ReadFile(filepath.Join(dest, name))
		st, es := os.Stat(filepath.Join(dest, name))
		if e != nil || err != nil || es != nil || st.Mode().Perm() != 0600 || sha256.Sum256(a) != sha256.Sum256(b) {
			t.Fatal(name)
		}
	}
	// Lost acknowledgement: replay must verify the previous private directory,
	// not replace it. Damaged bytes must never produce a success acknowledgement.
	payload, err := frame(src, digest)
	if err != nil {
		t.Fatal(err)
	}
	receive := func(b []byte) (string, error) {
		cmd := exec.Command("/bin/sh", "-c", receiveCommand)
		cmd.Env = []string{"HOME=" + dir, "PATH=/bin:/usr/bin"}
		cmd.Stdin = bytes.NewReader(b)
		out, e := cmd.Output()
		return string(out), e
	}
	prior, _ := os.Stat(dest)
	if out, e := receive(payload); e != nil || out != digest+"\n" {
		t.Fatal("retry failed", e)
	}
	payload[len(payload)-1] ^= 1
	if out, e := receive(payload); e == nil || out != "" {
		t.Fatal("tampered upload accepted")
	}
	current, err := os.Stat(dest)
	if err != nil || !os.SameFile(prior, current) {
		t.Fatal("committed directory replaced")
	}
	items, err := os.ReadDir(filepath.Dir(dest))
	if err != nil || len(items) != 1 {
		t.Fatal("staging residue")
	}
	t.Log("verified replay, corruption rejection, no residue")
	if installer := os.Getenv("NODE_QA_INSTALLER"); installer != "" {
		stage := os.Getenv("NODE_QA_STAGE")
		cmd := exec.Command("python3", "-IB", installer, "--root", stage, "--bundle", dest, "--manifest-sha256", digest)
		cmd.Stdout = os.Stdout
		cmd.Stderr = os.Stderr
		if e := cmd.Run(); e != nil {
			t.Fatal(e)
		}
	}
}
