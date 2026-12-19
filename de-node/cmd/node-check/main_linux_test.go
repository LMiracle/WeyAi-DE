package main

import (
	"crypto/x509"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestPair(t *testing.T) {
	a := report{Schema: 1, Engine: strings.Repeat("1", 64), Host: strings.Repeat("2", 64), Origin: strings.Repeat("3", 64), Image: worker, CA: strings.Repeat("4", 64), Network: true, System: true, Account: true, Capacity: true, TLS: true, Runtime: true, Native: true}
	b := a
	b.Host = strings.Repeat("5", 64)
	b.Engine = strings.Repeat("6", 64)
	if !pair(a, b) {
		t.Fatal("valid pair")
	}
	for _, change := range []func(*report){func(x *report) { x.Engine = a.Engine }, func(x *report) { x.Host = a.Host }, func(x *report) { x.CA = x.Host }, func(x *report) { x.Image = "latest" }, func(x *report) { x.Network = false }, func(x *report) { x.Native = false }, func(x *report) { x.Account = false }, func(x *report) { x.TLS = false }, func(x *report) { x.Runtime = false }, func(x *report) { x.System = false }, func(x *report) { x.Capacity = false }} {
		c := b
		change(&c)
		if pair(a, c) {
			t.Fatal("invalid pair accepted")
		}
	}
}
func TestTLS(t *testing.T) {
	s := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "GET" || r.URL.Path != "/health" || r.Header.Get("Authorization") != "" {
			t.Error("scope")
		}
		json.NewEncoder(w).Encode(map[string]string{"service": "DE-Server", "version": "2.0.0-beta.3"})
	}))
	defer s.Close()
	roots := x509.NewCertPool()
	roots.AddCert(s.Certificate())
	if !health(s.URL, roots) {
		t.Fatal("health")
	}
	if health(s.URL, x509.NewCertPool()) {
		t.Fatal("wrong CA")
	}
	for _, v := range []string{"http://example.org", "https://user@example.org", "https://example.org/api", "https://example.org?key=x"} {
		if validOrigin(v) {
			t.Fatal("bad origin")
		}
	}
}
