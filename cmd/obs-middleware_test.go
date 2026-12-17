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

package cmd

import (
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func TestOBSSignatureVector(t *testing.T) {
	// Generated independently with the OBS Python SDK 3.26.6. In particular
	// the names must be sorted before appending ':' and the header values.
	old := globalDomainNames
	globalDomainNames = []string{"obs.test"}
	t.Cleanup(func() { globalDomainNames = old })
	for _, base := range []string{"http://obs.test:9000/bucket", "http://bucket.obs.test:9000"} {
		r := httptest.NewRequest(http.MethodPut, base+"/a//cat%20%2B%E7%8C%AB?uploadId=a%2Bb%3D%3D&partNumber=1", nil)
		r.Header.Set("Content-Type", "text/plain")
		r.Header.Set("X-Obs-Date", "Tue, 01 Jul 2025 15:02:01 GMT")
		r.Header.Set("Date", "ignored when x-obs-date is specified")
		r.Header.Set("X-Obs-Meta-A-Long", "second")
		r.Header.Set("X-Obs-Meta-A", "first")
		canonical, code := obsStringToSign(r)
		if code != ErrNone || calculateSignatureV2(canonical, "example-secret") != "9OEPbeWIow5uaVP055opPTExK7U=" {
			t.Fatalf("%s: incorrect signature for %q (error %v)", base, canonical, code)
		}
	}
}

func TestOBSNegotiation(t *testing.T) {
	old := globalDomainNames
	globalDomainNames = []string{"obs.test"}
	t.Cleanup(func() { globalDomainNames = old })
	next := obsHandler(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusForbidden)
	}))
	for _, tc := range []struct {
		method, target string
		probe          bool
	}{
		{"HEAD", "http://obs.test/?apiversion", true},
		{"HEAD", "http://bucket.obs.test/?apiversion=", true},
		{"HEAD", "http://obs.test/bucket?apiversion", true},
		{"HEAD", "http://bucket.obs.test/file?apiversion", false},
		{"HEAD", "http://obs.test/bucket/object?apiversion", false},
		{"HEAD", "http://obs.test/bucket?apiversion&other=1", false},
		{"HEAD", "http://obs.test/minio?apiversion", false},
		{"GET", "http://obs.test/bucket?apiversion", false},
	} {
		w := httptest.NewRecorder()
		next.ServeHTTP(w, httptest.NewRequest(tc.method, tc.target, nil))
		if (w.Code == http.StatusOK) != tc.probe || (w.Header().Get("X-Obs-Api") == "3.0") != tc.probe {
			t.Errorf("%s %s: unexpected response %d %v", tc.method, tc.target, w.Code, w.Header())
		}
	}
}

func TestOBSRejectUnsupportedOperations(t *testing.T) {
	for _, tc := range []struct {
		method, target string
	}{
		{"PUT", "/bucket/key?modify&position=1"},
		{"PUT", "/bucket/key?uploadId=missingpart"},
		{"PUT", "/bucket/key?partNumber=2"},
		{"DELETE", "/bucket/key?partNumber=2"},
		{"DELETE", "/bucket/key?versionId="},
		{"GET", "/minio/admin/v3/info"},
		{"GET", "/bucket/key?versionId=v1&versionId=v2"},
		{"GET", "/bucket/key?AWSAccessKeyId=other"},
	} {
		r := httptest.NewRequest(tc.method, tc.target, nil)
		if _, code := obsStringToSign(r); code == ErrNone {
			t.Errorf("%s %s should not reach an S3 handler", tc.method, tc.target)
		}
	}
}

func TestOBSAuthentication(t *testing.T) {
	// Sign the original path and metadata, then exercise the actual date and
	// authentication middleware. Tampering must never dispatch the object API.
	sign := func(date time.Time) *http.Request {
		r := httptest.NewRequest(http.MethodPut, "/bucket/key", nil)
		r.Header.Set("Date", date.UTC().Format(http.TimeFormat))
		r.Header.Set("X-Obs-Meta-Name", "original")
		signature := calculateSignatureV2("PUT\n\n\n"+r.Header.Get("Date")+"\nx-obs-meta-name:original\n/bucket/key", globalActiveCred.SecretKey)
		r.Header.Set("Authorization", "OBS "+globalActiveCred.AccessKey+":"+signature)
		return r
	}
	handler := obsHandler(setAuthMiddleware(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		cred, owner, code := getOBSCredentials(r)
		if code != ErrNone || !owner || cred.AccessKey != globalActiveCred.AccessKey || getRequestAuthType(r) != authTypeSignedOBS {
			t.Fatal("unexpected authenticated identity")
		}
		if r.Header.Get("X-Amz-Meta-Name") != "original" || r.Header.Get("X-Obs-Meta-Name") != "" {
			t.Fatal("metadata translation failed")
		}
		w.Header().Set("X-Amz-Meta-Name", "hello")
		w.Header().Set("X-Amz-Request-Id", "id")
		w.WriteHeader(http.StatusCreated)
	})))
	r := sign(UTCNow())
	if getRequestAuthType(r) != authTypeUnknown {
		t.Fatal("recognised an unverified OBS header")
	}
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, r)
	if w.Code != http.StatusCreated || w.Header().Get("X-Obs-Meta-Name") != "hello" || w.Header().Get("X-Obs-Request-Id") != "id" {
		t.Fatalf("unexpected result: %d %v %s", w.Code, w.Header(), w.Body)
	}
	for name, change := range map[string]func(*http.Request){
		"metadata":             func(r *http.Request) { r.Header.Set("X-Obs-Meta-Name", "modified") },
		"key":                  func(r *http.Request) { r.URL.Path = "/bucket/other" },
		"method":               func(r *http.Request) { r.Method = http.MethodDelete },
		"multiple auth":        func(r *http.Request) { r.Header.Add("Authorization", "AWS other:invalid") },
		"unsigned copy":        func(r *http.Request) { r.Header.Set("X-Amz-Copy-Source", "/bucket/another") },
		"unsigned metadata":    func(r *http.Request) { r.Header.Set("X-Amz-Meta-Extra", "x") },
		"unsigned date":        func(r *http.Request) { r.Header.Set("X-Amz-Date", UTCNow().Format(http.TimeFormat)) },
		"unknown resource":     func(r *http.Request) { r.URL.RawQuery = "modify" },
		"duplicate query":      func(r *http.Request) { r.URL.RawQuery = "uploadId=a&uploadId=b" },
		"mixed authentication": func(r *http.Request) { r.URL.RawQuery = "AWSAccessKeyId=other" },
		"malformed signature":  func(r *http.Request) { r.Header.Set("Authorization", "OBS invalid") },
		"expired":              func(r *http.Request) { *r = *sign(UTCNow().Add(-time.Hour)) },
	} {
		t.Run(name, func(t *testing.T) {
			request := sign(UTCNow())
			change(request)
			resp := httptest.NewRecorder()
			handler.ServeHTTP(resp, request)
			if resp.Code < 400 || resp.Code >= 500 && resp.Code != http.StatusNotImplemented {
				t.Fatalf("expected rejection, got %d: %s", resp.Code, resp.Body)
			}
		})
	}
}
