#!/usr/bin/env python3
import json
import os
import pathlib
import sys
import argparse
from datetime import timedelta

from cryptography.x509 import CertificateSigningRequestBuilder

from millegrilles_messages.certificats.Generes import CleCsrGenere, TypeGenere, ajouter_exchanges, ajouter_roles
from millegrilles_messages.messages.CleCertificat import CleCertificat
from millegrilles_messages.messages import Constantes
from cryptography.x509.base import CertificateBuilder

from millegrilles_messages.messages.EnveloppeCertificat import EnveloppeCertificat


def load_dotenv(file: os.PathLike):
    with open(file) as f:
        config = {
            k.strip(): v.strip().strip('"')
            for line in f
            if line.strip() and not line.startswith("#")
            for k, v in [line.strip().split("=", 1)]
        }
    return config


def main():
    parser = argparse.ArgumentParser(description="Generate a node certificate using MilleGrilles library.")
    parser.add_argument("--millegrilles-root", required=False, help="MILLEGRILLES_ROOT directory")

    args = parser.parse_args()

    if args.millegrilles_root:
        millegrilles_root = pathlib.Path(args.millegrilles_root)
    else:
        millegrilles_root = pathlib.Path(os.environ["MILLEGRILLES_ROOT"])

    # Load parameters from config.env
    config_path = pathlib.Path(millegrilles_root) / "config.env"
    config = load_dotenv(config_path)

    instance_id = config['INSTANCE_ID']
    idmg = config['IDMG']

    # 1. Generate and print the CSR, wait for Certificate PEM
    csr_genere = CleCsrGenere.build(cn=instance_id, idmg=idmg, type_genere=TypeGenere.ED25519, generer_x25519=True)

    print(f"Use this CSR to generate the node manager certificate\n{csr_genere.get_pem_csr()}\nPaste the new certificate here, press CTRL+D on a new line (ENTER) to submit.")

    pem_certificate = sys.stdin.read()
    if not pem_certificate:
        print("Error: No certificate provided.")
        sys.exit(1)

    # 2. Parse and verify
    cert = EnveloppeCertificat.from_pem(pem_certificate)
    if cert.idmg != idmg:
        print("Error: Invalid certificate IDMG.")
        sys.exit(1)
    if cert.subject_common_name != instance_id:
        print("Error: Invalid instance id.")
        sys.exit(1)

    # 3. Save the result
    node_pem_path = os.path.join(millegrilles_root, "secrets/manager.pem")
    os.makedirs(os.path.dirname(node_pem_path), exist_ok=True)

    with open(node_pem_path, 'w') as f:
        f.write(csr_genere.get_pem_cle())
        f.write("\n".join(cert.chaine_pem()))
        f.write("\n")

    # 4. Save the independent X25519 encryption key (loaded by manager as manager.xkey.pem)
    xkey_pem_path = os.path.join(millegrilles_root, "secrets/manager.xkey.pem")
    x25519_pem = csr_genere.get_pem_cle_x25519()
    if x25519_pem is not None:
        with open(xkey_pem_path, 'w') as f:
            f.write(x25519_pem)
        if cert.get_x25519_public_key_from_cert() is None:
            print("[WARN] The signed certificate does not contain the X25519 encryption key extension. "
                  "v2 encryption will not be available for this node.")
        print(f"[OK] X25519 encryption key written to {xkey_pem_path}")

    print(f"[OK] Node certificate and key written to {node_pem_path}")

if __name__ == "__main__":
    main()
