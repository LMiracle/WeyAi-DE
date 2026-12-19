package engine

import (
	"archive/tar"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"reflect"
	"testing"
)

type migrationFixture struct {
	*fixture
	fault string
	data  []byte
}

func migrationFake(t *testing.T) *migrationFixture {
	t.Helper()
	f := &migrationFixture{fixture: fake(t)}
	origin := f.client(t)
	if _, err := origin.Ensure(context.Background(), f.job); err != nil {
		t.Fatal(err)
	}
	f.container["State"].(object)["Health"] = object{"Status": "healthy"}
	f.writes = nil
	f.config.Socket = filepath.Join(filepath.Dir(f.config.Socket), "m")
	l, err := net.Listen("unix", f.config.Socket)
	if err != nil {
		t.Fatal(err)
	}
	s := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		const base = "/v1.44/containers/" + cid
		op := r.Method + " " + r.URL.Path
		if r.Method != "GET" {
			f.writes = append(f.writes, op)
		}
		switch op {
		case "POST " + base + "/update":
			var body object
			if json.NewDecoder(r.Body).Decode(&body) != nil {
				t.Error("invalid update")
				w.WriteHeader(400)
				return
			}
			name := body["RestartPolicy"].(object)["Name"]
			if len(body) != 1 || (name != "no" && name != "unless-stopped") {
				t.Error("unexpected update")
			}
			if f.fault != "ignored update" {
				f.container["HostConfig"].(object)["RestartPolicy"] = body["RestartPolicy"]
			}
			if f.fault == "replacement" {
				f.container["Id"] = nid
			}
			if f.fault == "lost update" {
				http.Error(w, "synthetic-marker", 500)
				return
			}
			io.WriteString(w, `{"Warnings":[]}`)
		case "POST " + base + "/stop":
			if r.URL.Query().Get("t") != "10" || f.container["HostConfig"].(object)["RestartPolicy"].(object)["Name"] != "no" {
				t.Error("unsafe stop")
			}
			if f.fault != "ignored stop" {
				f.container["State"] = object{"Running": false, "Status": "exited"}
			}
			if f.fault == "lost stop" {
				http.Error(w, "synthetic-marker", 500)
				return
			}
			w.WriteHeader(204)
		case "POST " + base + "/start":
			if f.container["HostConfig"].(object)["RestartPolicy"].(object)["Name"] != "unless-stopped" {
				t.Error("restart policy not restored")
			}
			if f.fault != "ignored start" {
				f.container["State"] = object{"Running": true, "Status": "running", "Health": object{"Status": "starting"}}
			}
			w.WriteHeader(204)
		case "GET " + base + "/archive":
			if r.URL.Query().Get("path") != "/data/." {
				t.Error("bad source path")
			}
			w.Write(f.data)
		case "PUT " + base + "/archive":
			if r.URL.Query().Get("path") != "/data" || r.URL.Query().Get("noOverwriteDirNonDir") != "1" || r.Header.Get("Content-Type") != "application/x-tar" {
				t.Error("bad import")
			}
			if f.fault != "ignored import" {
				f.data, _ = io.ReadAll(r.Body)
			}
			w.WriteHeader(200)
		default:
			if r.Method != "GET" {
				t.Errorf("unexpected %s", op)
				w.WriteHeader(400)
				return
			}
			r.RequestURI = ""
			r.URL.Scheme = "http"
			r.URL.Host = "docker"
			resp, e := origin.http.Do(r)
			if e != nil {
				t.Error(e)
				w.WriteHeader(500)
				return
			}
			defer resp.Body.Close()
			w.WriteHeader(resp.StatusCode)
			io.Copy(w, resp.Body)
		}
	}))
	s.Listener.Close()
	s.Listener = l
	s.Start()
	t.Cleanup(s.Close)
	return f
}

func TestMigrationStopAndAbort(t *testing.T) {
	const post = "POST /v1.44/containers/" + cid
	for _, fault := range []string{"", "lost update", "lost stop", "exited"} {
		t.Run(fault, func(t *testing.T) {
			f := migrationFake(t)
			ctx := context.Background()
			want := []string{post + "/update", post + "/stop"}
			if fault == "exited" {
				f.container["State"] = object{"Status": "exited", "Running": false}
				want = want[:1]
			} else if fault != "" {
				f.fault = fault
				if _, e := f.client(t).StopForMigration(ctx, f.job); e == nil {
					t.Fatal("uncertain success")
				}
				f.fault = ""
			}
			for i := 0; i < 2; i++ {
				o, e := f.client(t).StopForMigration(ctx, f.job)
				if e != nil || o.ContainerID != cid || o.Status != "exited" || o.Running || !reflect.DeepEqual(f.writes, want) {
					t.Fatal(o, e, f.writes)
				}
			}
			if _, e := f.client(t).Ensure(ctx, f.job); !errors.Is(e, ErrConflict) {
				t.Fatal("Ensure bypassed fence", e)
			}
			want = append(want, post+"/update", post+"/start")
			for i := 0; i < 2; i++ {
				o, e := f.client(t).ResumeAfterAbort(ctx, f.job)
				if e != nil || o.ContainerID != cid || !o.Running || !reflect.DeepEqual(f.writes, want) {
					t.Fatal(o, e, f.writes)
				}
			}
			if _, e := f.client(t).Observe(ctx, f.job); e != nil {
				t.Fatal(e)
			}
		})
	}
}

