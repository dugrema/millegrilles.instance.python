#!/bin/bash
# Change password of an encrypted PEM private key
# =================================================
# Decrypts the PEM with the old password and re-encrypts with a new one.
# Works with any openssl-supported private key format (X448, ML-KEM, Ed25519, X25519, etc.).
#
# This script is designed for use on an offline laptop where backup keys
# and the CA master key are managed. The same password can be used across
# all keys to simplify restoration while reducing the number of passwords
# that need to be remembered.
#
# Usage:
#   Interactive (recommended — no password on command line):
#     $(basename "$0") <encrypted_private_key.pem>
#
#   Direct mode (for scripting — passwords via env vars):
#     MG_OLD_PASSWORD=<old> MG_NEW_PASSWORD=<new> $(basename "$0") <encrypted_private_key.pem>
#
#   Note: Avoid passing passwords on the command line (they appear in process lists).
#
# Requirements: openssl (any version with pem/pkey support)

set -euo pipefail

if [ $# -ne 1 ]; then
    echo "Usage: $(basename "$0") <encrypted_private_key.pem>" >&2
    echo "" >&2
    echo "  Interactive mode (default): prompts for old and new passwords." >&2
    echo "  Direct mode: set MG_OLD_PASSWORD and MG_NEW_PASSWORD environment variables." >&2
    exit 1
fi

pem_file="$1"

if [ ! -f "$pem_file" ]; then
    echo "Error: File not found: $pem_file" >&2
    exit 1
fi

# --- Determine password mode ---
if [ -n "${MG_OLD_PASSWORD:-}" ] && [ -n "${MG_NEW_PASSWORD:-}" ]; then
    # Direct mode: passwords from environment
    old_password="$MG_OLD_PASSWORD"
    new_password="$MG_NEW_PASSWORD"
elif [ -n "${MG_OLD_PASSWORD:-}" ] || [ -n "${MG_NEW_PASSWORD:-}" ]; then
    echo "Error: Set both MG_OLD_PASSWORD and MG_NEW_PASSWORD for direct mode." >&2
    exit 1
else
    # Interactive mode: prompt for both
    echo "Enter old password: " >&2
    read -rs old_password
    printf '\n' >&2
    echo "Enter new password: " >&2
    read -rs new_password
    printf '\n' >&2
    echo "Re-enter new password: " >&2
    read -rs new_password_confirm
    printf '\n' >&2
    if [ "$new_password" != "$new_password_confirm" ]; then
        echo "Error: New passwords do not match." >&2
        exit 1
    fi
fi

# --- Try to decrypt and re-encrypt ---
temp_file=$(mktemp)
trap 'rm -f "$temp_file"' EXIT

# Decrypt with old password, re-encrypt with new password (AES-256-CBC)
if openssl pkey -in "$pem_file" \
       -passin "pass:${old_password}" \
       -out "$temp_file" \
       -aes-256-cbc \
       -passout "pass:${new_password}" 2>/dev/null; then
    mv "$temp_file" "$pem_file"
    trap - EXIT
    echo "Password changed successfully: $pem_file"
else
    echo "Error: Could not decrypt the PEM file. Check the old password." >&2
    rm -f "$temp_file"
    exit 1
fi
