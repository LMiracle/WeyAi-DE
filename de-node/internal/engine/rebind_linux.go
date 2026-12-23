//go:build linux

package engine

import (
	"archive/tar"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"weyai/de-node/internal/transfer"
)

// Rewrite only the authenticated, paused control record before the first volume write.
func rebindArchive(raw []byte, a Assignment, epoch string, grant json.RawMessage) ([]byte, error) {
	if _, err := migrationManifest(raw); err != nil {
		return nil, err
	}
	meta, err := restoreControl(raw)
	if err != nil {
		return nil, err
	}
	boot, ok := meta["boot"].(map[string]any)
	var g struct {
		Scope     []string
		Packet    map[string]any
		Recipient string
	}
	if !ok || epoch == "" || boot["assignment"] != epoch || boot["tenant"] != a.TenantID || boot["employee"] != a.EmployeeID || boot["weyToken"] != true || boot["modelName"] != "openai/gpt-6.2-sol" || json.Unmarshal(grant, &g) != nil || len(g.Scope) != 4 || g.Scope[0] != a.TenantID || g.Scope[1] != a.EmployeeID || g.Scope[2] != "gpt-6.2-sol" || g.Scope[3] != boot["weyEndpoint"] || g.Packet == nil || !fullID.MatchString(g.Recipient) {
		return nil, ErrInvalid
	}
	if _, ok := boot["sealedGrant"].(map[string]any); !ok {
		return nil, ErrInvalid
	}
	boot["sealedGrant"] = g.Packet
	record, err := json.Marshal(meta)
	if err != nil || len(record) > 4<<20 {
		return nil, ErrInvalid
	}
	var out boundedStage
	tw := tar.NewWriter(&out)
	rd := tar.NewReader(bytes.NewReader(raw))
	for {
		h, e := rd.Next()
		if e == io.EOF {
			break
		}
		if e != nil {
			return nil, e
		}
		var src io.Reader = rd
		if h.Name == "control.json" || h.Name == "./control.json" {
			h.Size = int64(len(record))
			delete(h.PAXRecords, "size")
			src = bytes.NewReader(record)
		}
		if e = tw.WriteHeader(h); e != nil {
			return nil, e
		}
		if _, e = io.Copy(tw, src); e != nil {
			return nil, e
		}
	}
	if err = tw.Close(); err != nil {
		return nil, err
	}
	return out.Bytes(), nil
}

var ErrTargetGrant = errors.New("target grant validation failed")

func (c *Client) ImportRebound(ctx context.Context, a Assignment, id string, src io.Reader, key []byte, s transfer.Scope, epoch string, grant json.RawMessage) error {
	if !validScope(a, id, s) || s.Target != a.NodeID || s.Assignment != a.AssignmentID {
		return ErrInvalid
	}
	var b boundedStage
	if err := transfer.Open(&b, src, key, s); err != nil {
		return err
	}
	raw, err := rebindArchive(b.Bytes(), a, epoch, grant)
	if err != nil {
		return err
	}
	if err = c.VerifyRecipient(ctx, a, grant); err != nil {
		return ErrTargetGrant
	}
	return c.importPinned(ctx, a, id, bytes.NewReader(raw))
}
