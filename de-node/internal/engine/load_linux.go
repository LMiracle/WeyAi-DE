package engine

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
)

// The caller has verified the full archive and its single, untagged target.
func (c *Client) LoadVerified(ctx context.Context, target string, body io.Reader) error {
	req, e := http.NewRequestWithContext(ctx, "POST", "http://docker/v1.44/images/load?quiet=1", io.NopCloser(body))
	if e != nil {
		return e
	}
	req.Header.Set("Content-Type", "application/x-tar")
	client := *c.http
	client.Timeout = 0
	resp, e := client.Do(req)
	if e != nil {
		return e
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return ErrInvalid
	}
	decoder := json.NewDecoder(io.LimitReader(resp.Body, 1<<20))
	for {
		var part struct{ Error string }
		e = decoder.Decode(&part)
		if e == io.EOF {
			break
		}
		if e != nil || part.Error != "" {
			return ErrInvalid
		}
	}
	if c.inspectTarget(ctx, target) != "" {
		return ErrConflict
	}
	return nil
}
