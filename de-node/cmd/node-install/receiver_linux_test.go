package main

import (
	"bytes"
	"encoding/binary"
	"fmt"
	"os"
	"strings"
	"testing"
)

func TestStageFrame(t *testing.T) {
	dir := t.TempDir()
	os.Chmod(dir, 0700)
	names := []string{"de-node", unit, "ca.pem", "server.env", "enroll.json"}
	var manifest string
	for _, n := range names {
		manifest += fmt.Sprintf("%s  %s\n", hash([]byte(n)), n)
	}
	var b bytes.Buffer
	pin := hash([]byte(manifest))
	b.WriteString(pin)
	for _, part := range append([]string{manifest}, names...) {
		binary.Write(&b, binary.BigEndian, uint32(len(part)))
		b.WriteString(part)
	}
	data := b.Bytes()
	for _, bad := range [][]byte{data[:65], append(append([]byte{}, data...), 1), bytes.Replace(data, []byte("enroll.json"), []byte("../bad-file"), 1), data[:len(data)-1]} {
		if _, e := stageFrame(dir, bytes.NewReader(bad)); e == nil {
			t.Fatal("damaged frame accepted")
		}
	}
	for i := 0; i < 2; i++ {
		if got, e := stageFrame(dir, bytes.NewReader(data)); e != nil || got != pin {
			t.Fatal(got, e)
		}
	}
	dst := dir + "/.weyai-node-inbox/" + pin + "/enroll.json"
	os.WriteFile(dst, []byte("changed"), 0600)
	if _, e := stageFrame(dir, bytes.NewReader(data)); e == nil {
		t.Fatal("reused changed file")
	}
	if _, e := acceptDigest(strings.NewReader(pin + "\nextra")); e == nil {
		t.Fatal("extra input")
	}
	if got, e := acceptDigest(strings.NewReader(pin + "\n")); e != nil || got != pin {
		t.Fatal("valid digest")
	}
}
