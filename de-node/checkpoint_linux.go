package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"syscall"
)

// The session holds an exclusive lock on this private directory. Only ciphertext
// and the acknowledged byte offset survive a retry, never the grant itself.
func (n *nodeSession) checkpoint(t task) string {
	digest := sha256.Sum256([]byte(t.ID))
	return filepath.Join(n.dir.Name(), ".transfer-"+hex.EncodeToString(digest[:]))
}
func (n *nodeSession) commitFile(path string, data []byte) error {
	f, err := os.CreateTemp(n.dir.Name(), ".copy-stage-")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	defer f.Close()
	if _, err = f.Write(data); err != nil {
		return err
	}
	if err = f.Sync(); err != nil {
		return err
	}
	if err = f.Close(); err != nil {
		return err
	}
	if err = os.Rename(f.Name(), path); err != nil {
		return err
	}
	return n.dir.Sync()
}
func privateRead(path string, limit int64) ([]byte, error) {
	f, e := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if e != nil {
		return nil, e
	}
	defer f.Close()
	st, e := f.Stat()
	if e != nil || !st.Mode().IsRegular() || st.Mode().Perm() != 0600 || st.Size() > limit {
		return nil, errTask
	}
	return io.ReadAll(io.LimitReader(f, limit+1))
}

type progress struct {
	Digest [32]byte
	Next   int
}

func (n *nodeSession) resumeUpload(t task) ([]byte, int, error) {
	path := n.checkpoint(t)
	b, e := privateRead(path, 3100*chunkSize)
	if os.IsNotExist(e) {
		return nil, 0, nil
	}
	if e != nil || len(b) == 0 {
		return nil, 0, errTask
	}
	raw, e := privateRead(path+".pos", 512)
	if os.IsNotExist(e) {
		return b, 0, nil
	}
	var p progress
	if e != nil || json.Unmarshal(raw, &p) != nil || p.Next < 0 || p.Next >= 3100 || p.Next*chunkSize >= len(b) || p.Digest != sha256.Sum256(b) {
		return nil, 0, errTask
	}
	return b, p.Next, nil
}
func (n *nodeSession) cleanupCopy(t task) {
	path := n.checkpoint(t)
	os.Remove(path + ".pos")
	os.Remove(path)
	n.dir.Sync()
}
func (n *nodeSession) partialDownload(t task) (*os.File, []byte, error) {
	path := n.checkpoint(t)
	f, e := os.OpenFile(path, os.O_CREATE|os.O_RDWR|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0600)
	if e != nil {
		return nil, nil, e
	}
	st, e := f.Stat()
	if e != nil || !st.Mode().IsRegular() || st.Mode().Perm() != 0600 || st.Size() >= 3100*chunkSize {
		f.Close()
		return nil, nil, errTask
	}
	// A torn write cannot advance the durable cursor past a full chunk.
	size := st.Size() / chunkSize * chunkSize
	if e = f.Truncate(size); e != nil {
		f.Close()
		return nil, nil, e
	}
	b, e := io.ReadAll(io.LimitReader(f, size))
	if e != nil || int64(len(b)) != size {
		f.Close()
		return nil, nil, errTask
	}
	return f, b, nil
}
