"""Dummy (synthetic, fictional) policies for development, tests and demo mode.

    uv run python -m dummy_data [--json-only] [folder]
    uv run python -m dummy_data --mails <folder>

policies.py   the policy schedules behind HIRO's sample premium invoices (Tryg, Länsförsäkringar,
              Aviva; Danish, Swedish, English) + bulk policies for tests
answers.py    <name>.json next to each PDF: the correct extraction
register.py   the policies HIPPO "has stored" in demo mode (GET /api/records, for HIRO): the same
mails.py      the demo mails for Horizon's mail handler: one per insurer, a PDF per policy

Not part of the pipeline. In the Docker image only for the run service's demo mode.
"""

from __future__ import annotations

from pathlib import Path


def make_all(data_dir: Path, json_only: bool = False) -> list[Path]:
    """All sample policies plus their answer files. ``json_only``: write only the answer
    files and keep existing PDFs (a regenerated PDF has new bytes, so its cached results
    would not be reused)."""
    from .policies import make_policies

    return make_policies(data_dir, json_only=json_only)
