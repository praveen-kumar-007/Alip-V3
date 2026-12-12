#!/bin/sh
# A REAL restore test (prompts Step 23 item 3: "a restore test performed for real, and the measured restore time").
#
#   sh deploy/restore_test.sh [backups/alip3-<time>.tar.enc]      (default: the newest backup)
#
# It decrypts the backup, restores the dump into a SCRATCH database (alip3_restore_test) beside the live one,
# compares the counts with the manifest written at backup time, re-hashes every original PDF in the restored
# data against the SHA-256 stored in the restored database, recomputes the audit chain, prints the time taken,
# and drops the scratch database. The live database and the live files are never touched.
#
# NOT YET RUN (no docker stack on the development machine). Paste the output into docs/BUILD_LOG.md when run.
set -eu

: "${BACKUP_PASSPHRASE_FILE:?set BACKUP_PASSPHRASE_FILE}"
FILE=${1:-$(ls -t backups/alip3-*.tar.enc 2>/dev/null | head -1)}
[ -n "$FILE" ] && [ -f "$FILE" ] || { echo "no backup file found"; exit 1; }
START=$(date +%s)
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"; docker compose exec -T db dropdb -U alip --if-exists alip3_restore_test >/dev/null 2>&1 || true' EXIT
umask 077

echo "[1/6] checking the file hash"
sha256sum -c "$FILE.sha256"

echo "[2/6] decrypting $FILE"
openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass "file:$BACKUP_PASSPHRASE_FILE" -in "$FILE" | tar -C "$WORK" -xf -

echo "[3/6] restoring the dump into scratch database alip3_restore_test"
docker compose exec -T db dropdb -U alip --if-exists alip3_restore_test
docker compose exec -T db createdb -U alip alip3_restore_test
docker compose exec -T db psql -U alip -d alip3_restore_test -q -c "CREATE EXTENSION IF NOT EXISTS vector"
docker compose exec -T db pg_restore -U alip -d alip3_restore_test --no-owner --exit-on-error < "$WORK/alip3.dump"

echo "[4/6] comparing counts with the manifest written at backup time"
docker compose exec -T db psql -U alip -d alip3_restore_test -At -c \
  "SELECT 'books=' || count(*) || ' pages=' || coalesce(sum(page_count),0) FROM alip.book; SELECT 'audit_rows=' || count(*) FROM alip.audit_log; SELECT 'spans=' || count(*) FROM alip.segment_span;" \
  > "$WORK/restored.txt"
diff "$WORK/manifest.txt" "$WORK/restored.txt" && echo "counts match"

echo "[5/6] re-hashing every restored original against the restored database"
mkdir "$WORK/data" && tar -C "$WORK/data" -xf "$WORK/data.tar"
BAD=0
docker compose exec -T db psql -U alip -d alip3_restore_test -At -F ' ' -c "SELECT case_id, sha256 FROM alip.book ORDER BY id" > "$WORK/books.txt"
while read -r CASE HASH; do
  F="$WORK/data/originals/$CASE/$HASH.pdf"
  if [ -f "$F" ] && [ "$(sha256sum "$F" | cut -d' ' -f1)" = "$HASH" ]; then :; else echo "MISSING OR CHANGED: case $CASE $HASH"; BAD=$((BAD+1)); fi
done < "$WORK/books.txt"
echo "$(wc -l < "$WORK/books.txt") originals checked, $BAD problem(s)"

echo "[6/6] recomputing the audit chain in the restored database"
BROKEN=$(docker compose exec -T db psql -U alip -d alip3_restore_test -At -c "SELECT count(*) FROM alip.check_audit_chain_broken")
echo "audit rows with a broken hash: $BROKEN"

END=$(date +%s)
echo "restore test took $((END-START)) seconds"
[ "$BAD" = "0" ] && [ "$BROKEN" = "0" ] && echo "RESTORE TEST PASSED" || { echo "RESTORE TEST FAILED"; exit 1; }
