# Environment

## The build machine (measured 30 November 2026; these are the values the commands printed)

| Item | Value | Command |
|---|---|---|
| Operating system | Windows 11 Home Single Language, 10.0.26300 | session environment |
| Logical processors | 12 | `(Get-CimInstance Win32_Processor).NumberOfLogicalProcessors` |
| Physical memory | 16 802 910 208 bytes (about 15.6 GiB) | `(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory` |
| Disk C: | 397.9 GB used, 112.9 GB free | `Get-PSDrive C` |
| GPU | not checked | — |
| Python | 3.13.13 | `python --version` |
| Node / npm | 26.9.0 / 11.19.1 | `node --version; npm --version` |
| git | 2.55.0.windows.5 | `git --version` |
| Docker client | 29.9.2 | `docker --version` |
| Docker engine | **not running**: "Docker Desktop is unable to start"; `wsl -l -v` prints "The Windows Subsystem for Linux is not installed" | `docker info`, `wsl -l -v` |
| `psql`, `tesseract` | not installed | — |

This is a developer's Windows machine, **not** the Hostinger server.

## The server (Hostinger VPS 187.126.118.17), measured 30 November 2026

| Item | Value printed | Command |
|---|---|---|
| CPUs | 4 | `nproc` |
| Memory | 15 Gi total; 7.7 Gi used, 8.0 Gi available with v1, v2 and v3 all running | `free -h` |
| Disk / | 193 G total, 81 G used, 112 G free (42 %) | `df -h /` |
| OS | Ubuntu 24.04.5 LTS | `/etc/os-release` |
| Docker / Compose | 29.8.2 / v5.6.0 | `docker --version`, `docker compose version` |
| GPU | not checked | — |
| Firewall | `ufw` inactive | `ufw status` |
| Shared with | ALIP v1 (ports 80, 443; 7 containers) and ALIP v2 (port 8000; 3 containers) | `docker ps` |

So the architecture's assumption (about 4 vCPU and 16 GB) is **confirmed** for CPUs and memory; "no GPU" was not
checked. The machine is shared: v3's worker is capped at 2 CPUs and 5 GB, its API at 2 GB.

v3 at rest on the server: API 192 MiB, worker 65 MiB, database 43 MiB, web 6 MiB (`docker stats`). Images: back end
1.57 GB, web 74 MB. Timings of the synthetic 12-page scanned bundle there (`docs/evidence/vps_smoke_run.txt`):
render at 300 dpi 3.8 s; two OCR engines 39 s (about 3.3 s per page for both); comparison 0.04 s; bge-m3 vectors
for 31 leaves 8 s; Claude extraction of 7 spans 38 s. These are numbers for 12 clean synthetic pages, not a
forecast for a 1,539-page scan.

Engines on the server: `tesseract 5.3.0` with `eng guj hin mar osd`; RapidOCR with PP-OCRv6 detection and
recognition models (its defaults); `bge-m3_int8.onnx` (copied from the server's existing model folder); Claude
`claude-opus-5-5`.

## How the tests got a real PostgreSQL without Docker

`pip install pixeltable-pgserver` (a dev dependency, Windows only in `pyproject.toml`) brings an embedded
PostgreSQL. Measured: `PostgreSQL 16.15 on x86_64-pc-mingw64` with `pgvector 0.8.7`. That is the same major
version the specification's own tests ran on (16.15, Appendix D).

Differences from the production image `pgvector/pgvector:0.8.0-pg16`, to keep in mind:

* the embedded build has **no** `pg_trgm`, `unaccent` or `pgcrypto`. The schema uses none of them (hashes use the
  built-in `sha256()`; keyword search is the application's own BM25 over `chunk_term`);
* it runs on Windows, the image on Linux. File-permission behaviour (read-only originals) differs: `chmod` to
  read-only is advisory on Windows.

CI (`.github/workflows/ci.yml`) runs the same tests against the production image. CI has not run yet.

## Reproduce

```
cd backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
.venv\Scripts\python.exe -m pytest
```
