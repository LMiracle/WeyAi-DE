package main

import (
	"bytes"
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"
	"testing"
)

func TestStage(t *testing.T) {
	for _, kind := range []string{"normal", "tamper", "wrong-pin", "symlink", "bad-unit", "no-invite", "wrong-origin", "rollback"} {
		t.Run(kind, func(t *testing.T) {
			root := t.TempDir()
			dir := t.TempDir()
			os.Chmod(root, 0700)
			os.Chmod(dir, 0700)
			unit, e := os.ReadFile("../../../deploy/enterprise20/de-node.service")
			if e != nil {
				t.Fatal(e)
			}
			if kind == "bad-unit" {
				unit = append(unit, []byte("changed")...)
			}
			elf, e := os.ReadFile(os.Args[0])
			if e != nil {
				t.Fatal(e)
			}
			ca, e := os.ReadFile("/etc/ssl/certs/ca-certificates.crt")
			if e != nil {
				t.Fatal(e)
			}
			ca = ca[:bytes.Index(ca, []byte("-----END CERTIFICATE-----"))+25]
			ca = append(ca, '\n')
			files := map[string][]byte{"de-node": elf, "de-node.service": unit, "ca.pem": ca, "server.env": []byte("DE_NODE_SERVER=https://example.invalid:8443\n"), "enroll.json": []byte(`{"tenantId":"test","nodeId":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}`)}
			if kind == "no-invite" {
				delete(files, "enroll.json")
			}
			if kind == "wrong-origin" {
				files["server.env"] = []byte("DE_NODE_SERVER=http://localhost\n")
			}
			manifest := ""
			for name, data := range files {
				if e = os.WriteFile(filepath.Join(dir, name), data, 0600); e != nil {
					t.Fatal(e)
				}
				manifest += fmt.Sprintf("%x  %s\n", sha256.Sum256(data), name)
			}
			os.WriteFile(dir+"/SHA256SUMS", []byte(manifest), 0600)
			pin := fmt.Sprintf("%x", sha256.Sum256([]byte(manifest)))
			if kind == "tamper" {
				os.WriteFile(dir+"/de-node", []byte("tampered"), 0600)
			}
			if kind == "wrong-pin" {
				pin = "BAD"
			}
			if kind == "symlink" {
				os.Symlink(dir, root+"/etc")
			}
			c := options{root: root, bundle: dir, pin: pin, dry: true}
			err := install(c, nil)
			if kind != "normal" && kind != "rollback" {
				if err == nil {
					t.Fatal("accepted invalid input")
				}
				return
			}
			if err != nil {
				t.Fatal(err)
			}
			if entries, _ := os.ReadDir(root); len(entries) != 0 {
				t.Fatal("preflight modified root")
			}
			c.dry = false
			if kind == "rollback" {
				if install(c, func(bool) error { return fmt.Errorf("injected") }) == nil {
					t.Fatal("accepted failed activation")
				}
				if _, e = os.Stat(root + "/usr/local/bin/de-node"); !os.IsNotExist(e) {
					t.Fatal("binary still present")
				}
				return
			}
			if e = install(c, nil); e != nil {
				t.Fatal(e)
			}
			state := root + "/var/lib/de-node/"
			if st, e := os.Stat(state + "enroll.json"); e != nil || st.Mode().Perm() != 0600 {
				t.Fatal("invitation mode")
			}
			os.Remove(state + "enroll.json")
			os.WriteFile(state+"identity.json", []byte("preserve"), 0600)
			if e = install(c, nil); e != nil {
				t.Fatal(e)
			}
			if _, e = os.Stat(state + "enroll.json"); !os.IsNotExist(e) {
				t.Fatal("replayed invitation")
			}
			if b, _ := os.ReadFile(state + "identity.json"); string(b) != "preserve" {
				t.Fatal("identity changed")
			}
		})
	}
}
