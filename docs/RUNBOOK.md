# Runbook

`up`, `build`, `ps`, `logs`, `exec` and the migration were run on the server on 30 November 2026. **Not run:** the
backup, the restore test, the production overlay with a real certificate, and `make` itself on the server.

## First start

```
cp .env.example .env            # then edit: POSTGRES_PASSWORD, ALIP_ALLOWED_ORIGINS, bootstrap administrator
make up                         # builds the images, starts db, runs the migrations, starts api, worker, web
docker compose ps               # every service healthy
make admin                      # creates the first administrator from .env
# now delete ALIP_BOOTSTRAP_ADMIN_PASSWORD from .env; sign in; the password must be changed at once
```

The backend image build prints `tesseract --list-langs` and fails if eng, hin, mar or guj is missing.

## Production (Hostinger KVM 4)

1. Record the machine: `nproc`, `free -h`, `df -h` into `docs/ENVIRONMENT.md`.
2. Firewall: allow 80 and 443 from anywhere **or only from the office address**, SSH only from the office address:
   `ufw default deny incoming; ufw allow from <OFFICE_IP> to any port 22; ufw allow 80; ufw allow 443; ufw enable`.
   The office IP address is the user's to give; it is not in this repository.
3. Certificate: obtain one for the host name (for example with certbot); set `TLS_DIR` in `.env`; put the host
   name in `deploy/server.prod.conf` in place of `ALIP_SERVER_NAME`.
4. `.env`: `ALIP_ENV=prod`, `ALIP_COOKIE_SECURE=true`, `ALIP_ALLOWED_ORIGINS=["https://<host name>"]`,
   `ALIP_TRUSTED_PROXY_COUNT=1`. The API refuses to start in `prod` with unsafe values and says which.
5. `make prod-up`.
6. Turn on full-disk encryption for the volume that holds Docker's data, if the plan allows it.

## The deployment that exists today (shared VPS)

v3 runs at `https://187.126.118.17:8300` from `/opt/alip-v3`, compose project `alip-v3`, beside v1 and v2 and
sharing nothing with them. Always pass BOTH compose files:

```
cd /opt/alip-v3
C="docker compose -f docker-compose.yml -f docker-compose.vps.yml"
$C ps            $C logs -f worker            $C up -d --build
```

From the build machine (the password is read from the environment, never stored):

```
set ALIP_VPS_PASSWORD=...                       then
python deploy/vps.py sync                       upload the code (not data, models, .env or tls)
python deploy/vps.py run "cd /opt/alip-v3 && docker compose -f docker-compose.yml -f docker-compose.vps.yml up -d --build"
set ALIP_SMOKE_USER=...  set ALIP_SMOKE_PASSWORD=...
python deploy/vps_smoke.py                      end-to-end check with a SYNTHETIC scanned bundle
```

The server's `/opt/alip-v3/.env` (mode 600) holds the two database passwords, the Claude API key and the settings;
`tls/` holds the self-signed certificate; `models/` the bge-m3 files. None of these is in the repository.
NEVER run `docker compose down -v` there: it deletes v3's database and every uploaded paper. NEVER run a compose
command in `/opt/alip` or `/opt/alip-v2` for v3's sake.

To move to a real host name: point the name at the server, obtain a certificate, mount it at `tls/`, swap
`deploy/server.vps.conf` for `deploy/server.prod.conf`, publish 443 if v1's nginx does not hold it (it does today:
v3 would then need to sit behind that proxy or keep its own port), and set `ALIP_ALLOWED_ORIGINS` to the new origin.

The smoke test leaves a case labelled `SYNTHETIC SMOKE TEST <time>`. Remove it with "Delete case" on its Overview,
or run `python deploy/vps_delete_check.py`, which deletes only cases with that label.

On 30 November 2026, after testing, the v3 database and file store were emptied (`down -v` in `/opt/alip-v3` only)
and the administrator `alip1` created again: the system was handed over with 0 cases, 0 files and 0 stored papers.

## Stop and start

`make down` stops everything; data stays in the volumes `alip3_pgdata` and `alip3_data`. `make up` starts again.
Never run `docker compose down -v`: `-v` deletes the volumes, that is the database and every uploaded paper.

## Add a user

