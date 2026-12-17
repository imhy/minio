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
	"context"
	"net/http"
	"strings"

	"github.com/minio/minio/internal/auth"
	xhttp "github.com/minio/minio/internal/http"
	"github.com/minio/minio/internal/logger"
	"github.com/minio/minio/internal/obs"
)

const obsAuthPrefix = "OBS "

// Only successful native authentication, before header translation and routing,
// can populate this key. Never infer an identity from a forwarded HTTP header.
type obsAuthKey struct{}

type obsIdentity struct {
	cred  auth.Credentials
	owner bool
}

func getOBSCredentials(r *http.Request) (auth.Credentials, bool, APIErrorCode) {
	id, ok := r.Context().Value(obsAuthKey{}).(*obsIdentity)
	if !ok || id == nil {
		return auth.Credentials{}, false, ErrAccessDenied
	}
	return id.cred, id.owner, ErrNone
}

// obsHandler runs only on servers with MINIO_OBS_COMPAT=on. The SDK asks
// about API versions with an unsigned HEAD before deciding how to sign.
func obsHandler(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if isOBSVersionProbe(r) {
			// A capability probe returns no bucket or object information.
			w.Header().Set("X-Obs-Api", "3.0")
			w.WriteHeader(http.StatusOK)
			return
		}
		if !strings.HasPrefix(r.Header.Get(xhttp.Authorization), obsAuthPrefix) {
			next.ServeHTTP(w, r)
			return
		}

		ow := &obsResponseWriter{ResponseWriter: w}
		id, code := authenticateOBS(r)
		if code == ErrNone {
			code = obsAPIErrorCode(obs.TranslateRequestHeaders(r.Header))
		}
		if code != ErrNone {
			w.Header().Set(xhttp.AmzRequestID, mustGetRequestID(UTCNow()))
			ctx := newContext(r, ow, "OBSAuthenticate")
			defer logger.AuditLog(ctx, ow, r, nil, "X-Obs-Security-Token", xhttp.AmzSecurityToken)
			writeErrorResponse(ctx, ow, errorCodes.ToAPIErr(code), r.URL)
			return
		}

		// Keep the signed Authorization header. MinIO checks request time,
		// IAM, bucket policy, and object permissions in the normal handlers.
		ctx := context.WithValue(r.Context(), obsAuthKey{}, id)
		next.ServeHTTP(ow, r.WithContext(ctx))
	})
}

func isOBSVersionProbe(r *http.Request) bool {
	if r.Method != http.MethodHead || (r.URL.RawQuery != "apiversion" && r.URL.RawQuery != "apiversion=") || r.Header.Get(xhttp.Authorization) != "" {
		return false
	}
	resource, err := getResource(r.URL.Path, getHost(r), globalDomainNames)
	bucket, object := path2BucketObject(resource)
	return err == nil && object == "" && !isMinioReservedBucket(bucket) && !isMinioMetaBucket(bucket)
}

// Resolve only the bucket using MinIO's domain settings. Cleaning the path
// would change signed object keys containing repeated slashes or escapes.
func obsStringToSign(r *http.Request) (string, APIErrorCode) {
	root, err := getResource("/", getHost(r), globalDomainNames)
	if err != nil {
		return "", ErrInvalidRequest
	}
	resource := strings.TrimSuffix(root, "/") + r.URL.EscapedPath()
	bucket, object := path2BucketObject(resource)
	if isMinioReservedBucket(bucket) || isMinioMetaBucket(bucket) {
		return "", ErrAllAccessDisabled
	}
	canonical, err := obs.StringToSign(r, resource, object != "")
	return canonical, obsAPIErrorCode(err)
}

func obsAPIErrorCode(err error) APIErrorCode {
	switch err {
	case nil:
		return ErrNone
	case obs.ErrInvalidRequest:
		return ErrInvalidRequest
	case obs.ErrInvalidQueryParams:
		return ErrInvalidQueryParams
	case obs.ErrMissingDateHeader:
		return ErrMissingDateHeader
	case obs.ErrNotImplemented:
		return ErrNotImplemented
	case obs.ErrInvalidCopySource:
		return ErrInvalidCopySource
	case obs.ErrInvalidStorageClass:
		return ErrInvalidStorageClass
	default:
		return ErrInternalError
	}
}

func authenticateOBS(r *http.Request) (*obsIdentity, APIErrorCode) {
	authorization, ok := strings.CutPrefix(r.Header.Get(xhttp.Authorization), obsAuthPrefix)
	key, sig, found := strings.Cut(authorization, ":")
	if !ok || !found || key == "" || sig == "" {
		return nil, ErrMissingFields
	}
	if isRequestPostPolicySignatureV4(r) {
		return nil, ErrInvalidRequest
	}
	if isHTTPHeaderSizeTooLarge(r.Header) {
		return nil, ErrMetadataTooLarge
	}
	toSign, code := obsStringToSign(r)
	if code != ErrNone {
		return nil, code
	}
	// checkKeyValid also validates MinIO session credentials. The original
	// x-obs-security-token participates in the MAC computed above.
	if token := r.Header.Get("X-Obs-Security-Token"); token != "" {
		r = r.Clone(r.Context())
		r.Header.Set(xhttp.AmzSecurityToken, token)
	}
	cred, owner, code := checkKeyValid(r, key)
	if code != ErrNone {
		return nil, code
	}
	if !compareSignatureV2(sig, calculateSignatureV2(toSign, cred.SecretKey)) {
		return nil, ErrSignatureDoesNotMatch
	}
	return &obsIdentity{cred: cred, owner: owner}, ErrNone
}

// Translate S3 response metadata before the first byte is sent. Neither large
// objects nor multipart responses need to be buffered.
type obsResponseWriter struct {
	http.ResponseWriter
	sent bool
}

func (w *obsResponseWriter) Unwrap() http.ResponseWriter { return w.ResponseWriter }

func (w *obsResponseWriter) translate() {
	if w.sent {
		return
	}
	w.sent = true
	obs.TranslateResponseHeaders(w.Header())
}

func (w *obsResponseWriter) WriteHeader(status int) {
	w.translate()
	w.ResponseWriter.WriteHeader(status)
}

func (w *obsResponseWriter) Write(p []byte) (int, error) {
	w.translate()
	return w.ResponseWriter.Write(p)
}

func (w *obsResponseWriter) Flush() {
	w.translate()
	xhttp.Flush(w.ResponseWriter)
}
