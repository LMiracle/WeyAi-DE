package engine

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"net/http"
	"regexp"
	"strings"
	"time"
)

// Tenant project names never contain administrator-provided strings.
func Project42(node, tenant string) string {
	id := sha256.Sum256([]byte(node + "\x00" + tenant))
	return "derc42" + hex.EncodeToString(id[:10])
}

// PreparePool runs only against the local pinned daemon. Both endpoints are
// operator configuration, not fields from a server request.
func (c *Client) PreparePool(ctx context.Context, tenant, agent, relay string, initialize bool) (string, error) {
	valid := regexp.MustCompile(`^[a-f0-9]{32}$`)
	if !valid.MatchString(tenant) || tenant == c.cfg.TenantID || !identifier.MatchString(agent) || !identifier.MatchString(relay) || agent == relay {
		return "", ErrInvalid
	}
	project := Project42(c.cfg.NodeID, tenant)
	network := project + "_managed"
	vol := project + "_nodewrap"
	labels := map[string]string{"de.owner": project, "de.tenant": tenant, "de.node": c.cfg.NodeID}
	owned := func(tags map[string]string) bool {
		for k, v := range labels {
			if tags[k] != v {
				return false
			}
		}
		return true
	}
	var net struct {
		ID, Name, Driver string
		Internal         bool
		Labels           map[string]string
		Containers       map[string]any
	}
	getNet := func() error { return c.call(ctx, "GET", "/networks/"+network, nil, &net) }
	if e := getNet(); e == ErrNotFound && initialize {
		if e = c.call(ctx, "POST", "/networks/create", map[string]any{"Name": network, "Driver": "bridge", "Internal": true, "CheckDuplicate": true, "Labels": labels}, nil); e != nil {
			return "", e
		}
		if e = getNet(); e != nil {
			return "", e
		}
	} else if e != nil {
		return "", e
	}
	if net.Name != network || net.Driver != "bridge" || !net.Internal || !owned(net.Labels) || !fullID.MatchString(net.ID) {
		return "", ErrConflict
	}
	for _, name := range []string{agent, relay} {
		var info struct {
			ID              string
			NetworkSettings struct {
				Networks map[string]struct {
					NetworkID string
					Aliases   []string
				}
			}
		}
		inspect := func() error { return c.call(ctx, "GET", "/containers/"+name+"/json", nil, &info) }
		if inspect() != nil || !fullID.MatchString(info.ID) || info.NetworkSettings.Networks[c.cfg.Network].NetworkID == "" {
			return "", ErrConflict
		}
		aliases := []string{"node"}
		if name == relay {
			aliases = []string{"edge", "api.weytoken.com", "kb.weytoken.com"}
		}
		if info.NetworkSettings.Networks[network].NetworkID == "" {
			if e := c.call(ctx, "POST", "/networks/"+net.ID+"/connect", map[string]any{"Container": info.ID, "EndpointConfig": map[string]any{"Aliases": aliases}}, nil); e != nil {
				return "", e
			}
		}
		if inspect() != nil || info.NetworkSettings.Networks[network].NetworkID != net.ID {
			return "", ErrConflict
		}
	}
	var v struct {
		Name, Driver, Scope string
		Labels, Options     map[string]string
	}
	if e := c.call(ctx, "GET", "/volumes/"+vol, nil, &v); e == ErrNotFound && initialize {
		if e = c.call(ctx, "POST", "/volumes/create", map[string]any{"Name": vol, "Driver": "local", "Labels": labels}, &v); e != nil {
			return "", e
		}
	} else if e != nil {
		return "", e
	}
	if v.Name != vol || v.Driver != "local" || v.Scope != "local" || len(v.Options) != 0 || !owned(v.Labels) {
		return "", ErrConflict
	}
	if !initialize {
		return "", nil
	}
	// The helper never receives Docker access, network, credentials or a caller command.
	// It creates a key atomically inside the dedicated volume and emits only the public recipient.
	const provision = `import os,stat,secrets,subprocess
os.umask(0o077)
p='/run/secrets/de_slot_wrap'
if not os.path.lexists(p):
 tmp=p+'.'+secrets.token_hex(10)
 with open(tmp,'xb') as f:
  f.write(secrets.token_bytes(32));f.flush();os.fsync(f.fileno())
 try:os.link(tmp,p)
 except FileExistsError:pass
 finally:os.unlink(tmp)
 os.fsync(os.open('/run/secrets',os.O_DIRECTORY))
s=os.lstat(p)
if s.st_uid==0 and stat.S_ISREG(s.st_mode) and s.st_size==32 and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o600:
 os.chown(p,10001,10001,follow_symlinks=False);s=os.lstat(p)
if not (s.st_uid==10001 and s.st_size==32 and stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode)==0o600):raise RuntimeError()
print(subprocess.check_output(['/usr/bin/node','/app/grant16.mjs','public'],input=b'{}',user=10001,group=10001).decode(),end='')`
	var helper struct{ ID string }
	cfg := map[string]any{"Image": c.cfg.ImageID, "User": "0:0", "Labels": labels, "Entrypoint": []string{"/usr/bin/python3", "-IB", "-c", provision}, "Cmd": []string{}, "Healthcheck": map[string]any{"Test": []string{"NONE"}}, "HostConfig": map[string]any{"NetworkMode": "none", "ReadonlyRootfs": true, "CapDrop": []string{"ALL"}, "CapAdd": []string{"CHOWN", "SETUID", "SETGID"}, "SecurityOpt": []string{"no-new-privileges"}, "Memory": 268435456, "PidsLimit": 64, "Mounts": []map[string]any{{"Type": "volume", "Source": vol, "Target": "/run/secrets"}}}}
	if e := c.call(ctx, "POST", "/containers/create", cfg, &helper); e != nil || !fullID.MatchString(helper.ID) {
		return "", ErrConflict
	}
	path := "/containers/" + helper.ID
	defer func() {
		clean, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = c.call(clean, "DELETE", path+"?v=true&force=true", nil, nil)
	}()
	if e := c.call(ctx, "POST", path+"/start", nil, nil); e != nil {
		return "", e
	}
	var result struct{ StatusCode int }
	if e := c.call(ctx, "POST", path+"/wait", nil, &result); e != nil || result.StatusCode != 0 {
		return "", fmt.Errorf("tenant key init failed: %d", result.StatusCode)
	}
	req, e := http.NewRequestWithContext(ctx, "GET", "http://docker/v1.44"+path+"/logs?stdout=1&stderr=0", nil)
	if e != nil {
		return "", e
	}
	resp, e := c.http.Do(req)
	if e != nil {
		return "", e
	}
	defer resp.Body.Close()
	data, e := io.ReadAll(io.LimitReader(resp.Body, 73))
	if e != nil || resp.StatusCode != 200 || len(data) != 72 || data[0] != 1 || data[7] != 64 || !fullID.Match(data[8:]) || strings.Trim(string(data[8:]), "0") == "" {
		return "", ErrInvalid
	}
	return string(data[8:]), nil
}
