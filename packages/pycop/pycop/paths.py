"""Where pycop's files outside the Python package are.

leanCoP 2.1 and its siblings, as Prolog sources, sit in ``reference/`` next to
the package, with the SWI-Prolog helpers that call them in
``reference/helpers/``. The workspace installs pycop in editable mode, so the
paths are those of the checkout.
"""

from __future__ import annotations

from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
REFERENCE = PACKAGE_ROOT / "reference"
HELPERS = REFERENCE / "helpers"


def reference_prover(name: str) -> Path:
    """The directory of a reference prover, e.g. ``leancop21``."""

    return REFERENCE / name


__all__ = ["HELPERS", "PACKAGE_ROOT", "REFERENCE", "reference_prover"]
