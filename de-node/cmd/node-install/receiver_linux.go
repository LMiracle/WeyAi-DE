package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"encoding/pem"
	"fmt"
	"io"
	"os"
	"os/user"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"syscall"
)

var pinRE = regexp.MustCompile(`^[a-f0-9]{64}$`)
var payloadLimits = map[string]int64{"de-node": 128 << 20, unit: 65536, "ca.pem": 65536, "server.env": 65536, "enroll.json": 65536}

func privateDir(p string, uid int) bool {
	real, e := filepath.EvalSymlinks(p)
	if e != nil || real != p || !filepath.IsAbs(p) {
		return false
	}
	st, e := os.Lstat(p)
	return e == nil && st.IsDir() && st.Mode().Perm() == 0700 && int(st.Sys().(*syscall.Stat_t).Uid) == uid
}
func acceptDigest(r io.Reader) (string, error) {
	b, e := io.ReadAll(io.LimitReader(r, 66))
	if e != nil || len(b) != 65 || b[64] != '\n' || !pinRE.Match(b[:64]) {
		return "", invalid
	}
	return string(b[:64]), nil
}
func frameSize(r io.Reader, maximum int64) (int64, error) {
	var n uint32
	if binary.Read(r, binary.BigEndian, &n) != nil || n == 0 || int64(n) > maximum {
		return 0, invalid
	}
	return int64(n), nil
}
func stageFrame(home string, r io.Reader) (string, error) {
	uid := os.Geteuid()
	if uid == 0 || !filepath.IsAbs(home) || home == "/" {
		return "", invalid
	}
	base := filepath.Join(home, ".weyai-node-inbox")
	if e := os.Mkdir(base, 0700); e != nil && !os.IsExist(e) {
		return "", e
	}
	if !privateDir(base, uid) {
		return "", invalid
	}
	pin := make([]byte, 64)
	if _, e := io.ReadFull(r, pin); e != nil || !pinRE.Match(pin) {
		return "", invalid
	}
	size, e := frameSize(r, 4096)
	if e != nil {
		return "", e
	}
	manifest := make([]byte, size)
	if _, e = io.ReadFull(r, manifest); e != nil || hash(manifest) != string(pin) {
		return "", invalid
	}
	tmp, e := os.MkdirTemp(base, ".upload-")
	if e != nil {
		return "", e
	}
	defer os.RemoveAll(tmp)
	hashes := map[string]string{}
	for _, line := range strings.Split(strings.TrimSuffix(string(manifest), "\n"), "\n") {
		sum, name, ok := strings.Cut(line, "  ")
		if !ok || !pinRE.MatchString(sum) || hashes[name] != "" || payloadLimits[name] == 0 {
			return "", invalid
		}
		n, err := frameSize(r, payloadLimits[name])
		if err != nil {
			return "", err
		}
		f, err := os.OpenFile(filepath.Join(tmp, name), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
		if err != nil {
			return "", err
		}
		h := sha256.New()
		_, err = io.CopyN(io.MultiWriter(f, h), r, n)
		if err == nil {
			err = f.Sync()
		}
		closeErr := f.Close()
		if err != nil || closeErr != nil || fmt.Sprintf("%x", h.Sum(nil)) != sum {
			return "", invalid
		}
		hashes[name] = sum
	}
	var tail [1]byte
	if _, e = io.ReadFull(r, tail[:]); e != io.EOF || len(hashes) != len(payloadLimits) {
		return "", invalid
	}
	if e = publish(filepath.Join(tmp, "SHA256SUMS"), manifest, 0600, uid, os.Getegid(), true); e != nil {
		return "", e
	}
	final := filepath.Join(base, string(pin))
	if _, e = os.Lstat(final); os.IsNotExist(e) {
		if e = os.Rename(tmp, final); e != nil {
			return "", e
		}
	} else {
		if !privateDir(final, uid) {
			return "", invalid
		}
		hashes["SHA256SUMS"] = string(pin)
		for name, sum := range hashes {
			limit := payloadLimits[name]
			if name == "SHA256SUMS" {
				limit = 4096
			}
			data, e := regular(filepath.Join(final, name), limit, uid, 0600)
			if e != nil || hash(data) != sum {
				return "", invalid
			}
		}
	}
	d, e := os.Open(base)
	if e != nil {
		return "", e
	}
	defer d.Close()
	return string(pin), d.Sync()
}

// All privileged reads use directory descriptors and fixed filenames, not paths from the sender.
func snapshot(home, pin, dest string, uid int) error {
	if !filepath.IsAbs(home) || home == "/" || !pinRE.MatchString(pin) {
		return invalid
	}
	real, e := filepath.EvalSymlinks(home)
	if e != nil || real != home {
		return invalid
	}
	fd, e := syscall.Open(home, syscall.O_DIRECTORY|syscall.O_NOFOLLOW|syscall.O_RDONLY|syscall.O_CLOEXEC, 0)
	if e != nil {
		return e
	}
	defer func() { syscall.Close(fd) }()
	for _, part := range []string{".weyai-node-inbox", pin} {
		sub, err := syscall.Openat(fd, part, syscall.O_DIRECTORY|syscall.O_NOFOLLOW|syscall.O_RDONLY|syscall.O_CLOEXEC, 0)
		if err != nil {
			return err
		}
		syscall.Close(fd)
		fd = sub
		var st syscall.Stat_t
		if syscall.Fstat(fd, &st) != nil || int(st.Uid) != uid || st.Mode&0777 != 0700 {
			return invalid
		}
	}
	for _, name := range []string{"SHA256SUMS", "server.env", "ca.pem", unit, "de-node", "enroll.json"} {
		limit := payloadLimits[name]
		if name == "SHA256SUMS" {
			limit = 4096
		}
		b, err := regular(fmt.Sprintf("/proc/self/fd/%d/%s", fd, name), limit, uid, 0600)
		if err != nil {
			return err
		}
		if err = publish(filepath.Join(dest, name), b, 0600, os.Geteuid(), os.Getegid(), true); err != nil {
			return err
		}
	}
	return nil
}
func receive(root string, live bool, r io.Reader) error {
	pin, e := acceptDigest(r)
	if e != nil {
		return e
	}
	if live {
		if root != "" || os.Geteuid() != 0 {
			return invalid
		}
		root = "/"
	} else if root == "/" || !privateDir(root, os.Geteuid()) {
		return invalid
	}
	etc := filepath.Join(root, "etc")
	real, e := filepath.EvalSymlinks(etc)
	if e != nil || real != etc {
		return invalid
	}
	st, e := os.Stat(etc)
	if e != nil || int(st.Sys().(*syscall.Stat_t).Uid) != os.Geteuid() || st.Mode().Perm()&0022 != 0 {
		return invalid
	}
	policy, e := regular(filepath.Join(etc, "weyai-node-install.json"), 4096, os.Geteuid(), 0600)
	if e != nil {
		return e
	}
	dec := json.NewDecoder(bytes.NewReader(policy))
	tok, e := dec.Token()
	if e != nil || tok != json.Delim('{') {
		return invalid
	}
	fields := map[string]string{}
	for dec.More() {
		k, e := dec.Token()
		name, ok := k.(string)
		var v string
		if e != nil || !ok || fields[name] != "" || dec.Decode(&v) != nil || v == "" {
			return invalid
		}
		fields[name] = v
	}
	if _, e = dec.Token(); e != nil || dec.Decode(new(any)) != io.EOF || len(fields) != 4 || fields["inboxUser"] == "" || fields["server"] == "" {
		return invalid
	}
	account, e := user.Lookup(fields["inboxUser"])
	if e != nil {
		return invalid
	}
	uid, e := strconv.Atoi(account.Uid)
	if e != nil || uid <= 0 || !live && uid != os.Geteuid() {
		return invalid
	}
	home := root
	var action func(bool) error
	if live {
		home = account.HomeDir
		action = start
	}
	dir, e := os.MkdirTemp(etc, ".verified-")
	if e != nil {
		return e
	}
	defer os.RemoveAll(dir)
	if e = snapshot(home, pin, dir, uid); e != nil {
		return e
	}
	c := options{bundle: dir, pin: pin, live: live}
	if !live {
		c.root = root
	}
	files, e := verify(c)
	if e != nil {
		return e
	}
	ca, _ := pem.Decode(files["ca.pem"])
	if ca == nil || hash(ca.Bytes) != fields["caSha256"] || hash(files["de-node"]) != fields["agentSha256"] || strings.TrimSuffix(string(files["server.env"]), "\n") != "DE_NODE_SERVER="+fields["server"] {
		return invalid
	}
	if e = install(c, action); e != nil {
		return e
	}
	return json.NewEncoder(os.Stdout).Encode(map[string]string{"stage": "installed", "manifest": pin})
}
