//go:build linux

package engine

import (
	"context"
	"encoding/json"
	"time"
)

// A disposable, offline verifier runs the same grant opener as the worker. It never
// mounts employee data or returns key bytes. The input contains only a sealed grant.
func (c *Client) VerifyRecipient(ctx context.Context, a Assignment, packet json.RawMessage) error {
	if len(packet) == 0 || len(packet) > 16384 || !json.Valid(packet) {
		return ErrInvalid
	}
	p, e := c.prepare(ctx, a)
	if e != nil {
		return e
	}
	if len(p.host.Mounts) != 2 || !p.host.Mounts[1].ReadOnly {
		return ErrConflict
	}
	const check = `import subprocess,sys,json,re
try:
 g=json.loads(sys.argv[1]);assert set(g)=={'scope','packet','recipient'}
 assert g['scope'][:3]==[sys.argv[2],sys.argv[3],'gpt-6.2-sol']
 assert re.fullmatch(r'https://[^/?#@]+/v1',g['scope'][3])
 def call(op):return subprocess.check_output(['/usr/bin/node','/app/grant16.mjs',op],input=sys.argv[1].encode(),stderr=subprocess.DEVNULL,timeout=6)
 if call('public').decode()!=g['recipient'] or not re.fullmatch(rb'[!-~]{8,4096}',call('open')):sys.exit(1)
except Exception:sys.exit(1)`
	var helper struct{ ID string }
	config := map[string]any{"Image": a.ImageID, "User": "10001:10001", "Entrypoint": []string{"/usr/bin/python3", "-IB", "-c", check, string(packet), a.TenantID, a.EmployeeID}, "Cmd": []string{}, "Healthcheck": map[string]any{"Test": []string{"NONE"}}, "HostConfig": map[string]any{"NetworkMode": "none", "ReadonlyRootfs": true, "CapDrop": []string{"ALL"}, "SecurityOpt": []string{"no-new-privileges"}, "Memory": 268435456, "PidsLimit": 64, "Mounts": []mount{p.host.Mounts[1]}, "AutoRemove": false, "LogConfig": map[string]string{"Type": "none"}}}
	if e = c.call(ctx, "POST", "/containers/create", config, &helper); e != nil || !fullID.MatchString(helper.ID) {
		return ErrConflict
	}
	path := "/containers/" + helper.ID
	defer func() {
		clean, cancel := context.WithTimeout(context.Background(), 8*time.Second)
		defer cancel()
		_ = c.call(clean, "DELETE", path+"?v=true&force=true", nil, nil)
	}()
	if e = c.call(ctx, "POST", path+"/start", nil, nil); e != nil {
		return e
	}
	var result struct{ StatusCode *int }
	if e = c.call(ctx, "POST", path+"/wait", nil, &result); e != nil || result.StatusCode == nil || *result.StatusCode != 0 {
		return ErrConflict
	}
	return nil
}
