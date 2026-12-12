"""Operate the ALIP v3 deployment on the VPS over SSH.

    set ALIP_VPS_PASSWORD=...            (never written to any file; this script only reads the variable)
    python deploy/vps.py run "<shell command>"      run one command on the server and print its output
    python deploy/vps.py sync                       upload the project to /opt/alip-v3 (code only, see EXCLUDE)

v3 lives in /opt/alip-v3 with its own compose project (alip-v3), its own database container, volumes and
network. Nothing here reads, writes, restarts or shares anything with ALIP v1 (/opt/alip) or v2 (/opt/alip-v2).
"""

from __future__ import annotations

import os
import posixpath
import stat
import sys
from pathlib import Path

import paramiko

HOST = os.environ.get("ALIP_VPS_HOST", "187.126.118.17")
USER = os.environ.get("ALIP_VPS_USER", "root")
REMOTE = "/opt/alip-v3"
ROOT = Path(__file__).resolve().parents[1]
INCLUDE = ["backend", "frontend", "deploy", "docker-compose.yml", "docker-compose.vps.yml", "Makefile", ".env.example"]
EXCLUDE_DIRS = {".venv", "node_modules", "dist", "__pycache__", ".pgtest", ".pgdev", ".devdata", ".pytest_cache", ".mypy_cache",
                ".ruff_cache", "coverage", "tests", ".git"}
EXCLUDE_SUFFIXES = {".pyc", ".pdf", ".part", ".log"}


def connect() -> paramiko.SSHClient:
    password = os.environ.get("ALIP_VPS_PASSWORD")
    if not password:
        raise SystemExit("set ALIP_VPS_PASSWORD in the environment first (it is never stored)")
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())   # noqa: S507  first contact from this machine; the key is then pinned in known_hosts
    known = Path.home() / ".ssh" / "known_hosts"
    if known.exists():
        client.load_host_keys(str(known))
    client.connect(HOST, username=USER, password=password, timeout=30, allow_agent=False, look_for_keys=False)
    return client


def run(client: paramiko.SSHClient, command: str, timeout: int = 3600) -> int:
    _, out, err = client.exec_command(command, timeout=timeout, get_pty=False)
    for line in iter(out.readline, ""):
        sys.stdout.write(line)
        sys.stdout.flush()
    sys.stderr.write(err.read().decode("utf-8", "replace"))
    return out.channel.recv_exit_status()


def sync(client: paramiko.SSHClient) -> None:
    sftp = client.open_sftp()
    made: set[str] = set()

    def mkdirs(path: str) -> None:
        parts = path.strip("/").split("/")
        for i in range(1, len(parts) + 1):
            p = "/" + "/".join(parts[:i])
            if p in made:
                continue
            try:
                sftp.stat(p)
            except FileNotFoundError:
                sftp.mkdir(p)
            made.add(p)

    count = 0
    for name in INCLUDE:
        src = ROOT / name
        if not src.exists():
            continue
        files = [src] if src.is_file() else [p for p in src.rglob("*") if p.is_file()]
        for f in files:
            rel = f.relative_to(ROOT)
            if set(rel.parts) & EXCLUDE_DIRS or f.suffix in EXCLUDE_SUFFIXES:
                continue
            target = posixpath.join(REMOTE, rel.as_posix())
            mkdirs(posixpath.dirname(target))
            sftp.put(str(f), target)
            if f.suffix == ".sh":
                sftp.chmod(target, stat.S_IRWXU)
            count += 1
    sftp.close()
    print(f"{count} files uploaded to {HOST}:{REMOTE}")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # server output may hold Indian-script text
    if len(sys.argv) < 2 or sys.argv[1] not in ("run", "sync"):
        print(__doc__)
        return 2
    client = connect()
    try:
        if sys.argv[1] == "sync":
            sync(client)
            return 0
        return run(client, sys.argv[2])
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
