// Runtime-only TLS ingress. Install beside IM, not on the administration listener.
package main

import (
	"crypto/tls"
	"flag"
	"log"
	"net/http"
	"net/http/httputil"
	"net/url"
	"regexp"
	"time"
)

var (
	events   = regexp.MustCompile(`^/runtime/de-group-events-v2/[A-Za-z0-9_.-]{1,80}/(tail|[0-9]{1,19})$`)
	incoming = regexp.MustCompile(`^/runtime/de-incoming/m-[A-Za-z0-9_-]{1,126}(\?offset=[0-9]{1,16})?$`)
	bearer   = regexp.MustCompile(`^Bearer [A-Za-z0-9_.-]{16,}$`)
	company  = regexp.MustCompile(`^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,79}$`)
)

func edge(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		path := r.RequestURI
		ok := r.Method == "GET" && (events.MatchString(path) || incoming.MatchString(path)) || r.Method == "POST" && (path == "/runtime-renew" || path == "/runtime/cli" || path == "/runtime/de-work" || path == "/runtime/de-group-reply")
		if !ok || r.URL.IsAbs() || r.Header.Get("Upgrade") != "" {
			http.NotFound(w, r)
			return
		}
		auth, tenant := r.Header.Get("Authorization"), r.Header.Get("X-Company-Id")
		if len(r.Header.Values("Authorization")) != 1 || len(auth) > 8199 || !bearer.MatchString(auth) || (path != "/runtime-renew" && (len(r.Header.Values("X-Company-Id")) != 1 || !company.MatchString(tenant))) {
			http.Error(w, "unauthorized", 401)
			return
		}
		if r.ContentLength < 0 || r.ContentLength > 8<<20 || (r.Method == "GET" && r.ContentLength != 0) {
			http.Error(w, "bad body", 400)
			return
		}
		r.Header = make(http.Header)
		r.Header.Set("Authorization", auth)
		r.Header.Set("Content-Type", "application/json")
		if path != "/runtime-renew" {
			r.Header.Set("X-Company-Id", tenant)
		}
		w.Header().Set("Cache-Control", "no-store")
		next.ServeHTTP(w, r)
	})
}
func main() {
	addr := flag.String("listen", "127.0.0.1:8443", "dedicated runtime listener")
	cert := flag.String("cert", "", "server TLS chain")
	key := flag.String("key", "", "server TLS key")
	flag.Parse()
	upstream, _ := url.Parse("http://im:8080")
	proxy := &httputil.ReverseProxy{Rewrite: func(p *httputil.ProxyRequest) { p.SetURL(upstream) }, Transport: &http.Transport{ResponseHeaderTimeout: 15 * time.Second, MaxIdleConnsPerHost: 32}, ModifyResponse: func(r *http.Response) error { r.Header.Del("Set-Cookie"); r.Header.Del("Location"); return nil }}
	s := http.Server{Handler: edge(proxy), Addr: *addr, TLSConfig: &tls.Config{MinVersion: tls.VersionTLS12}, ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 20 * time.Second, WriteTimeout: 30 * time.Second, IdleTimeout: 30 * time.Second, MaxHeaderBytes: 16384}
	log.Fatal(s.ListenAndServeTLS(*cert, *key))
}
