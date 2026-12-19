package transfer

import (
	"bytes"
	"crypto/rand"
	"errors"
	"io"
	"testing"
	"testing/iotest"
)

var approved = Scope{"tenant", "employee", "src", "dst", "assignment", "migration"}

func testKey(t *testing.T) []byte {
	t.Helper()
	k := make([]byte, 32)
	if _, err := rand.Read(k); err != nil {
		t.Fatal(err)
	}
	return k
}

func encode(t *testing.T, k, p []byte) []byte {
	t.Helper()
	var w bytes.Buffer
	if err := Seal(&w, iotest.DataErrReader(bytes.NewReader(p)), k, approved); err != nil {
		t.Fatal(err)
	}
	return w.Bytes()
}

func TestRoundTrip(t *testing.T) {
	k := testKey(t)
	for _, n := range []int{0, 1, 65535, 65536, 65537, 3*65536 + 7} {
		p := bytes.Repeat([]byte{42}, n)
		a, b := encode(t, k, p), encode(t, k, p)
		if bytes.Equal(a[4:36], b[4:36]) || bytes.Equal(a[36:], b[36:]) {
			t.Fatal("repeated salt or payload")
		}
		if n > 32 && bytes.Contains(a, p) {
			t.Fatal("exposed plaintext")
		}
		var w bytes.Buffer
		if err := Open(&w, iotest.HalfReader(bytes.NewReader(a)), k, approved); err != nil || !bytes.Equal(w.Bytes(), p) {
			t.Fatalf("size %d: %v, got %d", n, err, w.Len())
		}
	}
}

func TestScopeAndKey(t *testing.T) {
	k := testKey(t)
	wire := encode(t, k, []byte("private"))
	reject := func(key []byte, s Scope) {
		var w bytes.Buffer
		if Open(&w, bytes.NewReader(wire), key, s) == nil || w.Len() != 0 {
			t.Fatal("unbound key or scope")
		}
	}
	reject(testKey(t), approved)
	s := approved
	s.Tenant, s.Employee = "tenante", "mployee"
	reject(k, s)
	for i := 0; i < 6; i++ {
		s := approved
		field := []*string{&s.Tenant, &s.Employee, &s.Source, &s.Target, &s.Assignment, &s.Migration}[i]
		*field += "!"
		reject(k, s)
		*field = " "
		if Seal(io.Discard, bytes.NewReader(nil), k, s) == nil {
			t.Fatal("blank identity")
		}
	}
	for _, n := range []int{0, 1, 31, 33} {
		if Seal(io.Discard, bytes.NewReader(nil), make([]byte, n), approved) == nil {
			t.Fatal("invalid key length")
		}
	}
}

func TestCorruption(t *testing.T) {
	k := testKey(t)
	for _, p := range [][]byte{nil, []byte("secret")} {
		a := encode(t, k, p)
		for i := range a {
			if Open(io.Discard, bytes.NewReader(a[:i]), k, approved) == nil {
				t.Fatalf("accepted cut at %d", i)
			}
			a[i] ^= 1
			if Open(io.Discard, bytes.NewReader(a), k, approved) == nil {
				t.Fatalf("accepted mutation at %d", i)
			}
			a[i] ^= 1
		}
	}
}

func TestFrameOrder(t *testing.T) {
	k := testKey(t)
	p := make([]byte, 2*65536)
	a, b := encode(t, k, p), encode(t, k, p)
	const h = 36
	const f = 4 + 65536 + 16
	header, first, second, end := a[:h], a[h:h+f], a[h+f:h+2*f], a[h+2*f:]
	for name, parts := range map[string][][]byte{
		"swap": {header, second, first, end}, "duplicate": {header, first, first, second, end}, "drop": {header, first, end}, "splice": {header, b[h : h+f], second, end}, "foreign end": {header, first, second, b[h+2*f:]}, "missing end": {header, first, second}, "extra": {a, {0}}, "concat": {a, b}, "oversize": {header, {255, 255, 255, 255}},
	} {
		t.Run(name, func(t *testing.T) {
			var w bytes.Buffer
			if Open(&w, bytes.NewReader(bytes.Join(parts, nil)), k, approved) == nil {
				t.Fatal("accepted malformed stream")
			}
			if (name == "swap" || name == "splice") && w.Len() != 0 {
				t.Fatal("released unauthenticated frame")
			}
		})
	}
}

type shortWriter struct{}

func (shortWriter) Write(p []byte) (int, error) { return len(p) - 1, nil }

func TestIOFailure(t *testing.T) {
	k := testKey(t)
	a := encode(t, k, []byte("payload"))
	fail := errors.New("read failed")
	for _, fn := range []func(io.Writer, io.Reader, []byte, Scope) error{Seal, Open} {
		if err := fn(shortWriter{}, bytes.NewReader(a), k, approved); !errors.Is(err, io.ErrShortWrite) {
			t.Fatal(err)
		}
		if err := fn(io.Discard, io.MultiReader(bytes.NewReader(a), iotest.ErrReader(fail)), k, approved); !errors.Is(err, fail) {
			t.Fatal(err)
		}
	}
}
