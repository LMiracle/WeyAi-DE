package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"regexp"
	"time"
	"weyai/de-node/internal/engine"
)

var poolID = regexp.MustCompile(`^[a-f0-9]{32}$`)

type poolRequest struct {
	Tenant string `json:"tenantId"`
	ID     string `json:"requestId"`
}
type poolResult struct {
	poolRequest
	Public string `json:"publicKey"`
	Error  string `json:"error"`
}

func (n *nodeSession) preparePool(req poolRequest) poolResult {
	out := poolResult{poolRequest: req, Error: "PREPARE_FAILED"}
	base, e := readPolicy(n.c.policy)
	if e != nil {
		return out
	}
	x, e := base.bind(*n.id)
	if e != nil {
		return out
	}
	c, ok := x.engine.(*engine.Client)
	if !ok {
		return out
	}
	relay := os.Getenv("DE_POOL_RELAY")
	agent, e := os.Hostname()
	if e != nil || relay == "" {
		return out
	}
	ctx, cancel := context.WithTimeout(context.Background(), 35*time.Second)
	defer cancel()
	public, e := c.PreparePool(ctx, req.Tenant, agent, relay, true)
	if e != nil {
		return out
	}
	file := n.c.policy + "." + req.Tenant
	project := engine.Project42(n.id.Node, req.Tenant)
	p, e := readPolicy(file)
	if _, err := os.Lstat(file); errors.Is(err, os.ErrNotExist) {
		p = base
		p.Network = project + "_managed"
		p.Wrap = "/node-keys-" + req.Tenant + "/de_slot_wrap"
		key := make([]byte, 32)
		if _, e = rand.Read(key); e != nil {
			return out
		}
		p.Env["DE_INTERNAL_TOKEN"] = hex.EncodeToString(key)
		clear(key)
		var raw []byte
		raw, e = json.Marshal(p)
		if e != nil || n.commitFile(file, raw) != nil {
			return out
		}
		p, e = readPolicy(file)
	}
	if e != nil || p.Network != project+"_managed" || p.Wrap != "/node-keys-"+req.Tenant+"/de_slot_wrap" || p.Image != base.Image || p.Socket != base.Socket {
		return out
	}
	if _, e = p.bind(identity{Node: n.id.Node, Tenant: req.Tenant}); e != nil {
		return out
	}
	out.Public = public
	out.Error = ""
	return out
}
