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

// Package obs implements Huawei OBS request signing rules and header translation.
package obs

import (
	"errors"
	"net/http"
	"net/url"
	"sort"
	"strings"

	xhttp "github.com/minio/minio/internal/http"
)

var (
	ErrInvalidRequest     = errors.New("invalid OBS request")
	ErrInvalidQueryParams = errors.New("invalid OBS query parameters")
	ErrMissingDateHeader  = errors.New("empty OBS date header")
	ErrNotImplemented     = errors.New("unsupported OBS operation")
)

// canonicalResource validates the operation before it reaches an S3 handler.
func canonicalResource(r *http.Request, resource string, hasObject bool) (string, error) {
	q, err := url.ParseQuery(r.URL.RawQuery)
	if err != nil {
		return "", ErrInvalidQueryParams
	}
	var signed []string
	for k, values := range q {
		if len(values) != 1 {
			return "", ErrInvalidQueryParams
		}
		switch k {
		case "prefix", "marker", "delimiter", "max-keys", "encoding-type",
			"key-marker", "version-id-marker", "upload-id-marker", "max-uploads",
			"max-parts", "part-number-marker", "list-type", "continuation-token", "start-after":
			// Pagination and list filters are outside the OBS signature.
			if r.Method != http.MethodGet {
				return "", ErrInvalidQueryParams
			}
			continue
		case "delete":
			if r.Method != http.MethodPost || hasObject {
				return "", ErrInvalidRequest
			}
		case "location", "versions":
			if r.Method != http.MethodGet || hasObject {
				return "", ErrInvalidRequest
			}
		case "uploads":
			initiate := r.Method == http.MethodPost && hasObject
			list := r.Method == http.MethodGet && !hasObject
			if !initiate && !list {
				return "", ErrInvalidRequest
			}
		case "uploadId":
			if !hasObject || values[0] == "" || (r.Method == http.MethodPut && !q.Has("partNumber")) {
				return "", ErrInvalidRequest
			}
		case "partNumber":
			upload := r.Method == http.MethodPut && q.Has("uploadId")
			if !hasObject || values[0] == "" || (!upload && r.Method != http.MethodGet && r.Method != http.MethodHead) {
				return "", ErrInvalidRequest
			}
		case "versionId":
			if !hasObject || values[0] == "" || r.Method == http.MethodPut {
				return "", ErrInvalidRequest
			}
		case "tagging":
		case "response-cache-control", "response-content-disposition", "response-content-encoding",
			"response-content-language", "response-content-type", "response-expires":
			if r.Method != http.MethodGet {
				return "", ErrInvalidRequest
			}
		default:
			// In particular, never turn an unsupported OBS subresource PUT
			// (e.g. ?modify) into an ordinary object overwrite.
			return "", ErrNotImplemented
		}
		signed = append(signed, k)
	}
	sort.Strings(signed)
	for i, k := range signed {
		if v := q.Get(k); v != "" {
			if strings.Contains(v, "&") {
				return "", ErrInvalidQueryParams
			}
			signed[i] += "=" + v
		}
	}
	if len(signed) > 0 {
		resource += "?" + strings.Join(signed, "&")
	}
	return resource, nil
}

// StringToSign builds the OBS input to the Signature V2 MAC. Pass the original
// escaped path including the bucket, and indicate whether it addresses an object.
// See https://support.huaweicloud.com/intl/en-us/api-obs/obs_04_0010.html
func StringToSign(r *http.Request, resource string, hasObject bool) (string, error) {
	resource, err := canonicalResource(r, resource, hasObject)
	if err != nil {
		return "", err
	}
	date := r.Header.Get(xhttp.Date)
	var headers []string
	for name, values := range r.Header {
		k := strings.ToLower(name)
		switch {
		case strings.HasPrefix(k, "x-amz-"), strings.HasPrefix(k, "x-minio-"):
			// These would affect S3 processing without being signed by OBS.
			return "", ErrInvalidRequest
		case strings.HasPrefix(k, "x-obs-"):
			if len(values) != 1 && !strings.HasPrefix(k, "x-obs-meta-") {
				return "", ErrInvalidRequest
			}
			if k == "x-obs-date" {
				if r.Header.Get(k) == "" {
					return "", ErrMissingDateHeader
				}
				date = ""
			}
			headers = append(headers, k)
		case k == "date", k == "content-type", k == "content-md5", k == "authorization":
			if len(values) != 1 {
				return "", ErrInvalidRequest
			}
		}
	}
	sort.Strings(headers)
	for i, k := range headers {
		headers[i] = k + ":" + strings.Join(r.Header.Values(k), ",")
	}
	parts := []string{r.Method, r.Header.Get(xhttp.ContentMD5), r.Header.Get(xhttp.ContentType), date}
	parts = append(parts, headers...)
	return strings.Join(append(parts, resource), "\n"), nil
}
