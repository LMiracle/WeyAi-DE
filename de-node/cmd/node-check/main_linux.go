// Linux-only, read-only candidate admission. Not a remote attestation service.
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/user"
	"regexp"
	"runtime"
	"strings"
	"syscall"
	"time"
)

const worker = "sha256:1c2eb5d3bc682becc828c28b4a85fffd861af61a437c4a4df9a145dfcbf06801"

type report struct {
	Schema                                                   int
	Engine, Host, Origin, CA, Image                          string
	Native, System, Account, Capacity, Runtime, Network, TLS bool
}

var digest = regexp.MustCompile(`^[a-f0-9]{64}$`)

func hash(s string) string {
	if s == "" {
		return ""
	}
	return fmt.Sprintf("%x", sha256.Sum256([]byte(s)))
}
func (r report) ready() bool {
	return r.Schema == 1 && digest.MatchString(r.Engine) && digest.MatchString(r.Host) && digest.MatchString(r.Origin) && digest.MatchString(r.CA) && r.Image == worker && r.Native && r.System && r.Account && r.Capacity && r.Runtime && r.Network && r.TLS
}
func pair(a, b report) bool {
	return a.ready() && b.ready() && a.Engine != b.Engine && a.Host != b.Host && a.Origin == b.Origin && a.CA == b.CA
}
func validOrigin(s string) bool {
	u, e := url.Parse(s)
	return e == nil && u.Scheme == "https" && u.Hostname() != "" && u.User == nil && s == "https://"+u.Host
}
func get(t *http.Transport, path string, v any) bool {
	c := http.Client{Transport: t, Timeout: 6 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	defer t.CloseIdleConnections()
	r, e := c.Get(path)
	if e != nil {
		return false
	}
	defer r.Body.Close()
	b, e := io.ReadAll(io.LimitReader(r.Body, 1048577))
	return e == nil && len(b) <= 1048576 && r.StatusCode == 200 && json.Unmarshal(b, v) == nil
}
func health(origin string, roots *x509.CertPool) bool {
	var v struct{ Service, Version string }
	return validOrigin(origin) && roots != nil && get(&http.Transport{TLSClientConfig: &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: roots}}, origin+"/health", &v) && v.Service == "DE-Server" && (v.Version == "2.0.0" || v.Version == "2.0.0-beta.3")
}
func local(path string) string { v, _ := os.ReadFile(path); return strings.TrimSpace(string(v)) }
func inspect(origin, ca, network string) report {
	r := report{Schema: 1, Origin: hash(origin)}
	id := local("/etc/machine-id")
	if regexp.MustCompile(`^[0-9a-f]{32}$`).MatchString(id) && id != strings.Repeat("0", 32) {
		r.Host = hash(id)
	}
	r.Native = runtime.GOARCH == "amd64" && !strings.Contains(strings.ToLower(local("/proc/sys/kernel/osrelease")), "microsoft")
	r.System = local("/proc/1/comm") == "systemd"
	u, e := user.Lookup("de-node")
	if e == nil && u.Uid != "0" && u.Gid != "0" {
		g, err := u.GroupIds()
		r.Account = err == nil && len(g) == 1 && g[0] == u.Gid
	}
	var st syscall.Statfs_t
	var mem syscall.Sysinfo_t
	r.Capacity = syscall.Statfs("/var/lib", &st) == nil && st.Bavail*uint64(st.Bsize) >= 1<<30 && syscall.Sysinfo(&mem) == nil && (mem.Freeram+mem.Bufferram)*uint64(mem.Unit) >= 512<<20
	roots := x509.NewCertPool()
	pem := local(ca)
	if roots.AppendCertsFromPEM([]byte(pem)) {
		r.CA = hash(pem)
		r.TLS = health(origin, roots)
	}
	tr := &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", "/var/run/docker.sock")
	}}
	const base = "http://docker/v1.44/"
	var info struct{ ID, OSType, Architecture, OperatingSystem string }
	if get(tr, base+"info", &info) {
		r.Engine = hash(info.ID)
		r.Runtime = info.OSType == "linux" && (info.Architecture == "x86_64" || info.Architecture == "amd64")
		if strings.Contains(info.OperatingSystem, "Docker Desktop") {
			r.Native = false
		}
	}
	var img struct{ ID, Os, Architecture string }
	if get(tr, base+"images/"+worker+"/json", &img) && img.ID == worker && img.Os == "linux" && img.Architecture == "amd64" {
		r.Image = img.ID
	}
	var n struct {
		Name, Scope, Driver string
		Internal            bool
	}
	r.Network = get(tr, base+"networks/"+network, &n) && n.Name == network && n.Scope == "local" && n.Driver == "bridge" && n.Internal
	return r
}
func load(path string) report {
	var r report
	b, e := os.ReadFile(path)
	if e != nil || len(b) > 8192 {
		return report{}
	}
	d := json.NewDecoder(bytes.NewReader(b))
	d.DisallowUnknownFields()
	if d.Decode(&r) != nil || d.Decode(new(any)) != io.EOF {
		return report{}
	}
	return r
}
func main() {
	origin := flag.String("server", "", "DE-Server HTTPS origin")
	ca := flag.String("ca", "", "trusted CA PEM")
	network := flag.String("network", "", "local internal bridge name")
	compare := flag.Bool("pair", false, "check two local JSON reports")
	flag.Parse()
	if *compare && flag.NArg() == 2 {
		a, b := load(flag.Arg(0)), load(flag.Arg(1))
		ok := pair(a, b)
		json.NewEncoder(os.Stdout).Encode(map[string]bool{"pass": ok, "firstReady": a.ready(), "secondReady": b.ready(), "sameEngine": a.Engine != "" && a.Engine == b.Engine, "sameHost": a.Host != "" && a.Host == b.Host, "sameControl": a.Origin == b.Origin && a.CA == b.CA})
		if !ok {
			os.Exit(1)
		}
		return
	}
	if *compare || flag.NArg() != 0 || !validOrigin(*origin) || *ca == "" || !regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$`).MatchString(*network) || *network == "bridge" {
		flag.Usage()
		os.Exit(2)
	}
	r := inspect(*origin, *ca, *network)
	json.NewEncoder(os.Stdout).Encode(r)
	if !r.ready() {
		os.Exit(1)
	}
}
