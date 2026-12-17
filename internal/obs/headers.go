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
	"errors"
	"net/http"
	"strings"
)

var (
	ErrInvalidCopySource   = errors.New("invalid OBS copy source")
	ErrInvalidStorageClass = errors.New("invalid OBS storage class")
)

// TranslateRequestHeaders maps authenticated OBS headers to S3 in place.
// Reject unsupported options instead of silently turning them into plain writes.
func TranslateRequestHeaders(h http.Header) error {
	for key, values := range h {
		name, ok := strings.CutPrefix(strings.ToLower(key), "x-obs-")
		if !ok {
			continue
		}
		if len(values) == 0 {
			return ErrInvalidRequest
		}
		switch name {
		case "date", "security-token", "metadata-directive",
			"copy-source-range", "copy-source-if-match", "copy-source-if-none-match",
			"copy-source-if-modified-since", "copy-source-if-unmodified-since":
		case "copy-source":
			if !strings.Contains(values[0], "/") && !strings.Contains(values[0], "%2F") {
				return ErrInvalidCopySource
			}
		case "storage-class":
			if values[0] != "STANDARD" {
				return ErrInvalidStorageClass
			}
		case "acl":
			if values[0] != "private" {
				return ErrNotImplemented
			}
		case "location":
			// The ListBuckets location hint is optional.
			delete(h, key)
			continue
		default:
			if !strings.HasPrefix(name, "meta-") {
				return ErrNotImplemented
			}
		}
		h[http.CanonicalHeaderKey("x-amz-"+name)] = values
		delete(h, key)
	}
	return nil
}

// TranslateResponseHeaders maps S3 response metadata to OBS in place.
func TranslateResponseHeaders(h http.Header) {
	for k, values := range h {
		if name, ok := strings.CutPrefix(strings.ToLower(k), "x-amz-"); ok {
			if name == "bucket-region" {
				name = "bucket-location"
			}
			h[http.CanonicalHeaderKey("x-obs-"+name)] = values
			delete(h, k)
		}
	}
}
