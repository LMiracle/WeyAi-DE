// Linux DE-Server helper. Target/key are provisioned by the operator, not by an HTTP caller.
package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"golang.org/x/crypto/ssh"
	"io"
	"net"
	"net/netip"
	"os"
	"regexp"
	"strconv"
	"strings"
	"syscall"
	"time"
)

var errAuth = errors.New("SSH_AUTH_FAILED")
var errHost = errors.New("SSH_HOST_KEY_MISMATCH")
var errPolicy = errors.New("SSH_POLICY_INVALID")
var errReport = errors.New("SSH_PROBE_FAILED")

// No user interpolation, no sudo or host writes, no inventory of unrelated services.
const probe = `set -eu
export PATH=/usr/bin:/bin LC_ALL=C
flag() { if "$@" >/dev/null 2>&1; then printf 1; else printf 0; fi; }
free=$(df -Pk /var | awk 'END{print $4}')
printf '%s %s %s %s %s %s %s %s\n' "$(uname -s)" "$(uname -m)" "$free" "$(flag test -d /run/systemd/system)" "$(flag python3 -IB -c 'import sys;sys.exit(sys.version_info<(3,9))')" "$(flag id -u de-node)" "$(flag test -S /var/run/docker.sock)" "$(flag test -x /usr/local/bin/de-node)"`

type Target struct {
	Address     string `json:"address"`
	User        string `json:"user"`
	Fingerprint string `json:"fingerprint"`
}
type Report struct {
	OS           string `json:"os"`
	Arch         string `json:"arch"`
	FreeKiB      uint64 `json:"freeKiB"`
	Systemd      bool   `json:"systemd"`
	Python       bool   `json:"python39"`
	ServiceUser  bool   `json:"serviceUser"`
	DockerSocket bool   `json:"dockerSocket"`
	Installed    bool   `json:"installed"`
}

func allowed(address string) bool {
	a, e := netip.ParseAddrPort(address)
	return e == nil && a.Port() > 0 && a.Addr().Is4() && a.Addr().IsPrivate()
}
func loadKey(path string) (ssh.Signer, error) {
	f, e := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if e != nil {
		return nil, errPolicy
	}
	defer f.Close()
	st, e := f.Stat()
	if e != nil || !st.Mode().IsRegular() || st.Mode().Perm()&0077 != 0 || st.Size() > 16384 {
		return nil, errPolicy
	}
	meta, ok := st.Sys().(*syscall.Stat_t)
	if !ok || int(meta.Uid) != os.Geteuid() || meta.Nlink != 1 {
		return nil, errPolicy
	}
	b, e := io.ReadAll(io.LimitReader(f, 16385))
	if e != nil {
		return nil, errPolicy
	}
	defer clear(b)
	key, e := ssh.ParsePrivateKey(b)
	if e != nil {
		return nil, errPolicy
	}
	return key, nil
}
func parse(b []byte) (r Report, e error) {
	if !regexp.MustCompile(`^[A-Za-z0-9._-]{1,32} [A-Za-z0-9._-]{1,32} [0-9]{1,16}( [01]){5}\n$`).Match(b) {
		return r, errReport
	}
	v := strings.Fields(string(b))
	r.OS, r.Arch = v[0], v[1]
	r.FreeKiB, e = strconv.ParseUint(v[2], 10, 64)
	r.Systemd = v[3] == "1"
	r.Python = v[4] == "1"
	r.ServiceUser = v[5] == "1"
	r.DockerSocket = v[6] == "1"
	r.Installed = v[7] == "1"
	return r, e
}

// Do not promote bytes.Buffer.ReadFrom: io.Copy would bypass Write's limit.
type bounded struct{ buf bytes.Buffer }

func (b *bounded) Bytes() []byte  { return b.buf.Bytes() }
func (b *bounded) String() string { return b.buf.String() }

func (b *bounded) Write(p []byte) (int, error) {
	if b.buf.Len()+len(p) > 512 {
		return 0, errReport
	}
	return b.buf.Write(p)
}
func connect(t Target, key ssh.Signer, limit time.Duration) (*ssh.Client, error) {
	if !regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_-]{0,31}$`).MatchString(t.User) || !regexp.MustCompile(`^SHA256:[A-Za-z0-9+/]{43}$`).MatchString(t.Fingerprint) {
		return nil, errPolicy
	}
	conn, e := net.DialTimeout("tcp", t.Address, 5*time.Second)
	if e != nil {
		return nil, errors.New("SSH_CONNECT_FAILED")
	}
	defer func() {
		if conn != nil {
			conn.Close()
		}
	}()
	conn.SetDeadline(time.Now().Add(limit))
	mismatch := false
	config := &ssh.ClientConfig{User: t.User, Auth: []ssh.AuthMethod{ssh.PublicKeys(key)}, HostKeyCallback: func(_ string, _ net.Addr, k ssh.PublicKey) error {
		if ssh.FingerprintSHA256(k) != t.Fingerprint {
			mismatch = true
			return errHost
		}
		return nil
	}}
	c, chans, reqs, e := ssh.NewClientConn(conn, t.Address, config)
	if mismatch {
		return nil, errHost
	}
	if e != nil {
		return nil, errAuth
	}
	conn = nil
	return ssh.NewClient(c, chans, reqs), nil
}
func inspect(t Target, key ssh.Signer) (Report, error) {
	client, e := connect(t, key, 18*time.Second)
	if e != nil {
		return Report{}, e
	}
	defer client.Close()
	return preflight(client)
}
func preflight(client *ssh.Client) (Report, error) {
	var zero Report
	s, e := client.NewSession()
	if e != nil {
		return zero, errReport
	}
	defer s.Close()
	var output bounded
	s.Stdout = &output
	s.Stderr = io.Discard
	if s.Run(probe) != nil {
		return zero, errReport
	}
	return parse(output.Bytes())
}
func run() error {
	if len(os.Args) == 3 && os.Args[1] == "managed" {
		return managed(os.Args[2])
	}
	if len(os.Args) != 2 && !(len(os.Args) == 5 && (os.Args[2] == "stage" || os.Args[2] == "stage-native")) &&
		!(len(os.Args) == 4 && os.Args[2] == "install") {
		return errPolicy
	}
	var t Target
	dec := json.NewDecoder(io.LimitReader(os.Stdin, 4096))
	dec.DisallowUnknownFields()
	if dec.Decode(&t) != nil || dec.Decode(new(any)) != io.EOF || !allowed(t.Address) {
		return errPolicy
	}
	k, e := loadKey(os.Args[1])
	if e != nil {
		return e
	}
	if len(os.Args) == 4 {
		digest := os.Args[3]
		if err := install(t, k, digest); err != nil {
			return err
		}
		return json.NewEncoder(os.Stdout).Encode(map[string]string{"stage": "installed", "manifest": digest})
	}
	if len(os.Args) == 5 {
		digest, err := sendBundle(t, k, os.Args[3], os.Args[4], os.Args[2] == "stage-native")
		if err != nil {
			return err
		}
		return json.NewEncoder(os.Stdout).Encode(map[string]string{"stage": "verified", "manifest": digest})
	}
	r, e := inspect(t, k)
	if e != nil {
		return e
	}
	return json.NewEncoder(os.Stdout).Encode(r)
}
func main() {
	if e := run(); e != nil {
		fmt.Fprintln(os.Stderr, e)
		os.Exit(1)
	}
}
