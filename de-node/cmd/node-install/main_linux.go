// Linux amd64 reporter installer. No shell, Python, downloads or automatic privilege escalation.
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"crypto/x509"
	"debug/elf"
	"encoding/json"
	"encoding/pem"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/user"
	"path/filepath"
	"regexp"
	"runtime"
	"strconv"
	"strings"
	"syscall"
	"time"
)

const unit = "de-node.service"
const unitHash = "f7a5257debc609b13adc8ded39e54153a88a1f5da7335f442c09ff58b45b6d22"

var invalid = errors.New("installation input rejected")

type options struct {
	root, bundle, pin string
	live, dry         bool
}

func hash(b []byte) string { return fmt.Sprintf("%x", sha256.Sum256(b)) }
func regular(p string, limit int64, uid int, mode os.FileMode) ([]byte, error) {
	f, e := os.OpenFile(p, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if e != nil {
		return nil, e
	}
	defer f.Close()
	st, e := f.Stat()
	if e != nil || !st.Mode().IsRegular() || st.Size() < 1 || st.Size() > limit || st.Mode().Perm()&0022 != 0 {
		return nil, invalid
	}
	meta := st.Sys().(*syscall.Stat_t)
	if meta.Nlink != 1 || int(meta.Uid) != uid || mode != 0 && st.Mode().Perm() != mode {
		return nil, invalid
	}
	b, e := io.ReadAll(io.LimitReader(f, limit+1))
	if e != nil || int64(len(b)) != st.Size() {
		return nil, invalid
	}
	return b, nil
}
func verify(c options) (map[string][]byte, error) {
	dir, e := filepath.EvalSymlinks(c.bundle)
	if e != nil || dir != c.bundle || !filepath.IsAbs(dir) {
		return nil, invalid
	}
	uid := os.Geteuid()
	manifest, e := regular(filepath.Join(dir, "SHA256SUMS"), 4096, uid, 0)
	if e != nil || hash(manifest) != c.pin {
		return nil, errors.New("manifest pin mismatch")
	}
	limits := map[string]int64{"de-node": 128 << 20, unit: 65536, "server.env": 65536, "ca.pem": 65536, "enroll.json": 65536}
	files := map[string][]byte{}
	for _, line := range strings.Split(strings.TrimSuffix(string(manifest), "\n"), "\n") {
		digest, name, ok := strings.Cut(line, "  ")
		if !ok || limits[name] == 0 || files[name] != nil {
			return nil, invalid
		}
		var mode os.FileMode
		if name == "enroll.json" {
			mode = 0600
		}
		b, e := regular(filepath.Join(dir, name), limits[name], uid, mode)
		if e != nil || hash(b) != digest {
			return nil, errors.New("payload verification failed")
		}
		files[name] = b
	}
	if hash(files[unit]) != unitHash || runtime.GOARCH != "amd64" {
		return nil, errors.New("unsupported unit or architecture")
	}
	binary, e := elf.NewFile(bytes.NewReader(files["de-node"]))
	if e != nil || binary.Machine != elf.EM_X86_64 || binary.Class != elf.ELFCLASS64 {
		return nil, invalid
	}
	defer binary.Close()
	for _, p := range binary.Progs {
		if p.Type == elf.PT_INTERP {
			return nil, errors.New("dynamic node binary refused")
		}
	}
	ca, rest := pem.Decode(files["ca.pem"])
	if ca == nil || ca.Type != "CERTIFICATE" || len(bytes.TrimSpace(rest)) != 0 || !bytes.HasPrefix(files["ca.pem"], []byte("-----BEGIN CERTIFICATE-----")) {
		return nil, invalid
	}
	cert, e := x509.ParseCertificate(ca.Bytes)
	if e != nil || !cert.IsCA || time.Now().Before(cert.NotBefore) || time.Now().After(cert.NotAfter) {
		return nil, errors.New("invalid CA")
	}
	match := regexp.MustCompile(`^DE_NODE_SERVER=https://([A-Za-z0-9.-]+)(?::([0-9]{1,5}))?\n?$`).FindSubmatch(files["server.env"])
	if match == nil {
		return nil, invalid
	}
	label := regexp.MustCompile(`^[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$`)
	for _, s := range strings.Split(string(match[1]), ".") {
		if !label.MatchString(s) {
			return nil, invalid
		}
	}
	if len(match[2]) > 0 {
		port, _ := strconv.Atoi(string(match[2]))
		if port < 1 || port > 65535 {
			return nil, invalid
		}
	}
	if b := files["enroll.json"]; b != nil {
		dec := json.NewDecoder(bytes.NewReader(b))
		if tok, e := dec.Token(); e != nil || tok != json.Delim('{') {
			return nil, invalid
		}
		fields := map[string]string{}
		for dec.More() {
			k, e := dec.Token()
			name, ok := k.(string)
			var val string
			if e != nil || !ok || fields[name] != "" || dec.Decode(&val) != nil || val == "" {
				return nil, invalid
			}
			fields[name] = val
		}
		if _, e := dec.Token(); e != nil || dec.Decode(new(any)) != io.EOF || len(fields) != 3 || !regexp.MustCompile(`^[a-zA-Z0-9_-]{1,80}$`).MatchString(fields["tenantId"]) || !regexp.MustCompile(`^[0-9a-f]{32}$`).MatchString(fields["nodeId"]) || !regexp.MustCompile(`^[A-Za-z0-9_-]{43}$`).MatchString(fields["token"]) {
			return nil, invalid
		}
	}
	return files, nil
}
func publish(path string, b []byte, mode os.FileMode, uid, gid int, exclusive bool) error {
	f, e := os.CreateTemp(filepath.Dir(path), ".de-install-")
	if e != nil {
		return e
	}
	defer os.Remove(f.Name())
	defer f.Close()
	if _, e = f.Write(b); e != nil {
		return e
	}
	if uid != os.Geteuid() {
		if e = f.Chown(uid, gid); e != nil {
			return e
		}
	}
	if e = f.Chmod(mode); e != nil {
		return e
	}
	if e = f.Sync(); e != nil {
		return e
	}
	if e = f.Close(); e != nil {
		return e
	}
	if exclusive {
		return os.Link(f.Name(), path)
	}
	return os.Rename(f.Name(), path)
}

type change struct {
	path           string
	mode           os.FileMode
	previous, body []byte
}

func install(c options, activate func(bool) error) error {
	if c.live {
		if c.root != "" || os.Geteuid() != 0 || activate == nil {
			return invalid
		}
		c.root = "/"
	} else if c.root == "/" || !filepath.IsAbs(c.root) {
		return invalid
	}
	root, e := filepath.EvalSymlinks(c.root)
	if e != nil || root != c.root {
		return invalid
	}
	dir, e := os.Open(root)
	if e != nil {
		return e
	}
	defer dir.Close()
	owner := os.Geteuid()
	st, e := dir.Stat()
	if e != nil || !st.IsDir() || int(st.Sys().(*syscall.Stat_t).Uid) != owner || !c.live && st.Mode().Perm() != 0700 {
		return invalid
	}
	if e = syscall.Flock(int(dir.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); e != nil {
		return e
	}
	files, e := verify(c)
	if e != nil {
		return e
	}
	uid, gid := owner, os.Getegid()
	if c.live {
		if _, e = os.Stat("/run/systemd/system"); e != nil {
			return e
		}
		u, e := user.Lookup("de-node")
		if e != nil {
			return e
		}
		group, e := user.LookupGroup("de-node")
		if e != nil || u.Gid != group.Gid {
			return invalid
		}
		groups, e := u.GroupIds()
		if e != nil || len(groups) != 1 || groups[0] != group.Gid {
			return invalid
		}
		uid, _ = strconv.Atoi(u.Uid)
		gid, _ = strconv.Atoi(u.Gid)
		if uid <= 0 || gid <= 0 {
			return invalid
		}
	}
	state := filepath.Join(root, "var/lib/de-node")
	var dirs []string
	for _, name := range []string{"usr", "usr/local", "usr/local/bin", "etc", "etc/systemd", "etc/systemd/system", "etc/de-node", "var", "var/lib", "var/lib/de-node"} {
		p := filepath.Join(root, name)
		entry, e := os.Lstat(p)
		if os.IsNotExist(e) {
			dirs = append(dirs, p)
			continue
		}
		expected := owner
		if p == state {
			expected = uid
		}
		if e != nil || !entry.IsDir() || int(entry.Sys().(*syscall.Stat_t).Uid) != expected || entry.Mode().Perm()&0022 != 0 || p == state && entry.Mode().Perm() != 0700 {
			return invalid
		}
	}
	seed := true
	for _, name := range []string{"identity.json", "enroll.json"} {
		_, e := regular(filepath.Join(state, name), 1<<20, uid, 0600)
		if os.IsNotExist(e) {
			continue
		}
		if e != nil {
			return e
		}
		seed = false
	}
	if seed && files["enroll.json"] == nil {
		return errors.New("missing enrollment")
	}
	var changes []change
	for _, name := range []string{"etc/de-node/ca.pem", "etc/de-node/server.env", "etc/systemd/system/de-node.service", "usr/local/bin/de-node"} {
		p := filepath.Join(root, name)
		base := filepath.Base(p)
		mode := os.FileMode(0644)
		if base == "de-node" {
			mode = 0755
		}
		old, e := regular(p, 128<<20, owner, mode)
		if e != nil && !os.IsNotExist(e) {
			return e
		}
		if bytes.Equal(old, files[base]) {
			continue
		}
		if old != nil && (base == "ca.pem" || base == "server.env" || base == unit) {
			return errors.New("trust change refused")
		}
		changes = append(changes, change{p, mode, old, files[base]})
	}
	if c.live {
		if _, err := os.Stat("/usr/bin/systemctl"); err != nil {
			return err
		}
		if seed {
			for _, p := range []string{"/etc/systemd/system/de-node.service", "/usr/lib/systemd/system/de-node.service", "/usr/local/bin/de-node"} {
				if _, err := os.Lstat(p); !os.IsNotExist(err) {
					return errors.New("existing deployment needs review")
				}
			}
		}
		for _, p := range []string{"/etc/systemd/system/de-node.service.d", "/run/systemd/system/de-node.service.d", "/usr/lib/systemd/system/de-node.service.d", "/run/systemd/system/de-node.service"} {
			if _, err := os.Lstat(p); !os.IsNotExist(err) {
				return errors.New("unmanaged unit override")
			}
		}
	}
	if c.dry {
		return nil
	}
	for _, p := range dirs {
		mode := os.FileMode(0755)
		if p == state {
			mode = 0700
		}
		if e = os.Mkdir(p, mode); e != nil {
			return e
		}
		if p == state && c.live {
			if e = os.Chown(p, uid, gid); e != nil {
				return e
			}
		}
	}
	if seed {
		if e = publish(filepath.Join(state, "enroll.json"), files["enroll.json"], 0600, uid, gid, true); e != nil {
			return e
		}
	}
	written := 0
	for _, item := range changes {
		if e = publish(item.path, item.body, item.mode, owner, gid, false); e != nil {
			break
		}
		written++
	}
	attempted := e == nil && activate != nil
	if attempted {
		e = activate(written > 0 || seed)
	}
	if e != nil {
		var rollback error
		if attempted && c.live && written > 0 {
			if err := systemctl("stop", unit); err != nil {
				return errors.Join(e, errors.New("stop failed; inspect service before rollback"), err)
			}
			if seed {
				rollback = errors.Join(rollback, systemctl("disable", unit))
			}
		}
		for i := written - 1; i >= 0; i-- {
			item := changes[i]
			var r error
			if item.previous == nil {
				r = os.Remove(item.path)
			} else {
				r = publish(item.path, item.previous, item.mode, owner, gid, false)
			}
			rollback = errors.Join(rollback, r)
		}
		if attempted && c.live && written > 0 {
			rollback = errors.Join(rollback, systemctl("daemon-reload"))
			if !seed && rollback == nil {
				rollback = systemctl("start", unit)
			}
		}
		return errors.Join(e, rollback)
	}
	return nil
}
func systemctl(args ...string) error {
	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "/usr/bin/systemctl", args...)
	cmd.Env = []string{"PATH=/usr/bin:/bin", "LANG=C"}
	return cmd.Run()
}
func start(changed bool) error {
	if e := systemctl("daemon-reload"); e != nil {
		return e
	}
	if e := systemctl("enable", unit); e != nil {
		return e
	}
	op := "start"
	if changed {
		op = "restart"
	}
	if e := systemctl(op, unit); e != nil {
		return e
	}
	time.Sleep(3 * time.Second)
	return systemctl("is-active", "--quiet", unit)
}
func main() {
	var c options
	flag.StringVar(&c.root, "root", "", "absolute private staging root")
	flag.StringVar(&c.bundle, "bundle", "", "absolute payload directory")
	flag.StringVar(&c.pin, "manifest-sha256", "", "independently pinned manifest SHA256")
	flag.BoolVar(&c.live, "live", false, "explicitly install to local systemd host")
	flag.BoolVar(&c.dry, "dry-run", false, "preflight without writes")
	stage := flag.Bool("receive-stage", false, "receive restricted SSH payload on stdin")
	apply := flag.Bool("receive-install", false, "verify approved payload and install")
	flag.Parse()
	if *stage || *apply {
		if flag.NArg() != 0 || c.dry || c.bundle != "" || c.pin != "" || *stage && *apply {
			os.Exit(2)
		}
		if *stage {
			if c.live {
				os.Exit(2)
			}
			home := c.root
			if home == "" {
				account, e := user.Current()
				if e != nil {
					os.Exit(2)
				}
				home = account.HomeDir
			}
			pin, e := stageFrame(home, os.Stdin)
			if e != nil {
				fmt.Fprintln(os.Stderr, "STAGE_REJECTED")
				os.Exit(1)
			}
			fmt.Println(pin)
		} else if receive(c.root, c.live, os.Stdin) != nil {
			fmt.Fprintln(os.Stderr, "INSTALL_REJECTED")
			os.Exit(1)
		}
		return
	}
	var action func(bool) error
	if c.live {
		action = start
	}
	if e := install(c, action); e != nil {
		fmt.Fprintln(os.Stderr, "installation rejected:", e)
		os.Exit(1)
	}
	fmt.Printf("verified live=%t dryRun=%t\n", c.live, c.dry)
}
