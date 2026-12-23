package main

import (
	"context"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"
)

type instance44 struct {
	ID       string `json:"id"`
	Employee string `json:"employee"`
	Tenant   string `json:"tenant"`
	Image    string `json:"image"`
	State    string `json:"state"`
	Health   string `json:"health"`
}

func observe44(n *nodeSession, m *report) {
	m.HostName = os.Getenv("DE_HOST_NAME")
	m.HostOS = os.Getenv("DE_HOST_OS")
	m.HostIP = os.Getenv("DE_HOST_IP")
	if n.c.policy == "" || m.DockerStatus != "running" {
		return
	}
	p, err := readPolicy(n.c.policy)
	if err != nil {
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 4*time.Second)
	defer cancel()
	transport := &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", p.Socket)
	}}
	defer transport.CloseIdleConnections()
	client := http.Client{Transport: transport, CheckRedirect: noRedirect}
	missing := false
	get := func(path string, dest any) bool {
		req, err := http.NewRequestWithContext(ctx, "GET", "http://localhost/v1.44/"+path, nil)
		if err != nil {
			return false
		}
		res, err := client.Do(req)
		if err != nil {
			return false
		}
		defer res.Body.Close()
		if strings.HasPrefix(path, "images/") && res.StatusCode == 404 {
			missing = true
		}
		return res.StatusCode == 200 && json.NewDecoder(io.LimitReader(res.Body, 4<<20)).Decode(dest) == nil
	}
	var image struct{ ID string }
	var bridge struct {
		Internal   bool
		Driver     string
		Containers map[string]struct{ Name string }
	}
	imageOK := get("images/"+p.Image+"/json", &image) && image.ID == p.Image
	if (!imageOK && !missing) || !get("networks/"+p.Network, &bridge) || !bridge.Internal || bridge.Driver != "bridge" {
		return
	}
	for _, v := range bridge.Containers {
		if v.Name != "" && v.Name == os.Getenv("DE_POOL_RELAY") {
			m.Ready = imageOK
			m.ImageMissing = missing
		}
	}
	filter, _ := json.Marshal(map[string][]string{"label": {"de.node=" + n.id.Node, "de.managed=de-node"}})
	var list []struct {
		ID, ImageID, State, Status string
		Labels                     map[string]string
	}
	if !get("containers/json?all=1&filters="+url.QueryEscape(string(filter)), &list) {
		m.Ready = false
		m.ImageMissing = false
		return
	}
	for _, v := range list {
		if len(m.Instances) >= 100 {
			break
		}
		if v.Labels["de.node"] != n.id.Node || v.Labels["de.managed"] != "de-node" || v.Labels["de.employee"] == "" || v.Labels["de.tenant"] == "" || v.ImageID != v.Labels["de.image"] {
			continue
		}
		health := "unknown"
		for _, val := range []string{"healthy", "unhealthy", "health: starting"} {
			if strings.Contains(v.Status, "("+val+")") {
				health = strings.TrimPrefix(val, "health: ")
			}
		}
		m.Instances = append(m.Instances, instance44{v.ID, v.Labels["de.employee"], v.Labels["de.tenant"], v.ImageID, v.State, health})
	}
}
