// Linux-only control-plane helper. Never accepts a command, script or path from the caller.
package main

import (
	"archive/tar"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"golang.org/x/crypto/ssh"
	"io"
	"net"
	"net/netip"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

type managedInput struct {
	Target
	Method, Secret, Passphrase string
	Invite                     map[string]string
}

const inspect44 = `set -eu
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
ok(){ if "$@" >/dev/null 2>&1;then echo yes;else echo no;fi; }
admin=no;if [ "$(id -u)" = 0 ] || sudo -n true >/dev/null 2>&1;then admin=yes;fi
installed=no;if test -e /data/weyai-de || test -e /usr/local/bin/de-node || test -e /etc/systemd/system/de-node.service;then installed=yes;fi
printf '%s %s %s %s %s %s %s\n' "$(uname -n)" "$(uname -m)" "$(df -Pk /var | awk 'END{print $4}')" "$(ok docker --version)" "$(ok docker compose version)" "$admin" "$installed"
`

var fingerprint44 = regexp.MustCompile(`^SHA256:[A-Za-z0-9+/]{43}$`)

func managedConnect(in managedInput) (*ssh.Client, error) {
	endpoint, e := netip.ParseAddrPort(in.Address)
	if e != nil || !endpoint.Addr().Is4() || endpoint.Port() == 0 || !strings.Contains(","+os.Getenv("DE_SSH_ALLOW")+",", ","+in.Address+",") || endpoint.Addr().IsLoopback() || endpoint.Addr().IsLinkLocalUnicast() || !endpoint.Addr().IsGlobalUnicast() || endpoint.Addr().String() == os.Getenv("CONTROL_IP") || !fingerprint44.MatchString(in.Fingerprint) || !regexp.MustCompile(`^[a-zA-Z_][a-zA-Z0-9_-]{0,31}$`).MatchString(in.User) {
		return nil, errPolicy
	}
	var auth ssh.AuthMethod
	switch in.Method {
	case "password":
		auth = ssh.Password(in.Secret)
	case "key":
		var signer ssh.Signer
		if in.Passphrase != "" {
			signer, e = ssh.ParsePrivateKeyWithPassphrase([]byte(in.Secret), []byte(in.Passphrase))
		} else {
			signer, e = ssh.ParsePrivateKey([]byte(in.Secret))
		}
		if e != nil {
			return nil, errors.New("SSH_KEY_INVALID")
		}
		auth = ssh.PublicKeys(signer)
	default:
		return nil, errPolicy
	}
	conn, e := net.DialTimeout("tcp", in.Address, 7*time.Second)
	if e != nil {
		return nil, errors.New("SSH_CONNECT_FAILED")
	}
	conn.SetDeadline(time.Now().Add(15 * time.Second))
	mismatch := false
	cc, ch, r, e := ssh.NewClientConn(conn, in.Address, &ssh.ClientConfig{User: in.User, Auth: []ssh.AuthMethod{auth}, HostKeyCallback: func(_ string, _ net.Addr, key ssh.PublicKey) error {
		if ssh.FingerprintSHA256(key) != in.Fingerprint {
			mismatch = true
			return errHost
		}
		return nil
	}})
	if e != nil {
		conn.Close()
		if mismatch {
			return nil, errHost
		}
		return nil, errAuth
	}
	conn.SetDeadline(time.Now().Add(29 * time.Minute))
	return ssh.NewClient(cc, ch, r), nil
}
func check44(c *ssh.Client) (map[string]any, error) {
	s, e := c.NewSession()
	if e != nil {
		return nil, errReport
	}
	defer s.Close()
	var out bounded
	s.Stdout = &out
	s.Stderr = io.Discard
	if s.Run(inspect44) != nil {
		return nil, errReport
	}
	fields := strings.Fields(out.String())
	if len(fields) != 7 || !regexp.MustCompile(`^[A-Za-z0-9_.-]{1,128}$`).MatchString(fields[0]) {
		return nil, errReport
	}
	var space uint64
	if json.Unmarshal([]byte(fields[2]), &space) != nil {
		return nil, errReport
	}
	return map[string]any{"hostname": fields[0], "arch": fields[1], "freeKiB": space, "docker": fields[3] == "yes", "compose": fields[4] == "yes", "admin": fields[5] == "yes", "installed": fields[6] == "yes"}, nil
}

const asRoot44 = `if [ "$(id -u)" = 0 ];then exec /bin/bash -euo pipefail -c `

func fixedCommand(script string) string {
	quoted := "'" + strings.ReplaceAll(script, "'", `'\''`) + "'"
	return asRoot44 + quoted + `;else exec sudo -n /bin/bash -euo pipefail -c ` + quoted + `;fi`
}
func managed(action string) error {
	var in managedInput
	dec := json.NewDecoder(io.LimitReader(os.Stdin, 131072))
	dec.DisallowUnknownFields()
	if dec.Decode(&in) != nil || dec.Decode(new(any)) != io.EOF || in.Secret == "" {
		return errPolicy
	}
	c, e := managedConnect(in)
	if e != nil {
		return e
	}
	defer c.Close()
	info, e := check44(c)
	if e != nil {
		return e
	}
	if action == "test" {
		return json.NewEncoder(os.Stdout).Encode(info)
	}
	if info["admin"] != true || info["installed"] == true || info["arch"] != "x86_64" {
		return errors.New("HOST_NOT_READY")
	}
	root := "/opt/de-node/release44"
	bad := errors.New("BUNDLE_UNAVAILABLE")
	if action != "prepare" && action != "activate" {
		return errPolicy
	}
	s, e := c.NewSession()
	if e != nil {
		return errReport
	}
	defer s.Close()
	s.Stdout = io.Discard
	s.Stderr = io.Discard
	if action == "prepare" {
		script, e := os.ReadFile(filepath.Join(root, "prepare.sh"))
		if e != nil {
			return bad
		}
		manifest, e := os.ReadFile(filepath.Join(root, "sha256.json"))
		if e != nil {
			return bad
		}
		var sums map[string]string
		if json.Unmarshal(manifest, &sums) != nil {
			return bad
		}
		files := []string{"de-node", "relay.py", "compose.yaml", "control.crt", "edge.crt", "server.tar.gz", "worker.tar.gz", "release.json", "SHA256SUMS"}
		for _, name := range files {
			f, e := os.Open(filepath.Join(root, name))
			if e != nil {
				return bad
			}
			h := sha256.New()
			_, e = io.Copy(h, f)
			f.Close()
			if e != nil || hex.EncodeToString(h.Sum(nil)) != sums[name] {
				return bad
			}
		}
		pipe, e := s.StdinPipe()
		if e != nil {
			return bad
		}
		if s.Start(fixedCommand(string(script))) != nil {
			return errReport
		}
		tw := tar.NewWriter(pipe)
		for _, name := range files {
			f, e := os.Open(filepath.Join(root, name))
			if e != nil {
				return bad
			}
			st, e := f.Stat()
			if e != nil || !st.Mode().IsRegular() {
				f.Close()
				return bad
			}
			e = tw.WriteHeader(&tar.Header{Name: name, Size: st.Size(), Mode: 0600})
			if e == nil {
				_, e = io.Copy(tw, f)
			}
			f.Close()
			if e != nil {
				break
			}
		}
		closeErr := tw.Close()
		pipe.Close()
		if e = s.Wait(); e != nil {
			if exit, ok := e.(*ssh.ExitError); ok {
				switch exit.ExitStatus() {
				case 42:
					return errors.New("DOCKER_INSTALL_FAILED")
				case 43:
					return errors.New("NODE_CALLBACK_FAILED")
				case 44:
					return errors.New("HOST_ALREADY_INSTALLED")
				}
			}
			return errors.New("INSTALL_UNCONFIRMED")
		}
		if closeErr != nil {
			return bad
		}
	} else {
		if len(in.Invite) != 3 || !regexp.MustCompile(`^[a-f0-9]{32}$`).MatchString(in.Invite["nodeId"]) || !regexp.MustCompile(`^[a-f0-9]{32}$`).MatchString(in.Invite["tenantId"]) || !regexp.MustCompile(`^[A-Za-z0-9_-]{43}$`).MatchString(in.Invite["token"]) {
			return errPolicy
		}
		script, e := os.ReadFile(filepath.Join(root, "activate.sh"))
		if e != nil {
			return bad
		}
		raw, _ := json.Marshal(in.Invite)
		s.Stdin = strings.NewReader(string(raw))
		if s.Run(fixedCommand(string(script))) != nil {
			return errors.New("INSTALL_UNCONFIRMED")
		}
	}
	return json.NewEncoder(os.Stdout).Encode(map[string]bool{"ready": true})
}
