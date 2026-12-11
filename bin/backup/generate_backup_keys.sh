#!/bin/bash
# Generate dual encrypted keypair for Backup Service hybrid KEM encryption
# ========================================================================
# Produces two pairs of PEM files:
#   <prefix>_x448_private.pem       — X448 private key (encrypted, password-protected)
#   <prefix>_x448.pem               — X448 public key (extracted, unencrypted)
#   <prefix>_mlkem1024_private.pem  — ML-KEM-1024 private key (encrypted, password-protected)
#   <prefix>_mlkem1024.pem          — ML-KEM-1024 public key (extracted, unencrypted)
#
# Both private keys are encrypted with the same randomly generated password,
# printed to stdout as a single line. The caller must capture this password —
# it cannot be recovered later.
#
# After generation:
#   - Keep encrypted *_private.pem files in offline storage
#   - Keep *_pem (public key) files in the online secrets folder
#   - Store the password in a separate secure location (password manager, HSM, etc.)
#
# Usage: generate_key.sh <prefix>
# Example: generate_key.sh /etc/millegrilles/backup_key
#   → /etc/millegrilles/backup_key_x448_private.pem
#   → /etc/millegrilles/backup_key_x448.pem
#   → /etc/millegrilles/backup_key_mlkem1024_private.pem
#   → /etc/millegrilles/backup_key_mlkem1024.pem
#
# Requires: OpenSSL 3.5+ (X448 + ML-KEM-1024 support)

set -eo pipefail

if [ $# -lt 1 ] || [ $# -gt 2 ]; then
    echo "Usage: $(basename "$0") <key_file_prefix>" >&2
    echo "  Produces: <prefix>_x448.pem  +  <prefix>_mlkem1024.pem" >&2
    exit 1
fi

prefix="$1"
x448_priv="${prefix}_x448_private.pem"
x448_pub="${prefix}_x448.pem"
mlkem_priv="${prefix}_mlkem1024_private.pem"
mlkem_pub="${prefix}_mlkem1024.pem"

if [ $# -gt 1 ]; then
  password="$2"
elif [ -n "$password" ]; then
  echo "Reusing password from env"
else
  # --- Generate random password (48 bytes, base64url for safe handling) ---
  password=$(openssl rand -base64 32 | tr -d '/+=' | head -c 48)
fi

# --- Validate OpenSSL supports both algorithms ---
if ! openssl genpkey -algorithm X448 -out /dev/null 2>/dev/null; then
    echo "Error: OpenSSL does not support X448. Need OpenSSL 3.0+." >&2
    exit 1
fi

if ! openssl genpkey -algorithm ML-KEM-1024 -out /dev/null 2>/dev/null; then
    echo "Error: OpenSSL does not support ML-KEM-1024. Need OpenSSL 3.5+." >&2
    exit 1
fi


# --- Generate and encrypt X448 private key ---
if ! openssl genpkey -algorithm X448 -out "$x448_priv" -aes-256-cbc -pass "pass:${password}" 2>/dev/null; then
    echo "Error: Failed to generate X448 private key." >&2
    rm -f "$x448_priv" "$mlkem_priv"
    exit 1
fi

# --- Generate and encrypt ML-KEM-1024 private key ---
if ! openssl genpkey -algorithm ML-KEM-1024 -out "$mlkem_priv" -aes-256-cbc -pass "pass:${password}" 2>/dev/null; then
    echo "Error: Failed to generate ML-KEM-1024 private key." >&2
    rm -f "$x448_priv" "$mlkem_priv"
    exit 1
fi

# --- Extract public keys from encrypted private keys ---
if ! openssl pkey -in "$x448_priv" -passin "pass:${password}" -pubout -out "$x448_pub" 2>/dev/null; then
    echo "Error: Failed to extract X448 public key." >&2
    rm -f "$x448_priv" "$mlkem_priv" "$x448_pub" "$mlkem_pub"
    exit 1
fi

if ! openssl pkey -in "$mlkem_priv" -passin "pass:${password}" -pubout -out "$mlkem_pub" 2>/dev/null; then
    echo "Error: Failed to extract ML-KEM-1024 public key." >&2
    rm -f "$x448_priv" "$mlkem_priv" "$x448_pub" "$mlkem_pub"
    exit 1
fi

# --- Output password (single line — reused for both PEM files) ---
printf '%s\n' "$password"