Sign in as an administrator, Admin > Users > Add. The user must change the password at first sign-in. Then add
the user to each case they may open (Case > Members). Roles: reader (read only), reviewer (uploads and decisions),
administrator (users, members, audit log, law table, reopening a finished book).

## Delete a file or a case

Administrators only. Case Overview > "Delete this file" on a file, or "Delete case" at the top; type the name shown
to confirm. A file goes with EVERYTHING read from it (pages, readings, spans, boundaries, extracted details, seized
and supplied items, tally lines, search index, the stored PDF); the rest of the case is then tallied again. It is
all-or-nothing and cannot be undone. Order: delete a supplementary upload before the charge sheet it was filed for
(the system says so if you try the other way), or delete the whole case. The audit log keeps the file name, its
SHA-256 and the count of rows removed; the audit log itself is never deleted.

## Remove a stray page from a file (D-41)

When a page does not belong in an uploaded PDF (a loose slip scanned into the middle of a register), an administrator
takes it out on the server; nothing is read again by the model:

    docker compose -f docker-compose.yml -f docker-compose.vps.yml exec -T api python -m app.cli remove-pages <book id> <file page[,page]> "<reason>" --dry-run
    docker compose -f docker-compose.yml -f docker-compose.vps.yml exec -T api python -m app.cli remove-pages <book id> <file page[,page]> "<reason>"

The stored PDF is replaced by the same file without the page, every later page moves up by one (pages, spans,
supplied papers, identifiers, issues, images), the rule stages and the search index are redone, and the audit log
keeps the old and new SHA-256, the page and the reason. Take a database backup first. Not while a job runs.

## When a job fails

1. Case > Jobs > open the job. The last event names the stage and the error. A job is retried up to three times.
2. `gate_blocked` is not a failure: the stage refused to start and says why (for example "2 of 3 report boundaries
   are not confirmed by a person"). Do what it says, then press Continue.
3. "OCR engine could not run on this machine" is an issue raised on the book, with the reason (engine or language
   not installed). Fix the image, then press Continue: readings already stored are not redone.
4. `docker compose logs worker --tail=200` shows the worker's log (ids and timings only, no page text).
5. A job stuck in `running` after a crash returns to the queue by itself after 10 minutes.

## Backup and restore

```
export BACKUP_PASSPHRASE_FILE=/root/alip-backup.pass     # a long random passphrase; keep a copy OFF the server
make backup                    # writes backups/alip3-<time>.tar.enc and its .sha256; copy both off the server
make restore-test              # decrypts the newest backup into a scratch database, compares counts, re-hashes
                               # every original, recomputes the audit chain, prints the time taken
```

Run `make backup` nightly from cron and `make restore-test` at least monthly. A backup that has never been
restored is not known to work. To restore for real: stop the stack, create an empty database, `pg_restore` the
dump into it, untar `data.tar` into the data volume, start the stack, run `make verify`.

## Integrity checks

```
make verify                                              # re-hash every stored original; recompute the audit chain
docker compose exec api python -m app.cli check "<case label>"   # the zero-row checks of one case
```

## Monitoring (to set up on the server; not built)

Watch: free disk (`df -h`; originals and 300-dpi page images are large), queue length and failed jobs
(`SELECT status, count(*) FROM alip.job GROUP BY 1`), OCR seconds per page (the `seconds` in each job event divided
by the page count), container health (`docker compose ps`). Email alerts need the user's mail settings and are
not configured.

## Without Docker (development)

`cd backend; .venv\Scripts\python.exe scripts\devserver.py` starts an embedded PostgreSQL, a synthetic demo case
and the API on port 8000; `cd frontend; npm run dev` serves the app on 5173. Demo sign-ins are printed in the
script's header. Development only.

## The public names and the certificate (since 10 December 2026, Cloudflare removed)

`https://v3.aliplegal.com` goes straight to the server. The web server of v1 holds ports 80 and 443; its file
`/opt/alip/nginx/conf.d/alip-v3.conf` passes the name v3.aliplegal.com to this project's port 8300.
One Let's Encrypt certificate covers aliplegal.com, www, v2 and v3. `/opt/edge-tls` renews it (`/etc/cron.d/edge-tls`,
log in `/opt/edge-tls/log`). By hand: `/opt/edge-tls/bin/renew.sh`. Nothing there restarts a container; nginx is reloaded.
