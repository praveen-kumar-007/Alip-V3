#!/bin/sh
# Encrypted backup of the database AND the files (prompts Step 23 item 3; architecture 6.4).
#
#   sh deploy/backup.sh            writes backups/alip3-<UTC time>.tar.enc and its .sha256
#
# What is in it: a pg_dump (custom format) of the database, and /data (the original PDFs, page images, OCR
# output). The archive is encrypted with AES-256 (openssl, PBKDF2, 600 000 iterations) using the passphrase
# in the file named by BACKUP_PASSPHRASE_FILE. Without that passphrase the backup cannot be read: keep a copy
# of it OFF the server, and copy the .enc file off the server as well (a backup on the same disk is not one).
#
# NOT YET RUN: this needs the docker stack, which could not run on the development machine. Run it on the
# server, then run deploy/restore_test.sh, and paste both outputs into docs/BUILD_LOG.md.
set -eu

: "${BACKUP_PASSPHRASE_FILE:?set BACKUP_PASSPHRASE_FILE to a file holding the backup passphrase}"
[ -s "$BACKUP_PASSPHRASE_FILE" ] || { echo "passphrase file is empty or missing"; exit 1; }

STAMP=$(date -u +%Y%m%dT%H%M%SZ)
OUT_DIR=${BACKUP_DIR:-backups}
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT_DIR"
umask 077

echo "[1/4] dumping the database"
docker compose exec -T db pg_dump -U alip -d alip3 --format=custom --no-owner > "$WORK/alip3.dump"

echo "[2/4] copying the data volume (originals, page images, OCR output)"
docker compose run --rm --no-deps -T --entrypoint sh api -c 'cd /data && tar -cf - .' > "$WORK/data.tar"

echo "[3/4] recording what the backup should contain"
docker compose exec -T db psql -U alip -d alip3 -At -c \
  "SELECT 'books=' || count(*) || ' pages=' || coalesce(sum(page_count),0) FROM alip.book; SELECT 'audit_rows=' || count(*) FROM alip.audit_log; SELECT 'spans=' || count(*) FROM alip.segment_span;" \
  > "$WORK/manifest.txt"
cat "$WORK/manifest.txt"

echo "[4/4] encrypting"
TARGET="$OUT_DIR/alip3-$STAMP.tar.enc"
tar -C "$WORK" -cf - alip3.dump data.tar manifest.txt \
  | openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt -pass "file:$BACKUP_PASSPHRASE_FILE" -out "$TARGET"
sha256sum "$TARGET" > "$TARGET.sha256"
ls -l "$TARGET"
echo "done: $TARGET  (copy it and its .sha256 off this server)"
