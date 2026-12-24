package main

import (
	"context"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"os"
	"runtime"
	"strconv"
	"strings"
	"syscall"
	"time"
)

type report struct {
	HostName        string       `json:"hostName,omitempty"`
	HostOS          string       `json:"hostOS,omitempty"`
	HostIP          string       `json:"hostIP,omitempty"`
	Instances       []instance44 `json:"instances,omitempty"`
	ImageMissing    bool         `json:"imageMissing,omitempty"`
	GrantProbe      bool         `json:"grantProbe,omitempty"`
	MigrationImage  bool         `json:"migrationImage,omitempty"`
	RestoreInspect  bool         `json:"restoreInspect,omitempty"`
	RestoreSwitch   bool         `json:"restoreSwitch,omitempty"`
	RestoreMerge    bool         `json:"restoreMerge,omitempty"`
	RestoreAudit    bool         `json:"restoreAudit,omitempty"`
	RestoreStage    bool         `json:"restoreStage,omitempty"`
	RepoProbe       bool         `json:"repoProbe,omitempty"`
	ManualBackup    bool         `json:"manualBackup,omitempty"`
	SnapshotVerify  bool         `json:"snapshotVerify,omitempty"`
	Ready           bool         `json:"ready,omitempty"`
	Preparation     *poolResult  `json:"preparation,omitempty"`
	Prepared        []string     `json:"preparedTenants,omitempty"`
	Hostname        string       `json:"hostname"`
	OS              string       `json:"os"`
	Kernel          string       `json:"kernel"`
	Arch            string       `json:"arch"`
	IP              string       `json:"ip"`
	DockerVersion   string       `json:"dockerVersion"`
	DockerStatus    string       `json:"dockerStatus"`
	Version         string       `json:"version"`
	CPUCount        int          `json:"cpuCount"`
	MemoryTotal     uint64       `json:"memoryTotal"`
	MemoryAvailable uint64       `json:"memoryAvailable"`
	DiskTotal       uint64       `json:"diskTotal"`
	DiskAvailable   uint64       `json:"diskAvailable"`
	Uptime          uint64       `json:"uptime"`
	CPUPercent      float64      `json:"cpuPercent"`
}

func localIP(s string) bool {
	ip := net.ParseIP(s)
	if ip == nil {
		return false
	}
	addrs, e := net.InterfaceAddrs()
	if e != nil {
		return false
	}
	for _, a := range addrs {
		if n, ok := a.(*net.IPNet); ok && ip.Equal(n.IP) {
			return true
		}
	}
	return false
}
func docker(socket string) (string, string) {
	h := http.Client{CheckRedirect: noRedirect, Timeout: 2 * time.Second, Transport: &http.Transport{DisableKeepAlives: true, DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", socket)
	}}}
	r, e := h.Get("http://localhost/version")
	if e != nil {
		return "", "unavailable"
	}
	defer r.Body.Close()
	var d struct{ Version string }
	if r.StatusCode != 200 || json.NewDecoder(io.LimitReader(r.Body, 65536)).Decode(&d) != nil || d.Version == "" || len(d.Version) > 128 {
		return "", "unavailable"
	}
	return d.Version, "running"
}
func proc(name string) string {
	b, _ := os.ReadFile("/proc/" + name)
	return strings.TrimSpace(string(b))
}
func ticks() (total, idle uint64) {
	line, _, _ := strings.Cut(proc("stat"), "\n")
	f := strings.Fields(line)
	if len(f) < 9 || f[0] != "cpu" {
		return 0, 0
	}
	// guest and guest_nice are already included in user and nice.
	for i, v := range f[1:9] {
		n, e := strconv.ParseUint(v, 10, 64)
		if e != nil {
			return 0, 0
		}
		total += n
		if i == 3 || i == 4 {
			idle += n
		}
	}
	return
}
func collect(ip string) report {
	r := report{GrantProbe: true, MigrationImage: true, RestoreInspect: true, RestoreSwitch: true, RestoreMerge: true, RestoreAudit: true, RestoreStage: true, RepoProbe: true, ManualBackup: true, SnapshotVerify: true, OS: runtime.GOOS, Arch: runtime.GOARCH, Version: "2.1.0-rc.1", CPUCount: runtime.NumCPU(), Kernel: proc("sys/kernel/osrelease")}
	r.Hostname, _ = os.Hostname()
	if ip != "" && localIP(ip) {
		r.IP = ip
	}
	for _, line := range strings.Split(proc("meminfo"), "\n") {
		f := strings.Fields(line)
		if len(f) != 3 || f[2] != "kB" {
			continue
		}
		v, _ := strconv.ParseUint(f[1], 10, 64)
		switch f[0] {
		case "MemTotal:":
			r.MemoryTotal = v * 1024
		case "MemAvailable:":
			r.MemoryAvailable = v * 1024
		}
	}
	var disk syscall.Statfs_t
	if syscall.Statfs("/", &disk) == nil {
		r.DiskTotal = disk.Blocks * uint64(disk.Bsize)
		r.DiskAvailable = disk.Bavail * uint64(disk.Bsize)
	}
	sec, _, _ := strings.Cut(proc("uptime"), ".")
	r.Uptime, _ = strconv.ParseUint(sec, 10, 64)
	t, i := ticks()
	time.Sleep(200 * time.Millisecond)
	t2, i2 := ticks()
	if t2 > t && i2 >= i && i2-i <= t2-t {
		r.CPUPercent = 100 * (1 - float64(i2-i)/float64(t2-t))
	}
	r.DockerVersion, r.DockerStatus = docker("/var/run/docker.sock")
	return r
}
