# Backup / restore scripts

This directory contains scripts that can be used to backup and restore the mongo database. Make sure you ran the `. bin/activate.sh` command to load the environment before running.

## PQC Backup Key Management

### Generate backup keys

```bash
# Generates encrypted private keys + extracted public keys
bin/backup/generate_key.sh <prefix>
# Example:
bin/backup/generate_key.sh /opt/millegrilles/secrets/backup_key
# Produces:
#   /opt/millegrilles/secrets/backup_key_x448_private.pem      (encrypted private)
#   /opt/millegrilles/secrets/backup_key_x448.pem              (public key)
#   /opt/millegrilles/secrets/backup_key_mlkem1024_private.pem (encrypted private)
#   /opt/millegrilles/secrets/backup_key_mlkem1024.pem         (public key)
# Password output to stdout
```

After generation:
- Keep `*_private.pem` files in offline storage
- Keep `*_pem` (public key) files in the online secrets folder
- Store the password in a separate secure location

### Change key password

```bash
# Interactive mode (recommended)
bin/backup/change_password.sh <encrypted_private_key.pem>

# Direct mode (for scripting — passwords via env vars, never on CLI)
MG_OLD_PASSWORD=old MG_NEW_PASSWORD=new bin/backup/change_password.sh <encrypted_private_key.pem>
```

Use the same password for all backup keys and the CA master key. The offline laptop
for key management keeps one password for everything, simplifying restoration.

## Restore Maitre des cles

To restore the maitre des cles, especially if you're moving it to a new instance_id, use these commands

1. Stop maitre des cles
2. Run the mongo shell (bin/mongo_shell.sh) and execute this script:
   ```
   db['MaitreDesCles/configuration'].drop()
   db['MaitreDesCles/cles'].drop()
   db['MaitreDesCles/CA/cles'].updateMany({}, { $set: { non_dechiffrable: true } })
   ```
3. Restart maitre des cles
4. in Coup D'Oeil, under Key Management, enter the credentials and click Start. 
   You need the master key (ca.pem + password) for this.


## Other useful scripts

Delete the primary filecontroler

`db['CoreTopologie/filehostingConfiguration'].deleteOne({'name': 'filecontroler.primary'})`

