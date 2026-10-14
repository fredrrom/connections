"""What a run was made with: code state and machine.

A result can be tied to the code that produced it only if the run records
the commit and whether the tree was clean, and its seconds can be read only
next to the machine they were measured on. Steps do not depend on the
machine; seconds and time-outs do.
"""

from __future__ import annotations

import os
import platform
import socket
import subprocess
import sys
import time
from importlib import metadata
from pathlib import Path
from typing import Any


def provenance(repository: Path | None = None) -> dict[str, Any]:
    """Commit, dirty flag, versions and machine of the current process."""

    root = repository if repository is not None else Path(__file__).resolve().parent
    return {
        "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "commit": _git(root, "rev-parse", "HEAD"),
        "branch": _git(root, "rev-parse", "--abbrev-ref", "HEAD"),
        "dirty": _dirty(root),
        "python": sys.version.split()[0],
        "packages": {
            name: _version(name)
            for name in ("connections", "imitation", "pycop", "torch", "numpy")
        },
        "machine": {
            "host": socket.gethostname(),
            "system": platform.system(),
            "release": platform.release(),
            "architecture": platform.machine(),
            "processor": platform.processor() or None,
            "cpus": os.cpu_count(),
        },
    }


def _git(root: Path, *args: str) -> str | None:
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout.strip() or None


def _dirty(root: Path) -> bool | None:
    status = _git(root, "status", "--porcelain", "--untracked-files=no")
    if status is None:
        clean = _git(root, "rev-parse", "HEAD")
        return None if clean is None else False
    return bool(status)


def _version(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


__all__ = ["provenance"]
