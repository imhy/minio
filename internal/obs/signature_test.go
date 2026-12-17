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
	"net/http/httptest"
	"testing"
)

func TestStringToSign(t *testing.T) {
	const path = "/bucket/a//b%2Bc%20d"
	r := httptest.NewRequest(http.MethodPut, path+"?uploadId=a%2Bb%3D&partNumber=2", nil)
	r.Header.Set("Content-Type", "text/plain")
	r.Header.Set("Content-MD5", "checksum")
	r.Header.Set("Date", "ignored")
	r.Header.Set("X-Obs-Date", "Tue, 01 Jul 2025 15:02:01 GMT")
	r.Header.Set("X-Obs-Meta-A-Long", "last")
	r.Header.Add("X-Obs-Meta-A", "first")
	r.Header.Add("X-Obs-Meta-A", "second")
	want := "PUT\nchecksum\ntext/plain\n\nx-obs-date:Tue, 01 Jul 2025 15:02:01 GMT\n" +
		"x-obs-meta-a:first,second\nx-obs-meta-a-long:last\n" + path + "?partNumber=2&uploadId=a+b="
	if got, err := StringToSign(r, r.URL.EscapedPath(), true); err != nil || got != want {
		t.Fatalf("got %q, %v, want %q", got, err, want)
	}
}

func TestSignedSubresources(t *testing.T) {
	for _, tc := range []struct {
		method, query string
		hasObject     bool
		want          string
		err           error
	}{
		{"GET", "prefix=dir&marker=a&versions", false, "/bucket?versions", nil},
		{"GET", "uploads&max-uploads=5", false, "/bucket?uploads", nil},
		{"POST", "uploads", true, "/bucket/key?uploads", nil},
		{"POST", "delete", true, "", ErrInvalidRequest},
		{"PUT", "uploadId=foo", true, "", ErrInvalidRequest},
		{"PUT", "modify", true, "", ErrNotImplemented},
		{"GET", "versionId=1&versionId=2", true, "", ErrInvalidQueryParams},
		{"GET", "versionId=x%26delete", true, "", ErrInvalidQueryParams},
		{"GET", "versionId=%xx", true, "", ErrInvalidQueryParams},
		{"PUT", "prefix=dir", true, "", ErrInvalidQueryParams},
	} {
		path := "/bucket"
		if tc.hasObject {
			path += "/key"
		}
		r := httptest.NewRequest(tc.method, path+"?"+tc.query, nil)
		if got, err := canonicalResource(r, path, tc.hasObject); got != tc.want || err != tc.err {
			t.Errorf("%s %s: got %q, %v, want %q, %v", tc.method, r.URL, got, err, tc.want, tc.err)
		}
	}
}

func TestRejectAmbiguousHeaders(t *testing.T) {
	for _, tc := range []struct {
		name   string
		values []string
		want   error
	}{
		{"X-Obs-Date", []string{""}, ErrMissingDateHeader},
		{"X-Obs-Security-Token", []string{"a", "b"}, ErrInvalidRequest},
		{"Authorization", []string{"a", "b"}, ErrInvalidRequest},
		{"X-Amz-Meta-Extra", []string{"unsigned"}, ErrInvalidRequest},
		{"X-Minio-Source", []string{"unsigned"}, ErrInvalidRequest},
	} {
		r := httptest.NewRequest(http.MethodGet, "/bucket/key", nil)
		r.Header[tc.name] = tc.values
		if _, err := StringToSign(r, r.URL.Path, true); err != tc.want {
			t.Errorf("%s: got %v, want %v", tc.name, err, tc.want)
		}
	}
}
