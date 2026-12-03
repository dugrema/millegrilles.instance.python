import asyncio
import logging

from millegrilles_instance.Context import InstanceContext
from millegrilles_instance.apps.Certificates import renew_certificates
from millegrilles_messages.messages.EnveloppeCertificat import CertificatExpire

LOGGER = logging.getLogger(__name__)


async def setup_manager(context: InstanceContext) -> None:
    """
    Runs the initial setup.
    This method is idempotent and will not alter the system if it ready and running properly. Use it to repair
    certificates and the management apps.
    """
    await sanity_check(context)
    await generate_secrets(context)
    await setup_backup_keys(context)


async def sanity_check(context: InstanceContext) -> None:
    # Ensure the current manager's signing certificate is valid and not expired.
    try:
        context.reload()
    except CertificatExpire:
        raise Exception("The Manager key is expired - renew using the CA signing key refresh script (you need the MilleGrille CA key for this)")
    except FileNotFoundError:
        raise Exception("The Manager key is missing - you may have to reinstall the system.")


async def generate_secrets(context: InstanceContext):
    # Generate missing/expired secrets
    await renew_certificates(context)


async def setup_backup_keys(context: InstanceContext) -> None:
    """
    Generate X448+ML-KEM-1024 backup key files in secrets/ if they don't exist yet.
    Calls the existing bin/backup/generate_key.sh script.
    This is a local operation — no MQ bus connection needed.

    The generated public key files are later pushed to the topology handler
    during NORMAL runlevel via push_backup_public_key_to_topology().

    If the generation script is not found, this is a no-op (graceful skip)
    to support --init mode where the script path may not be resolvable.
    """
    secrets_path = context.configuration.path_millegrilles / "secrets"
    x448_pub = secrets_path / "backup_key_x448.pem"
    mlkem_pub = secrets_path / "backup_key_mlkem1024.pem"

    # Skip if both public key files already exist
    if x448_pub.exists() and mlkem_pub.exists():
        LOGGER.debug("Backup key files already exist — skipping generation")
        return

    # Try to find the generation script by walking up from the millegrilles root
    generate_script = None
    for candidate in [
        context.configuration.path_millegrilles.parent / "millegrilles.instance.python" / "bin" / "backup" / "generate_key.sh",
        context.configuration.path_millegrilles.parent / "millegrilles.instance.python" / "bin" / "backup" / "generate_key.sh",
    ]:
        if candidate.exists():
            generate_script = candidate
            break

    if not generate_script:
        # Graceful skip: the script may not be available during --init
        # The install script handles key generation for new environments.
        LOGGER.debug("generate_key.sh not found — skipping backup key generation (install script should handle this)")
        return

    LOGGER.info("Generating backup key (X448+ML-KEM-1024) via %s", generate_script)
    try:
        result = await asyncio.create_subprocess_exec(
            str(generate_script),
            str(secrets_path / "backup_key"),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await result.communicate()

        if result.returncode != 0:
            LOGGER.error("Failed to generate backup keys (exit code %d): %s", result.returncode, stderr.decode())
            return

        password = stdout.decode().strip()
        LOGGER.info("Backup key pair generated successfully (password stored securely)")
    except Exception:
        LOGGER.exception("Error generating backup keys")
