// Copyright (c) 2026 MinIO, Inc.
//
// This file is part of MinIO Object Storage stack
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as published by
// the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU Affero General Public License for more details.
//
// You should have received a copy of the GNU Affero General Public License
// along with this program.  If not, see <http://www.gnu.org/licenses/>.

package obs

import (
	"net/http"
	"reflect"
	"testing"
)

func TestTranslateRequestHeaders(t *testing.T) {
	h := http.Header{
		"X-Obs-Meta-Key":       {"first", "second"},
		"X-Obs-Security-Token": {"token"},
		"X-Obs-Location":       {"optional"},
		"X-Obs-Storage-Class":  {"STANDARD"},
		"X-Obs-Copy-Source":    {"/bucket/a"},
		"Content-Type":         {"text/plain"},
	}
	want := http.Header{
		"X-Amz-Meta-Key":       {"first", "second"},
		"X-Amz-Security-Token": {"token"},
		"X-Amz-Storage-Class":  {"STANDARD"},
		"X-Amz-Copy-Source":    {"/bucket/a"},
		"Content-Type":         {"text/plain"},
	}
	if err := TranslateRequestHeaders(h); err != nil || !reflect.DeepEqual(h, want) {
		t.Fatalf("got %v, %v, want %v", h, err, want)
	}
}

func TestRejectUnsupportedHeaders(t *testing.T) {
	for _, tc := range []struct {
		name, value string
		want        error
	}{
		{"X-Obs-Storage-Class", "COLD", ErrInvalidStorageClass},
		{"X-Obs-Acl", "public-read", ErrNotImplemented},
		{"X-Obs-Server-Side-Encryption", "kms", ErrNotImplemented},
		{"X-Obs-Copy-Source", "invalid", ErrInvalidCopySource},
	} {
		h := make(http.Header)
		h.Set(tc.name, tc.value)
		if err := TranslateRequestHeaders(h); err != tc.want {
			t.Errorf("%s: got %v, want %v", tc.name, err, tc.want)
		}
	}
}

func TestTranslateResponseHeaders(t *testing.T) {
	h := http.Header{
		"X-Amz-Bucket-Region": {"eu-test-1"},
		"X-Amz-Meta-Key":      {"first", "second"},
		"Content-Length":      {"42"},
	}
	TranslateResponseHeaders(h)
	want := http.Header{
		"X-Obs-Bucket-Location": {"eu-test-1"},
		"X-Obs-Meta-Key":        {"first", "second"},
		"Content-Length":        {"42"},
	}
	if !reflect.DeepEqual(h, want) {
		t.Fatalf("got %v, want %v", h, want)
	}
}
