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
    parser.add_argument("--cle-algo", required=False, default=None,
                        help="Algorithme de la cle de chiffrage X-Key (x25519|x448|secp384r1|secp521r1) — defaut: MG_CLE_ALGO_CLASSIQUE de config.env ou x25519")

    args = parser.parse_args()

    if args.millegrilles_root:
        millegrilles_root = pathlib.Path(args.millegrilles_root)
    else:
        millegrilles_root = pathlib.Path(os.environ["MILLEGRILLES_ROOT"])

    # Load parameters from config.env
    config_path = pathlib.Path(millegrilles_root) / "config.env"
    config = load_dotenv(config_path)

    cle_algo = args.cle_algo or config.get('MG_CLE_ALGO_CLASSIQUE') or os.environ.get('MG_CLE_ALGO_CLASSIQUE') or 'x25519'

    from millegrilles_messages.messages.cle_entree import ALGORITHMES_CLASSIQUES
    if cle_algo not in ALGORITHMES_CLASSIQUES:
        print(f"[ERROR] Algo de chiffrage inconnu: {cle_algo} — valeurs: {', '.join(ALGORITHMES_CLASSIQUES)}")
        sys.exit(1)

    instance_id = config['INSTANCE_ID']
    idmg = config['IDMG']

    # 1. Generate and print the CSR, wait for Certificate PEM
    csr_genere = CleCsrGenere.build(cn=instance_id, idmg=idmg, type_genere=TypeGenere.ED25519, algo_classique=cle_algo)
    print(f"[INFO] Encryption key algorithm: {cle_algo}")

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

    # 4. Save the independent encryption key (loaded by manager as manager.xkey.pem)
    xkey_pem_path = os.path.join(millegrilles_root, "secrets/manager.xkey.pem")
    xkey_pem = csr_genere.get_pem_cle_chiffrement()
    if xkey_pem is not None:
        with open(xkey_pem_path, 'w') as f:
            f.write(xkey_pem)
        try:
            cert.get_encryption_public_key_from_cert()
        except ValueError:
            print("[WARN] The signed certificate does not contain the X-Key encryption key extension. "
                  "v2 encryption will not be available for this node.")
        print(f"[OK] {cle_algo} encryption key written to {xkey_pem_path}")

    print(f"[OK] Node certificate and key written to {node_pem_path}")

if __name__ == "__main__":
    main()
