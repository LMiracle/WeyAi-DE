package main

import (
	"bytes"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"syscall"
	"time"
)

type config struct {
	server, state, enroll, ca, ip, policy string
	once                                  bool
}

func main() {
	var c config
	flag.StringVar(&c.server, "server", "", "HTTPS server origin")
	flag.StringVar(&c.state, "state", "", "private state directory")
	flag.StringVar(&c.ca, "ca", "", "trusted CA PEM file")
	flag.StringVar(&c.enroll, "enroll", "", "dedicated enrollment JSON (deleted after registration)")
	flag.StringVar(&c.ip, "ip", "", "local interface address to disclose (default none)")
	flag.StringVar(&c.policy, "policy", "", "enable task polling with a private local worker policy (0600)")
	flag.BoolVar(&c.once, "once", false, "send one report and optionally poll one task, then exit")
	flag.Parse()
	if err := run(c); err != nil {
		log.Fatal(err)
	}
}

type enrollment struct {
	Tenant string `json:"tenantId"`
	Node   string `json:"nodeId"`
	Token  string `json:"token"`
}
type identity struct {
	Tenant, Node, RequestID string
	Seed                    []byte
	Registered              bool
	Seq                     uint64
	PendingCleanup          string   `json:",omitempty"`
	Last                    *receipt `json:",omitempty"`
}

