package engine

import (
	"context"
	"encoding/json"
	"errors"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const cid = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
const image = "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
const nid = "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"

type object = map[string]any
type fixture struct {
	imageLabels       map[string]string
	config            Config
	job               Assignment
	volume, container object
	writes            []string
	fail              bool
}

func fake(t *testing.T) *fixture {
	t.Helper()
	dir, err := os.MkdirTemp(os.Getenv("TMPDIR"), "n")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.RemoveAll(dir) })
	sock := filepath.Join(dir, "s")
	wrap := filepath.Join(dir, "wrap")
	if err = os.WriteFile(wrap, []byte("fake"), 0600); err != nil {
		t.Fatal(err)
	}
	l, err := net.Listen("unix", sock)
	if err != nil {
		t.Fatal(err)
	}
	f := &fixture{config: Config{Socket: sock, NodeID: "node", TenantID: "tenant", Network: "private", ImageID: image, SlotWrapPath: wrap, Env: map[string]string{"DE_INTERNAL_TOKEN": "synthetic-marker", "DE_IM_URL": "http://im:8080", "DE_MODEL_URL": "http://model:11434"}, Limits: Limits{NanoCPUs: 1000000000, Memory: 536870912, PidsLimit: 128}}, job: Assignment{TenantID: "tenant", NodeID: "node", EmployeeID: "employee", AssignmentID: "lease", ImageID: image}}
	s := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		op := r.Method + " " + strings.TrimPrefix(r.URL.Path, "/v1.44")
		if r.Method != "GET" {
			f.writes = append(f.writes, op)
		}
		if f.fail {
			http.Error(w, "synthetic-marker", 500)
			return
		}
		var out any
		switch {
		case op == "GET /networks/private":
			out = object{"Name": "private", "Id": nid, "Driver": "bridge", "Internal": true, "Scope": "local"}
		case op == "GET /images/"+image+"/json":
			out = object{"Id": image, "Config": object{"Labels": f.imageLabels, "Env": []string{"PATH=/usr/bin"}, "Entrypoint": []string{"/usr/bin/python3", "-B", "de-client/enterprise16/worker16.py"}, "WorkingDir": "/app", "Healthcheck": object{"Test": []string{"CMD", "probe"}}, "Volumes": object{"/data": object{}}}}
		case strings.HasPrefix(op, "GET /volumes/"):
			if f.volume == nil {
				w.WriteHeader(404)
				return
			}
			out = f.volume
		case op == "POST /volumes/create":
			json.NewDecoder(r.Body).Decode(&f.volume)
			f.volume["Scope"] = "local"
			out = f.volume
			w.WriteHeader(201)
		case op == "POST /containers/create":
			var c object
			if err := json.NewDecoder(r.Body).Decode(&c); err != nil {
				t.Error(err)
				return
			}
			h := c["HostConfig"].(object)
			delete(c, "HostConfig")
			if h["NetworkMode"] != "private" || h["Memory"] != float64(536870912) || h["PidsLimit"] != float64(128) || h["NanoCPUs"] != float64(1e9) || h["Privileged"] == true || h["PublishAllPorts"] == true || h["PortBindings"] != nil || h["Binds"] != nil || c["Image"] != image || c["User"] != "10001:10001" {
				t.Error("unsafe create")
			}
			mounts := h["Mounts"].([]any)
			if len(mounts) != 2 {
				t.Fatal("mount count")
			}
			actual := []object{}
			for _, m := range mounts {
				v := m.(object)
				switch v["Target"] {
				case "/data":
					if v["Source"] != f.volume["Name"] || v["Type"] != "volume" {
						t.Error("volume")
					}
					actual = append(actual, object{"Type": "volume", "Name": v["Source"], "Destination": "/data", "RW": true, "Driver": "local"})
				case "/run/secrets/de_slot_wrap":
					if v["Source"] != wrap || v["ReadOnly"] != true || v["Type"] != "bind" {
						t.Error("wrap")
					}
					actual = append(actual, object{"Type": "bind", "Destination": v["Target"], "Source": wrap, "RW": false})
				default:
					t.Error("unexpected mount")
				}
			}
			c["Env"] = append(c["Env"].([]any), "PATH=/usr/bin")
			c["Entrypoint"] = []string{"/usr/bin/python3", "-B", "de-client/enterprise16/worker16.py"}
			c["WorkingDir"] = "/app"
			c["Healthcheck"] = object{"Test": []string{"CMD", "probe"}}
			f.container = object{"Id": cid, "Image": image, "Name": "/" + r.URL.Query().Get("name"), "Config": c, "HostConfig": h, "Mounts": actual, "NetworkSettings": object{"Networks": object{"private": object{"NetworkID": nid}}}, "State": object{"Status": "created"}}
			out = object{"Id": cid}
			w.WriteHeader(201)
		case strings.HasPrefix(op, "GET /containers/"):
			if f.container == nil {
				w.WriteHeader(404)
				return
			}
			out = f.container
		case op == "POST /containers/"+cid+"/start":
			f.container["State"] = object{"Running": true, "Status": "running", "Health": object{"Status": "starting"}}
			w.WriteHeader(204)
			return
		default:
			t.Errorf("unexpected %s", op)
			w.WriteHeader(400)
			return
		}
		json.NewEncoder(w).Encode(out)
	}))
	s.Listener.Close()
	s.Listener = l
	s.Start()
	t.Cleanup(s.Close)
	return f
}
func (f *fixture) client(t *testing.T) *Client {
	t.Helper()
	c, e := New(f.config)
	if e != nil {
		t.Fatal(e)
	}
	return c
}
func TestStableVolume(t *testing.T) {
	f := fake(t)
	c := f.client(t)
	ctx := context.Background()
	if _, err := c.Ensure(ctx, f.job); err != nil {
		t.Fatal(err)
	}
	labels := f.volume["Labels"].(object)
	if labels["de.volume"] != "employee-v1" || labels["de.image"] != nil {
		t.Fatal("volume is tied to image")
	}
	p, err := c.prepare(ctx, f.job)
	if err != nil {
		t.Fatal(err)
	}
	p.labels["de.image"] = "sha256:" + strings.Repeat("d", 64)
	if err = c.checkVolume(ctx, p, false); err != nil {
		t.Fatal("compatible image rejected", err)
	}
	for _, k := range []string{"de.node", "de.tenant", "de.employee", "de.assignment", "de.managed", "de.volume"} {
		prev := labels[k]
		labels[k] = "wrong"
		if !errors.Is(c.checkVolume(ctx, p, false), ErrConflict) {
			t.Fatal("accepted drift", k)
		}
		labels[k] = prev
	}
	delete(labels, "de.volume")
	labels["de.image"] = image
	if !errors.Is(c.checkVolume(ctx, p, false), ErrConflict) {
		t.Fatal("unapproved legacy reuse")
	}
	p.labels["de.image"] = image
	if err = c.checkVolume(ctx, p, false); err != nil {
		t.Fatal("existing legacy volume refused", err)
	}
}
func TestPinnedGroupLabel(t *testing.T) {
	f := fake(t)
	ctx := context.Background()
	c := f.client(t)
	f.imageLabels = map[string]string{"io.weyai.worker.group": "2.0.0-rc.4.2-group.1"}
	if _, e := c.Ensure(ctx, f.job); e != nil {
		t.Fatal(e)
	}
	labels := f.container["Config"].(object)["Labels"].(object)
	labels["io.weyai.worker.group"] = "2.0.0-rc.4.2-group.1"
	if _, e := c.Observe(ctx, f.job); e != nil {
		t.Fatal("pinned label refused", e)
	}
	labels["io.weyai.worker.group"] = "not-pinned"
	if _, e := c.Observe(ctx, f.job); !errors.Is(e, ErrConflict) {
		t.Fatal("drift not rejected")
	}
}
func TestAllocation(t *testing.T) {
	f := fake(t)
	c := f.client(t)
	ctx := context.Background()
	if _, e := c.Observe(ctx, f.job); !errors.Is(e, ErrNotFound) || len(f.writes) != 0 {
		t.Fatal(e)
	}
	first, e := c.Ensure(ctx, f.job)
	if e != nil || first.Health != "starting" || first.ContainerID != cid || first.Ready() || len(f.writes) != 3 {
		t.Fatal(first, e, f.writes)
	}
	f.container["State"].(object)["Health"] = object{"Status": "healthy"}
	second, e := c.Ensure(ctx, f.job)
	if e != nil || !second.Ready() || first.Name != second.Name || second.Volume != f.volume["Name"] || len(f.writes) != 3 {
		t.Fatal(second, e)
	}
	delete(f.container["State"].(object), "Health")
	o, e := c.Observe(ctx, f.job)
	if e != nil || o.Ready() {
		t.Fatal(o, e)
	}
}
func TestDrift(t *testing.T) {
	for _, key := range []string{"assignment", "labels", "volume", "driver", "Image", "Memory", "Privileged", "PortBindings", "Mounts", "Env", "networks", "entrypoint"} {
		t.Run(key, func(t *testing.T) {
			f := fake(t)
			c := f.client(t)
			ctx := context.Background()
			if _, e := c.Ensure(ctx, f.job); e != nil {
				t.Fatal(e)
			}
			d := f.container
			d["State"] = object{"Status": "exited"}
			h := d["HostConfig"].(object)
			cfg := d["Config"].(object)
			switch key {
			case "assignment":
				f.job.AssignmentID = "other"
			case "labels":
				cfg["Labels"] = object{}
			case "volume":
				f.volume["Labels"] = object{}
				f.container = nil
			case "driver":
				f.volume["Options"] = object{"device": "/"}
			case "Image":
				d[key] = "sha256:" + cid
			case "Memory":
				h[key] = 0
			case "Privileged":
				h[key] = true
			case "PortBindings":
				h[key] = object{"8080/tcp": []object{{"HostPort": "80"}}}
			case "Mounts":
				d[key] = []object{}
			case "Env":
				cfg[key] = []string{"DE_MODEL_API_KEY=synthetic-marker"}
			case "networks":
				d["NetworkSettings"].(object)["Networks"] = object{"host": object{}}
			case "entrypoint":
				cfg["Entrypoint"] = []string{"sh"}
			}
			if _, e := c.Ensure(ctx, f.job); !errors.Is(e, ErrConflict) || len(f.writes) != 3 || strings.Contains(e.Error(), "synthetic-marker") {
				t.Fatal(e, f.writes)
			}
		})
	}
}
func TestVerifiedRestartAndEmployeeScope(t *testing.T) {
	f := fake(t)
	c := f.client(t)
	ctx := context.Background()
	first, e := c.Ensure(ctx, f.job)
	if e != nil {
		t.Fatal(e)
	}
	f.container["State"] = object{"Status": "exited"}
	if o, e := c.Observe(ctx, f.job); e != nil || o.Ready() || len(f.writes) != 3 {
		t.Fatal(o, e)
	}
	if o, e := c.Ensure(ctx, f.job); e != nil || !o.Running || len(f.writes) != 4 || f.writes[3] != "POST /containers/"+cid+"/start" {
		t.Fatal(o, e, f.writes)
	}
	f.container = nil
	f.volume = nil
	f.job.EmployeeID = "employee2"
	second, e := c.Ensure(ctx, f.job)
	if e != nil || first.Volume == second.Volume || first.Name == second.Name || second.Labels["de.employee"] != "employee2" {
		t.Fatal(second, e)
	}
}

func TestRefuse(t *testing.T) {
	f := fake(t)
	c := f.client(t)
	for _, key := range []string{"DOCKER_HOST", "DE_MODEL_API_KEY", "DE_SLOT_WRAP_PATH", "DE_UNKNOWN"} {
		f.config.Env[key] = "x"
		if _, e := New(f.config); e == nil {
			t.Fatal(key)
		}
		delete(f.config.Env, key)
	}
	for _, change := range []func(*Assignment){func(a *Assignment) { a.ImageID = "latest" }, func(a *Assignment) { a.ImageID = "sha256:" + cid }, func(a *Assignment) { a.EmployeeID = "../" }, func(a *Assignment) { a.TenantID = "other" }, func(a *Assignment) { a.NodeID = "other" }} {
		a := f.job
		change(&a)
		if _, e := c.Ensure(context.Background(), a); e == nil {
			t.Fatal(a)
		}
	}
	f.fail = true
	if _, e := c.Ensure(context.Background(), f.job); e == nil || strings.Contains(e.Error(), "synthetic-marker") || len(f.writes) != 0 {
		t.Fatal(e)
	}
	f.config.SlotWrapPath = f.config.Socket
	if _, e := New(f.config); e == nil {
		t.Fatal("socket accepted")
	}
}
