#!/bin/env bash

# Restore MaitreDesCles (KeyMaster) from backup files (docker compose).
#
# Restoration material (looked up under ${MILLEGRILLES_ROOT}/var/backup/domains/,
# which the docker volume maps to /var/opt/millegrilles/archives inside the container):
#   - System backup private keys: backup_key_x448_private.pem + backup_key_mlkem1024_private.pem
#     (auto-copied from ${MILLEGRILLES_ROOT}/secrets/ when missing) -> V2 restore path (D-022)
#   - ca.pem (CA master key): placed manually -> legacy V1 decryption path
# At least one material is required.
#
# All keys share the same password, recorded in the 'CA / Backup Password:' line
# of ${MILLEGRILLES_ROOT}/ca.pem (extracted here, never printed).

SERVICE_NAME=maitredescles
EXEC_NAME=millegrilles_maitredescles
CA_PATH=/var/opt/millegrilles/archives/ca.pem
BACKUP_X448_PATH=/var/opt/millegrilles/archives/backup_key_x448_private.pem
BACKUP_MLKEM_PATH=/var/opt/millegrilles/archives/backup_key_mlkem1024_private.pem

export RUST_LOG="error,${EXEC_NAME}=info,millegrilles_common_rust::v3::impls::backup_service=info,millegrilles_common_rust::v3::impls::backup_restorer=info,lapin::channels=off"

NORESUME=

usage() {
    echo "Usage: $0 [--noresume]"
    echo "  --noresume            Truncates all data tables and restores from scratch"
    exit 1
}

# Parse arguments
while [[ "$#" -gt 0 ]]; do
    case $1 in
        --noresume) NORESUME="--noresume" ;;
        --help) usage ;;
    esac
    shift
done

if [ -z "$MILLEGRILLES_ROOT" ]; then
  echo "The environment has to be activated (MILLEGRILLES_ROOT is empty)"
  exit 1
fi

DOMAIN_BACKUP_DIR="${MILLEGRILLES_ROOT}/var/backup/domains"

# Auto-provision the system backup private keys into the docker volume
for KEY_FILE in backup_key_x448_private.pem backup_key_mlkem1024_private.pem; do
    if [ ! -f "${DOMAIN_BACKUP_DIR}/${KEY_FILE}" ] && [ -f "${MILLEGRILLES_ROOT}/secrets/${KEY_FILE}" ]; then
        cp "${MILLEGRILLES_ROOT}/secrets/${KEY_FILE}" "${DOMAIN_BACKUP_DIR}/${KEY_FILE}"
        echo "Copied ${KEY_FILE} from secrets/ to var/backup/domains/ (docker volume)"
    fi
done

CA_KEY_PATH="${DOMAIN_BACKUP_DIR}/ca.pem"
X448_KEY_PATH="${DOMAIN_BACKUP_DIR}/backup_key_x448_private.pem"
MLKEM_KEY_PATH="${DOMAIN_BACKUP_DIR}/backup_key_mlkem1024_private.pem"

HAS_CA=0
HAS_BACKUP_KEYS=0
[ -f "$CA_KEY_PATH" ] && HAS_CA=1
[ -f "$X448_KEY_PATH" ] && [ -f "$MLKEM_KEY_PATH" ] && HAS_BACKUP_KEYS=1

if [ "$HAS_CA" -eq 0 ] && [ "$HAS_BACKUP_KEYS" -eq 0 ]; then
    echo "No restoration material found under ${DOMAIN_BACKUP_DIR}:"
    echo "  - place the backup private keys (backup_key_x448_private.pem, backup_key_mlkem1024_private.pem) there,"
    echo "  - or place the CA master key ca.pem there."
    exit 1
fi

# Single shared password (CA + backup keys), from the ca.pem comment block
MG_PASSWORD=""
if [ -f "${MILLEGRILLES_ROOT}/ca.pem" ]; then
    MG_PASSWORD=$(grep -i "Backup Password" "${MILLEGRILLES_ROOT}/ca.pem" | head -n 1 | sed -E 's/.*Password:[[:space:]]*//')
fi
# Note: the password in DEV is available from ca.pem - this is a shortcut, not mandatory
#if [ -z "$MG_PASSWORD" ]; then
#    echo "Password not found: expected a 'CA / Backup Password:' line in ${MILLEGRILLES_ROOT}/ca.pem"
#    exit 1
#fi

# Build the restore command and the number of interactive password prompts
# (prompt order in the binary: master key, then X448, then ML-KEM)
RESTORE_ARGS="--restore ${NORESUME}"
PROMPTS=0
if [ "$HAS_CA" -eq 1 ]; then
    RESTORE_ARGS="${RESTORE_ARGS} --capath ${CA_PATH}"
    PROMPTS=$((PROMPTS + 1))
fi
if [ "$HAS_BACKUP_KEYS" -eq 1 ]; then
    RESTORE_ARGS="${RESTORE_ARGS} --backup-x448-path ${BACKUP_X448_PATH} --backup-mlkem-path ${BACKUP_MLKEM_PATH}"
    PROMPTS=$((PROMPTS + 2))
fi

APP_YAML="${MILLEGRILLES_ROOT}/etc/compose/applications.yml"

docker compose -f "$APP_YAML" down $SERVICE_NAME

if [ -n "$MG_PASSWORD" ]; then
  # DEV mode, the password was saved in the ca.pem file (HIGHLY INSECURE - DO NOT USE IN PROD)
  # 'script' provides a pty so the binary's rpassword prompts work; passwords are piped in.
  { for _ in $(seq "$PROMPTS"); do echo "$MG_PASSWORD"; done; } | \
      script -qec "docker compose -f $APP_YAML run -e RUST_LOG --rm $SERVICE_NAME ./${EXEC_NAME} ${RESTORE_ARGS}" /dev/null
else
  docker compose -f "$APP_YAML" run -e RUST_LOG --rm $SERVICE_NAME ./${EXEC_NAME} ${RESTORE_ARGS}
fi
RESTORE_STATUS=$?
docker compose -f "$APP_YAML" up -d --remove-orphans $SERVICE_NAME

if [ "$RESTORE_STATUS" -ne 0 ]; then
    echo "Restore failed (exit ${RESTORE_STATUS})"
    exit "$RESTORE_STATUS"
fi
echo "Restore completed"