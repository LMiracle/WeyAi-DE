package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"regexp"
	"strings"
	"time"

	"golang.org/x/crypto/ssh"
)

const installCommand = "/usr/local/libexec/weyai-node-install"

var errInstall = errors.New("SSH_INSTALL_UNCONFIRMED")

// Token parsing rejects duplicate and case-folded keys, unlike struct decoding.
func installed(data []byte, digest string) bool {
	dec := json.NewDecoder(bytes.NewReader(data))
	open, err := dec.Token()
	if err != nil || open != json.Delim('{') {
		return false
	}
	want := map[string]string{"stage": "installed", "manifest": digest}
	for dec.More() {
		name, err := dec.Token()
		key, ok := name.(string)
		var value string
		if err != nil || !ok || want[key] == "" || dec.Decode(&value) != nil || value != want[key] {
			return false
		}
		delete(want, key)
	}
	end, err := dec.Token()
	return len(want) == 0 && err == nil && end == json.Delim('}') && dec.Decode(new(any)) == io.EOF
}

func install(t Target, key ssh.Signer, digest string) error {
	if !regexp.MustCompile(`^[a-f0-9]{64}$`).MatchString(digest) {
		return errPolicy
	}
	client, err := connect(t, key, 120*time.Second)
	if err != nil {
		return err
	}
	defer client.Close()
	s, err := client.NewSession()
	if err != nil {
		return errInstall
	}
	defer s.Close()
	var ack bounded
	s.Stdin = strings.NewReader(digest + "\n")
	s.Stdout = &ack
	s.Stderr = io.Discard
	if s.Run(installCommand) != nil || !installed(ack.Bytes(), digest) {
		return errInstall
	}
	return nil
}
