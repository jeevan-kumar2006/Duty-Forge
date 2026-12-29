#!/usr/bin/env bash
set -euo pipefail
# Generate self-signed TLS 1.3 cert for on-prem / demo nginx
CERT_DIR="$(dirname "$0")/certs"
mkdir -p "${CERT_DIR}"
openssl req -x509 -nodes -days 365 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 \
  -keyout "${CERT_DIR}/server.key" \
  -out "${CERT_DIR}/server.crt" \
  -subj "/C=IN/ST=Karnataka/L=Shivamogga/O=Shivamogga District Police/CN=dutyforge.local"
chmod 600 "${CERT_DIR}/server.key"
echo "Generated ${CERT_DIR}/server.crt and server.key"