func save(dir *os.File, id identity) error {
	f, e := os.CreateTemp(dir.Name(), ".node-*")
	if e != nil {
		return e
	}
	defer os.Remove(f.Name())
	e = json.NewEncoder(f).Encode(id)
	if e == nil {
		e = f.Sync()
	}
	closeErr := f.Close()
	if e != nil {
		return e
	}
	if closeErr != nil {
		return closeErr
	}
	if e = os.Rename(f.Name(), filepath.Join(dir.Name(), "identity.json")); e != nil {
		return e
	}
	return dir.Sync()
}
func load(dir *os.File) (identity, error) {
	var id identity
	path := filepath.Join(dir.Name(), "identity.json")
	fi, e := os.Lstat(path)
	if os.IsNotExist(e) {
		return id, nil
	}
	if e != nil {
		return id, e
	}
	if !fi.Mode().IsRegular() || fi.Mode().Perm() != 0600 {
		return id, errors.New("expected private regular identity file")
	}
	b, e := os.ReadFile(path)
	if e != nil {
		return id, e
	}
	var fields map[string]json.RawMessage
	if json.Unmarshal(b, &id) != nil || json.Unmarshal(b, &fields) != nil || len(fields["Seq"]) == 0 || string(fields["Seq"]) == "null" || id.Node == "" || id.Tenant == "" || len(id.Seed) != 32 || !regexp.MustCompile(`^[0-9a-f]{32}$`).MatchString(id.RequestID) {
		return id, errors.New("invalid identity; refusing reset")
	}
	return id, nil
}
func noRedirect(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
func client(c config) (*http.Client, error) {
	u, e := url.Parse(c.server)
	if e != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || c.server != "https://"+u.Host {
		return nil, errors.New("expected HTTPS origin without path, credentials or query")
	}
	ca, e := os.ReadFile(c.ca)
	if e != nil {
		return nil, e
	}
	pool := x509.NewCertPool()
	if !pool.AppendCertsFromPEM(ca) {
		return nil, errors.New("invalid CA")
	}
	return &http.Client{Timeout: 10 * time.Second, CheckRedirect: noRedirect, Transport: &http.Transport{TLSClientConfig: &tls.Config{RootCAs: pool, MinVersion: tls.VersionTLS12}}}, nil
}

var errForbidden = errors.New("node endpoint returned HTTP 403")

func post(h *http.Client, endpoint string, payload any, key ed25519.PrivateKey, node string) error {
	return exchange(h, endpoint, payload, key, node, nil)
}
func exchange(h *http.Client, endpoint string, payload any, key ed25519.PrivateKey, node string, reply *[]byte) error {
	b, e := json.Marshal(payload)
	if e != nil {
		return e
	}
	r, e := http.NewRequest("POST", endpoint, bytes.NewReader(b))
	if e != nil {
		return e
	}
	r.Header.Set("Content-Type", "application/json")
	if key != nil {
		r.Header.Set("X-Node-Signature", base64.StdEncoding.EncodeToString(ed25519.Sign(key, b)))
	}
	resp, e := h.Do(r)
	if e != nil {
		return e
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusForbidden {
		return errForbidden
	}
	if resp.StatusCode/100 != 2 {
		return fmt.Errorf("node endpoint returned HTTP %d", resp.StatusCode)
	}
	limit := 65536
	if reply != nil && r.URL.Path != "/node/report" {
		limit = 256 << 10
	}
	if r.URL.Path == "/node/image" {
		limit = 6 << 20
	}
	data, e := io.ReadAll(io.LimitReader(resp.Body, int64(limit+1)))
	if e != nil || len(data) > limit {
		return errors.New("invalid response")
	}
	if reply != nil {
		*reply = data
	}
	if reply == nil {
		var ack struct {
			OK   bool   `json:"ok"`
			Node string `json:"nodeId"`
		}
		if !exactObject(data, "ok", "nodeId") || json.Unmarshal(data, &ack) != nil || !ack.OK || ack.Node != node {
			return errors.New("registration not acknowledged")
		}
	}
	return nil
}

// Bind cleanup to the original file as well as its bytes across restarts.
func inviteStamp(fi os.FileInfo, b []byte) string {
	st := fi.Sys().(*syscall.Stat_t)
	return fmt.Sprintf("%d:%d:%d:%d:%x", st.Dev, st.Ino, st.Ctim.Sec, st.Ctim.Nsec, sha256.Sum256(b))
}

func openInvite(path string) (*os.File, os.FileInfo, []byte, error) {
	f, e := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if e != nil {
		return nil, nil, nil, e
	}
	fi, e := f.Stat()
	if e != nil || !fi.Mode().IsRegular() || fi.Mode().Perm() != 0600 || fi.Sys().(*syscall.Stat_t).Nlink != 1 || fi.Sys().(*syscall.Stat_t).Uid != uint32(os.Geteuid()) {
		f.Close()
		return nil, nil, nil, errors.New("expected private 0600 enrollment file")
	}
	b, ok := bounded(f, 65536)
	if !ok {
		f.Close()
		return nil, nil, nil, errors.New("invalid enrollment file")
	}
	return f, fi, b, nil
}

func removeInvite(path string, fi os.FileInfo, b []byte) error {
	// Move into a private directory before unlinking so a concurrent replacement
	// at the public path cannot be deleted between verification and unlink.
	dir, e := os.MkdirTemp(filepath.Dir(path), ".enroll-*")
	if e != nil {
		return e
	}
	defer os.Remove(dir)
	held := filepath.Join(dir, "invite")
	current, e := os.Lstat(path)
	if e != nil || !os.SameFile(fi, current) || inviteStamp(current, b) != inviteStamp(fi, b) {
		return errors.New("enrollment changed; refusing deletion")
	}
	if e = os.Rename(path, held); e != nil {
		return e
	}
	f, info, latest, e := openInvite(held)
	if f != nil {
		defer f.Close()
	}
	if e == nil && os.SameFile(fi, info) && bytes.Equal(latest, b) {
		return os.Remove(held)
	}
	// Restore without overwriting another newly supplied credential.
	if os.Link(held, path) == nil {
		if os.Remove(held) == nil {
			return errors.New("enrollment changed; refusing deletion")
		}
	}
	return fmt.Errorf("enrollment changed; retained at %s", held)
}

func register(c config, h *http.Client, dir *os.File, id *identity) error {
	if id.Registered && c.enroll == "" && id.PendingCleanup == "" {
		return nil
	}
	_, e := os.Lstat(c.enroll)
	if id.Registered && os.IsNotExist(e) && c.enroll != "" {
		if id.PendingCleanup == "" {
			return nil
		}
		id.PendingCleanup = ""
		return save(dir, *id)
	}
	if e != nil {
		return errors.New("dedicated enrollment file required")
	}
	if id.Registered && id.PendingCleanup == "" {
		return errors.New("already registered; refusing new enrollment")
	}
	f, fi, b, e := openInvite(c.enroll)
	if e != nil {
		return e
	}
	defer f.Close()
	digest := inviteStamp(fi, b)
	if id.PendingCleanup != "" && digest != id.PendingCleanup {
		return errors.New("enrollment changed; refusing deletion")
	}
	if !id.Registered {
		var in enrollment
		dec := json.NewDecoder(bytes.NewReader(b))
		dec.DisallowUnknownFields()
		if !exactObject(b, "tenantId", "nodeId", "token") || dec.Decode(&in) != nil || dec.Decode(new(any)) != io.EOF || in.Tenant == "" || in.Node == "" || in.Token == "" {
			return errors.New("invalid enrollment")
		}
		retry := id.Seed != nil
		if !retry {
			var entropy [48]byte
			if _, e = rand.Read(entropy[:]); e != nil {
				return e
			}
			*id = identity{Tenant: in.Tenant, Node: in.Node, RequestID: hex.EncodeToString(entropy[:16]), Seed: entropy[16:], PendingCleanup: digest}
			if e = save(dir, *id); e != nil {
				return e
			}
		}
		if id.Tenant != in.Tenant || id.Node != in.Node {
			return errors.New("enrollment identity mismatch")
		}
		key := ed25519.NewKeyFromSeed(id.Seed)
		pub := key.Public().(ed25519.PublicKey)
		req := struct {
			enrollment
			Request string `json:"requestId"`
			Public  []byte `json:"publicKey"`
		}{in, id.RequestID, pub}
		e = post(h, c.server+"/node/register", req, nil, id.Node)
		if retry && errors.Is(e, errForbidden) {
			proof := struct {
				Tenant  string `json:"tenantId"`
				Node    string `json:"nodeId"`
				Request string `json:"requestId"`
			}{id.Tenant, id.Node, id.RequestID}
			e = post(h, c.server+"/node/recover", proof, key, id.Node)
		}
		if e != nil {
			return e
		}
		id.Registered = true
		id.PendingCleanup = digest
		if e = save(dir, *id); e != nil {
			return e
		}
	}
	if e = removeInvite(c.enroll, fi, b); e != nil {
		return e
	}
	id.PendingCleanup = ""
	return save(dir, *id)
}
func run(c config) error {
	h, e := client(c)
	if e != nil {
		return e
	}
	defer h.CloseIdleConnections()
	if c.ip != "" && !localIP(c.ip) {
		return errors.New("not a local IP")
	}
	if e = os.MkdirAll(c.state, 0700); e != nil {
		return e
	}
	info, e := os.Lstat(c.state)
	if e != nil || !info.IsDir() || info.Mode().Perm()&0022 != 0 {
		return errors.New("unsafe state directory")
	}
	dir, e := os.Open(c.state)
	if e != nil {
		return e
	}
	defer dir.Close()
	if e = syscall.Flock(int(dir.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); e != nil {
		return e
	}
	id, e := load(dir)
	if e != nil {
		return e
	}
	var policy localPolicy
	if c.policy != "" {
		if policy, e = readPolicy(c.policy); e != nil {
			return e
		}
	}
	if e = register(c, h, dir, &id); e != nil {
		return e
	}
	n := nodeSession{c, h, dir, &id, ed25519.NewKeyFromSeed(id.Seed)}
	var worker *executor
	if c.policy != "" {
		if worker, e = policy.bind(id); e != nil {
			return e
		}
	}
	timer := time.NewTicker(15 * time.Second)
	defer timer.Stop()
	for {
		e = n.heartbeat()
		if e == nil && worker != nil {
			e = n.poll(worker, timer.C)
		}
		if errors.Is(e, errSequence) {
			return e
		}
		if c.once {
			return e
		}
		if e != nil {
			if worker == nil {
				log.Printf("report failed: %v", e)
			} else {
				log.Print("node cycle failed")
			}
		}
		<-timer.C
	}
}
