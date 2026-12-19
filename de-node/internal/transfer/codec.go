// Package transfer authenticates a single migration object. The caller must
// supply the approved scope independently and enforce one-time migration use.
package transfer

import (
	"crypto/aes"
	"crypto/cipher"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/binary"
	"errors"
	"io"
	"strings"
)

// Scope binds the object to one approved employee and migration. All fields
// are required and compared byte-for-byte through the stream key derivation.
type Scope struct{ Tenant, Employee, Source, Target, Assignment, Migration string }

// V1: magic | random salt | (uint32 plaintext length | ciphertext | tag)*.
// The final record has length zero and its own tag. Integers are big endian.
const (
	magic      = "WDT1"
	headerSize = len(magic) + 32
	chunkSize  = 64 << 10
	maxFrames  = 1 << 24 // at most 1 TiB of data, plus one end record
)

var errInvalid = errors.New("transfer: invalid object")
var errLimit = errors.New("transfer: frame limit exceeded")

func streamCipher(key, header []byte, s Scope) (cipher.AEAD, error) {
	if len(key) != 32 {
		return nil, errors.New("transfer: expected a 32-byte key")
	}
	// HMAC as a PRF with a dedicated random master key. Length prefixes
	// prevent moving bytes between adjacent identifiers without changing the key.
	mac := hmac.New(sha256.New, key)
	mac.Write([]byte("weyai/de-node/transfer/aes-256-gcm/"))
	mac.Write(header)
	for _, id := range []string{s.Tenant, s.Employee, s.Source, s.Target, s.Assignment, s.Migration} {
		if len(id) > 65535 || strings.TrimSpace(id) == "" {
			return nil, errors.New("transfer: invalid scope")
		}
		var size [2]byte
		binary.BigEndian.PutUint16(size[:], uint16(len(id)))
		mac.Write(size[:])
		mac.Write([]byte(id))
	}
	block, err := aes.NewCipher(mac.Sum(nil))
	if err != nil {
		return nil, err
	}
	return cipher.NewGCM(block)
}

func write(dst io.Writer, p []byte) error {
	n, err := dst.Write(p)
	if err == nil && n != len(p) {
		return io.ErrShortWrite
	}
	return err
}

// Seal encrypts src with a dedicated random 32-byte key. Discard dst on error.
func Seal(dst io.Writer, src io.Reader, key []byte, scope Scope) error {
	var header [headerSize]byte
	copy(header[:], magic)
	if _, err := rand.Read(header[len(magic):]); err != nil {
		return err
	}
	gcm, err := streamCipher(key, header[:], scope)
	if err != nil {
		return err
	}
	if err := write(dst, header[:]); err != nil {
		return err
	}
	buf := make([]byte, chunkSize+gcm.Overhead())
	var nonce [12]byte
	var size [4]byte
	// Every stream has its own key. The implicit nonce is the record's
	// position, including the end record, never a value read from the wire.
	eof := false
	for seq := uint64(0); ; seq++ {
		n := 0
		for !eof && n < chunkSize {
			m, err := src.Read(buf[n:chunkSize])
			n += m
			switch {
			case err == io.EOF:
				eof = true
			case err != nil:
				return err
			case m == 0:
				return io.ErrNoProgress
			}
		}
		if seq == maxFrames && n != 0 {
			return errLimit
		}
		binary.BigEndian.PutUint64(nonce[4:], seq)
		binary.BigEndian.PutUint32(size[:], uint32(n))
		frame := gcm.Seal(buf[:0], nonce[:], buf[:n], size[:])
		if err := write(dst, size[:]); err != nil {
			return err
		}
		if err := write(dst, frame); err != nil {
			return err
		}
		if n == 0 {
			return nil
		}
	}
}

// Open writes verified chunks to private staging only. A late failure can leave
// a plaintext prefix or even all data in dst. Publish only after a nil return
// (authenticated end and exact EOF), otherwise discard the staged object.
func Open(dst io.Writer, src io.Reader, key []byte, scope Scope) error {
	var header [headerSize]byte
	if _, err := io.ReadFull(src, header[:]); err != nil {
		return err
	}
	if string(header[:len(magic)]) != magic {
		return errInvalid
	}
	gcm, err := streamCipher(key, header[:], scope)
	if err != nil {
		return err
	}
	buf := make([]byte, chunkSize+gcm.Overhead())
	var nonce [12]byte
	var size [4]byte
	for seq := uint64(0); ; seq++ {
		if _, err := io.ReadFull(src, size[:]); err != nil {
			return err
		}
		n := binary.BigEndian.Uint32(size[:])
		if n > chunkSize {
			return errInvalid
		}
		if seq == maxFrames && n != 0 {
			return errLimit
		}
		frame := buf[:int(n)+gcm.Overhead()]
		if _, err := io.ReadFull(src, frame); err != nil {
			return err
		}
		binary.BigEndian.PutUint64(nonce[4:], seq)
		plain, err := gcm.Open(buf[:0], nonce[:], frame, size[:])
		if err != nil {
			return errInvalid
		}
		if n == 0 {
			_, err := io.ReadFull(src, buf[:1])
			if err == io.EOF {
				return nil
			}
			if err != nil {
				return err
			}
			return errInvalid
		}
		if err := write(dst, plain); err != nil {
			return err
		}
	}
}
