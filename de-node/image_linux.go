package main

import (
	"archive/tar"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"time"
	"weyai/de-node/internal/engine"
)

const imageBlock = 4 << 20

type imagePart struct {
	TaskID, Target, SHA256 string
	Index                  int
	Size                   int64
	Data                   []byte
}

// Only digest-addressed, single-image exports produced by the release packer.
// Loading a tagged archive could replace an unrelated operator tag.
func checkArchive(f *os.File, target string) error {
	if _, e := f.Seek(0, 0); e != nil {
		return e
	}
	z, e := gzip.NewReader(f)
	if e != nil {
		return e
	}
	defer z.Close()
	tr := tar.NewReader(io.LimitReader(z, 12<<30))
	seen := map[string]bool{}
	var config, manifest, index string
	for {
		header, e := tr.Next()
		if e == io.EOF {
			break
		}
		if e != nil {
			return e
		}
		name := strings.TrimPrefix(header.Name, "./")
		if header.Typeflag == tar.TypeDir {
			if name != "blobs/" && name != "blobs/sha256/" {
				return errTask
			}
			continue
		}
		if header.Typeflag != tar.TypeReg || seen[name] || len(seen) > 4096 {
			return errTask
		}
		seen[name] = true
		switch name {
		case "manifest.json":
			var rows []struct {
				Config   string
				RepoTags []string
			}
			if header.Size > 1<<20 || json.NewDecoder(tr).Decode(&rows) != nil || len(rows) != 1 || len(rows[0].RepoTags) > 0 {
				return errTask
			}
			config = rows[0].Config
		case "index.json":
			var idx struct {
				Manifests []struct {
					Digest      string
					Annotations map[string]string
				}
			}
			if header.Size > 1<<20 || json.NewDecoder(tr).Decode(&idx) != nil || len(idx.Manifests) != 1 || len(idx.Manifests[0].Annotations) > 0 {
				return errTask
			}
			index = idx.Manifests[0].Digest
		case "oci-layout":
		default:
			suffix := strings.TrimPrefix(name, "blobs/sha256/")
			if suffix == name || !imageID.MatchString("sha256:"+suffix) {
				return errTask
			}
			h := sha256.New()
			if _, e = io.Copy(h, tr); e != nil || hex.EncodeToString(h.Sum(nil)) != suffix {
				return errTask
			}
		}
	}
	if index != "" {
		manifest = "blobs/sha256/" + strings.TrimPrefix(index, "sha256:")
	}
	if !seen[config] || !seen[manifest] || !imageID.MatchString(index) || !imageID.MatchString(target) || ("sha256:"+strings.TrimPrefix(config, "blobs/sha256/") != target && index != target) {
		return errTask
	}
	_, e = f.Seek(0, 0)
	return e
}

func (n *nodeSession) part(t task, target string, index int) (imagePart, error) {
	var p imagePart
	if n.id.Seq == ^uint64(0) {
		return p, errSequence
	}
	n.id.Seq++
	if save(n.dir, *n.id) != nil {
		return p, errSequence
	}
	request := struct {
		envelopeFields
		Task  string `json:"taskId"`
		Index int    `json:"index"`
	}{envelopeFields{n.id.Tenant, n.id.Node, n.id.Seq}, t.ID, index}
	var raw []byte
	if e := exchange(n.http, n.c.server+"/node/image", request, n.key, n.id.Node, &raw); e != nil {
		return p, e
	}
	if !exactObject(raw, "taskId", "index", "target", "size", "sha256", "data") || json.Unmarshal(raw, &p) != nil || p.TaskID != t.ID || p.Target != target || p.Index != index || !imageID.MatchString("sha256:"+p.SHA256) || p.Size <= 0 || p.Size > 4<<30 {
		return p, errTask
	}
	left := p.Size - int64(index)*imageBlock
	if left <= 0 || int64(len(p.Data)) != min(left, int64(imageBlock)) {
		return p, errTask
	}
	return p, nil
}

func (n *nodeSession) fetchImage(t task, target string, client *engine.Client, ticks <-chan time.Time) string {
	path := filepath.Join(n.dir.Name(), fmt.Sprintf(".image-%x.part", sha256.Sum256([]byte(t.ID))))
	f, e := os.OpenFile(path, os.O_RDWR|os.O_CREATE|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0600)
	if e != nil {
		return "IMAGE_STORAGE"
	}
	defer f.Close()
	st, e := f.Stat()
	if e != nil || !st.Mode().IsRegular() || st.Mode().Perm() != 0600 || st.Sys().(*syscall.Stat_t).Nlink != 1 {
		return "IMAGE_STORAGE"
	}
	// A crashed process can resume the same signed task. Terminal errors clean the scratch file.
	defer os.Remove(path)
	first, e := n.part(t, target, 0)
	if e != nil {
		return "IMAGE_UNAVAILABLE"
	}
	var disk syscall.Statfs_t
	if syscall.Statfs(n.dir.Name(), &disk) != nil || disk.Bavail*uint64(disk.Bsize) < uint64(first.Size)*4+(1<<30) {
		return "IMAGE_SPACE"
	}
	offset := st.Size() / imageBlock * imageBlock
	if offset > first.Size {
		offset = 0
	}
	if f.Truncate(offset) != nil {
		return "IMAGE_STORAGE"
	}
	if _, e = f.Seek(offset, 0); e != nil {
		return "IMAGE_STORAGE"
	}
	deadline := time.Now().Add(20 * time.Minute)
	for idx := int(offset / imageBlock); int64(idx)*imageBlock < first.Size; idx++ {
		if time.Now().After(deadline) {
			return "IMAGE_TIMEOUT"
		}
		select {
		case <-ticks:
			if n.heartbeat() != nil {
				return "IMAGE_TRANSPORT"
			}
		default:
		}
		p := first
		if idx > 0 {
			for attempt := 0; attempt < 3; attempt++ {
				p, e = n.part(t, target, idx)
				if e == nil || errors.Is(e, errForbidden) || errors.Is(e, errSequence) || errors.Is(e, errTask) {
					break
				}
			}
			if e != nil {
				return "IMAGE_TRANSPORT"
			}
		}
		if p.SHA256 != first.SHA256 || p.Size != first.Size {
			return "IMAGE_CHANGED"
		}
		if _, e = f.Write(p.Data); e != nil {
			return "IMAGE_STORAGE"
		}
	}
	if f.Sync() != nil {
		return "IMAGE_STORAGE"
	}
	if _, e = f.Seek(0, 0); e != nil {
		return "IMAGE_STORAGE"
	}
	h := sha256.New()
	size, e := io.Copy(h, f)
	if e != nil || size != first.Size || hex.EncodeToString(h.Sum(nil)) != first.SHA256 {
		return "IMAGE_DIGEST"
	}
	if checkArchive(f, target) != nil {
		return "IMAGE_FORMAT"
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Minute)
	defer cancel()
	done := make(chan error, 1)
	go func() { done <- client.LoadVerified(ctx, target, f) }()
	for {
		select {
		case e := <-done:
			if e != nil {
				return "IMAGE_IMPORT"
			}
			return ""
		case <-ticks:
			_ = n.heartbeat()
		}
	}
}
