#!/bin/bash
# Generate dual encrypted keypair for Backup Service hybrid KEM encryption
# ========================================================================
# Produces two PEM files:
#   <prefix>_x448.pem       — X448 private key (classical KEM, 56B pubkey)
#   <prefix>_mlkem1024.pem  — ML-KEM-1024 private key (PQ KEM, 1568B pubkey)
#
# Both are encrypted with the same randomly generated password, printed to stdout
# as a single line. The caller must capture this password — it cannot be recovered later.
#
# Usage: generate_key.sh <prefix>
# Example: generate_key.sh /etc/millegrilles/backup_key
#   → /etc/millegrilles/backup_key_x448.pem
#   → /etc/millegrilles/backup_key_mlkem1024.pem
#
# Requires: OpenSSL 3.5+ (X448 + ML-KEM-1024 support)

set -euo pipefail

if [ $# -ne 1 ]; then
    echo "Usage: $(basename "$0") <key_file_prefix>" >&2
    echo "  Produces: <prefix>_x448.pem  +  <prefix>_mlkem1024.pem" >&2
    exit 1
fi

prefix="$1"
x448_file="${prefix}_x448.pem"
mlkem_file="${prefix}_mlkem1024.pem"

# --- Validate OpenSSL supports both algorithms ---
if ! openssl genpkey -algorithm X448 -out /dev/null 2>/dev/null; then
    echo "Error: OpenSSL does not support X448. Need OpenSSL 3.0+." >&2
    exit 1
fi

if ! openssl genpkey -algorithm ML-KEM-1024 -out /dev/null 2>/dev/null; then
    echo "Error: OpenSSL does not support ML-KEM-1024. Need OpenSSL 3.5+." >&2
    exit 1
fi

# --- Generate random password (48 bytes, base64url for safe handling) ---
password=$(openssl rand -base64 32 | tr -d '/+=' | head -c 48)

# --- Generate and encrypt X448 private key ---
if ! openssl genpkey -algorithm X448 -out "$x448_file" -aes-256-cbc -pass "pass:${password}" 2>/dev/null; then
    echo "Error: Failed to generate X448 private key." >&2
    rm -f "$x448_file" "$mlkem_file"
    exit 1
fi

# --- Generate and encrypt ML-KEM-1024 private key ---
if ! openssl genpkey -algorithm ML-KEM-1024 -out "$mlkem_file" -aes-256-cbc -pass "pass:${password}" 2>/dev/null; then
    echo "Error: Failed to generate ML-KEM-1024 private key." >&2
    rm -f "$x448_file" "$mlkem_file"
    exit 1
fi

# --- Output password (single line — reused for both PEM files) ---
printf '%s\n' "$password"
