package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestEdge(t *testing.T) {
	for _, tc := range []struct {
		method, path string
		status       int
	}{
		{"GET", "/runtime/de-group-events-v2/g-a/tail", 200}, {"POST", "/runtime-renew", 200}, {"POST", "/runtime/cli", 200}, {"GET", "/runtime/de-incoming/m-123?offset=1048576", 200}, {"GET", "/runtime/de-incoming/m-123?other=x", 404}, {"POST", "/enroll", 404}, {"POST", "/sync", 404}, {"GET", "/api/auth/me", 404}, {"POST", "/runtime/%63li", 404}, {"GET", "/runtime/../health", 404}, {"GET", "/runtime/cli", 404}} {
		t.Run(tc.path, func(t *testing.T) {
			handler := edge(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.Header.Get("Cookie") != "" || r.Header.Get("X-Forwarded-For") != "" {
					t.Fatal("forwarded unexpected header")
				}
				w.WriteHeader(200)
			}))
			r := httptest.NewRequest(tc.method, tc.path, nil)
			r.Header.Set("Cookie", "forbidden")
			r.Header.Set("X-Forwarded-For", "forbidden")
			if tc.status == 200 {
				rec := httptest.NewRecorder()
				handler.ServeHTTP(rec, r)
				if rec.Code != 401 {
					t.Fatal(rec.Code)
				}
			}
			r.Header.Set("Authorization", "Bearer "+strings.Repeat("a", 64))
			r.Header.Set("X-Company-Id", "qa")
			rec := httptest.NewRecorder()
			handler.ServeHTTP(rec, r)
			if rec.Code != tc.status {
				t.Fatal(rec.Code)
			}
		})
	}
}
