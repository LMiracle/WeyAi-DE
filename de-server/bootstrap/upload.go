package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"errors"
	"fmt"
	"golang.org/x/crypto/ssh"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
	"time"
)

// No path, executable, argument or shell text is provided by the caller.
// Only stage the package. Installation requires an independent approval.
const receiveCommand = `exec /usr/bin/python3 -IB -c '
import os,sys,hashlib,struct,stat,shutil,tempfile,re
from pathlib import Path
os.umask(0o077)
def need(ok):
 if not ok:raise ValueError("invalid payload")
def read(n):
 b=sys.stdin.buffer.read(n);need(len(b)==n);return b
def digest(data):return hashlib.sha256(data).hexdigest()
base=Path.home()/".weyai-node-inbox"
need(base.is_absolute() and base.parent.resolve()==base.parent)
base.mkdir(mode=0o700,exist_ok=True)
s=base.lstat();need(stat.S_ISDIR(s.st_mode) and s.st_uid==os.geteuid() and stat.S_IMODE(s.st_mode)==0o700)
expected=read(64).decode("ascii");need(re.fullmatch("[a-f0-9]{64}",expected))
size=struct.unpack(">I",read(4))[0];need(0<size<=4096)
manifest=read(size);need(digest(manifest)==expected)
files={}
for row in manifest.decode("ascii").splitlines():
 h,sep,name=row.partition("  ");need(sep and name not in files and re.fullmatch("[a-f0-9]{64}",h));files[name]=h
need(set(files)=={"de-node","de-node.service","ca.pem","server.env","enroll.json"})
work=Path(tempfile.mkdtemp(dir=base,prefix=".incoming-"));final=base/expected
try:
 for name,h in files.items():
  n=struct.unpack(">I",read(4))[0];need(0<n<=(134217728 if name=="de-node" else 65536));hasher=hashlib.sha256()
  with (work/name).open("xb") as f:
   while n:
    b=read(min(n,65536));f.write(b);hasher.update(b);n-=len(b)
   f.flush();os.fsync(f.fileno())
  need(hasher.hexdigest()==h)
 need(not sys.stdin.buffer.read(1))
 with (work/"SHA256SUMS").open("xb") as f:f.write(manifest);f.flush();os.fsync(f.fileno())
 if final.exists() or final.is_symlink():
  s=final.lstat();need(stat.S_ISDIR(s.st_mode) and s.st_uid==os.geteuid() and stat.S_IMODE(s.st_mode)==0o700)
  need(set(os.listdir(final))==set(os.listdir(work)))
  for item in work.iterdir():
   old=final/item.name;s=old.lstat();need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_uid==os.geteuid() and stat.S_IMODE(s.st_mode)==0o600 and s.st_size==item.stat().st_size)
   need(digest(old.read_bytes())==digest(item.read_bytes()))
 else:work.rename(final)
 fd=os.open(base,os.O_RDONLY|os.O_DIRECTORY);os.fsync(fd);os.close(fd)
 print(expected)
finally:
 if work.exists():shutil.rmtree(work)
'`

var errUpload = errors.New("SSH_UPLOAD_UNCONFIRMED")

func contents(dir, name string, max int64) ([]byte, error) {
	f, err := os.OpenFile(filepath.Join(dir, name), os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, errPolicy
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil || !st.Mode().IsRegular() || st.Size() < 1 || st.Size() > max || st.Mode().Perm() != 0600 {
		return nil, errPolicy
	}
	meta, ok := st.Sys().(*syscall.Stat_t)
	if !ok || int(meta.Uid) != os.Geteuid() || meta.Nlink != 1 {
		return nil, errPolicy
	}
	data, err := io.ReadAll(io.LimitReader(f, max+1))
	if err != nil || int64(len(data)) != st.Size() {
		return nil, errPolicy
	}
	return data, nil
}
func frame(dir, digest string) ([]byte, error) {
	info, e := os.Lstat(dir)
	if e != nil || !info.IsDir() || info.Mode().Perm() != 0700 || !filepath.IsAbs(dir) {
		return nil, errPolicy
	}
	manifest, e := contents(dir, "SHA256SUMS", 4096)
	if e != nil || fmt.Sprintf("%x", sha256.Sum256(manifest)) != digest {
		return nil, errPolicy
	}
	names := map[string]int64{"de-node": 128 << 20, "de-node.service": 65536, "ca.pem": 65536, "server.env": 65536, "enroll.json": 65536}
	var out bytes.Buffer
	out.WriteString(digest)
	put := func(data []byte) { binary.Write(&out, binary.BigEndian, uint32(len(data))); out.Write(data) }
	put(manifest)
	for _, line := range strings.Split(strings.TrimSuffix(string(manifest), "\n"), "\n") {
		h, name, ok := strings.Cut(line, "  ")
		if !ok || names[name] == 0 {
			return nil, errPolicy
		}
		b, e := contents(dir, name, names[name])
		if e != nil || fmt.Sprintf("%x", sha256.Sum256(b)) != h {
			return nil, errPolicy
		}
		delete(names, name)
		put(b)
		clear(b)
	}
	if len(names) != 0 {
		return nil, errPolicy
	}
	return out.Bytes(), nil
}

const nativeStage = "/usr/local/libexec/weyai-node-stage"

func upload(t Target, key ssh.Signer, dir, digest string) (string, error) {
	return sendBundle(t, key, dir, digest, false)
}
func sendBundle(t Target, key ssh.Signer, dir, digest string, native bool) (string, error) {
	if !regexp.MustCompile(`^[a-f0-9]{64}$`).MatchString(digest) {
		return "", errPolicy
	}
	data, e := frame(dir, digest)
	if e != nil {
		return "", e
	}
	defer clear(data)
	client, e := connect(t, key, 120*time.Second)
	if e != nil {
		return "", e
	}
	defer client.Close()
	r, e := preflight(client)
	if e != nil {
		return "", e
	}
	if r.OS != "Linux" || r.Arch != "x86_64" || (!native && !r.Python) || r.FreeKiB < uint64(len(data)/1024+65536) {
		return "", errPolicy
	}
	s, e := client.NewSession()
	if e != nil {
		return "", errUpload
	}
	defer s.Close()
	var ack bounded
	s.Stdin = bytes.NewReader(data)
	s.Stdout = &ack
	s.Stderr = io.Discard
	command := receiveCommand
	if native {
		command = nativeStage
	}
	if s.Run(command) != nil || ack.String() != digest+"\n" {
		return "", errUpload
	}
	return digest, nil
}