func TestMigrationRefusal(t *testing.T) {
	for _, fault := range []string{"assignment", "volume", "policy", "privileged", "starting", "paused flag", "missing running", "paused", "created", "ignored update", "replacement", "ignored stop", "ignored start"} {
		t.Run(fault, func(t *testing.T) {
			f := migrationFake(t)
			c := f.client(t)
			ctx := context.Background()
			h := f.container["HostConfig"].(object)
			want := 0
			f.fault = fault
			switch fault {
			case "assignment":
				f.job.AssignmentID = "foreign"
			case "volume":
				f.volume["Labels"] = object{}
			case "policy":
				h["RestartPolicy"] = object{"Name": "always"}
			case "privileged":
				h["Privileged"] = true
			case "starting":
				f.container["State"].(object)["Health"] = object{"Status": "starting"}
			case "paused flag":
				f.container["State"].(object)["Paused"] = true
			case "missing running":
				f.container["State"] = object{"Status": "exited"}
			case "paused":
				f.container["State"].(object)["Status"] = "paused"
			case "created":
				f.container["State"] = object{"Status": "created", "Running": false}
			case "ignored update", "replacement":
				want = 1
			case "ignored stop":
				want = 2
			case "ignored start":
				if _, e := c.StopForMigration(ctx, f.job); e != nil {
					t.Fatal(e)
				}
				want = 4
			}
			action := c.StopForMigration
			if fault == "ignored start" {
				action = c.ResumeAfterAbort
			}
			if _, e := action(ctx, f.job); !errors.Is(e, ErrConflict) || len(f.writes) != want {
				t.Fatal(e, f.writes)
			}
			if fault == "assignment" || fault == "volume" || fault == "privileged" || fault == "policy" {
				if _, e := c.ResumeAfterAbort(ctx, f.job); !errors.Is(e, ErrConflict) || len(f.writes) != 0 {
					t.Fatal(e, f.writes)
				}
			}
		})
	}
}

func migrationTar(t *testing.T, name string) []byte {
	var b bytes.Buffer
	tw := tar.NewWriter(&b)
	if e := tw.WriteHeader(&tar.Header{Name: "./", Typeflag: tar.TypeDir, Mode: 0750, Uid: 10001, Gid: 10001}); e != nil {
		t.Fatal(e)
	}
	if name != "" {
		if e := tw.WriteHeader(&tar.Header{Name: name, Mode: 0600, Uid: 10001, Gid: 10001, Size: 3}); e != nil {
			t.Fatal(e)
		}
		tw.Write([]byte("abc"))
	}
	if e := tw.Close(); e != nil {
		t.Fatal(e)
	}
	return b.Bytes()
}

func TestMigrationArchive(t *testing.T) {
	f := migrationFake(t)
	ctx := context.Background()
	c := f.client(t)
	var b bytes.Buffer
	f.data = migrationTar(t, "./state")
	if e := c.ArchiveForMigration(ctx, f.job, &b); e == nil || b.Len() != 0 {
		t.Fatal("export running")
	}
	if _, e := c.StopForMigration(ctx, f.job); e != nil {
		t.Fatal(e)
	}
	if e := c.ArchiveForMigration(ctx, f.job, &b); e != nil || !bytes.Equal(b.Bytes(), f.data) {
		t.Fatal(e)
	}
	f.writes = nil
	imp := func(data []byte) error { return c.ImportForMigration(ctx, f.job, bytes.NewReader(data)) }
	if imp(b.Bytes()) == nil {
		t.Fatal("import into exited source")
	}
	f.container["State"] = object{"Status": "created", "Running": false}
	f.data = migrationTar(t, "other")
	if imp(b.Bytes()) == nil {
		t.Fatal("overwrite")
	}
	f.data = migrationTar(t, "")
	if imp(migrationTar(t, "../secret")) == nil || imp(b.Bytes()[:600]) == nil || len(f.writes) != 0 {
		t.Fatal("unsafe import", f.writes)
	}
	f.fault = "ignored import"
	if imp(b.Bytes()) == nil {
		t.Fatal("unverified import")
	}
	f.fault = ""
	for i := 0; i < 2; i++ {
		if e := imp(b.Bytes()); e != nil || len(f.writes) != 2 || !bytes.Equal(f.data, b.Bytes()) {
			t.Fatal(e, f.writes)
		}
	}
}
