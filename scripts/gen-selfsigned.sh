#!/usr/bin/env bash
# 生成自签 TLS 证书（仅用于校内测试 / 演示环境；生产使用 Let's Encrypt 或校内 CA）
set -euo pipefail
CERT_DIR="${1:-$(dirname "$0")/../deploy/compose/nginx/certs}"
mkdir -p "$CERT_DIR"
DAYS="${CERT_DAYS:-365}"
openssl req -x509 -nodes -newkey rsa:2048 -days "$DAYS" \
  -keyout "${CERT_DIR}/privkey.pem" \
  -out "${CERT_DIR}/fullchain.pem" \
  -subj "/C=CN/ST=Fujian/L=Fuzhou/O=AI_EDU/CN=localhost" \
  -addext "subjectAltName=DNS:localhost,DNS:ai-edu.local,DNS:git.class2301.edu.cn,IP:127.0.0.1"
chmod 600 "${CERT_DIR}/privkey.pem"
echo "self-signed cert written to ${CERT_DIR} (valid ${DAYS} days)"
