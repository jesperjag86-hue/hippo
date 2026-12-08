"""The policies HIPPO has stored, in demo mode: a stand-in for the administrative tool.

In production HIPPO's stored runs are the policies (every policy HIPPO read and an
employee stored). In demo mode GET /api/records also answers with these, so HIRO can
check its sample premium invoices even before anyone has stored the policies. They are
exactly the sample policies (dummy_data/policies.py, the schedules behind HIRO's
invoices), so what the demo register says and what the PDFs say never differ: Aviva's
cyber policy at GBP 2,150 (the invoice bills 2,450), and no AVB-339201 (not in HIPPO).
"""

from __future__ import annotations

from typing import Any

from .policies import policy_specs


def demo_policies() -> list[dict[str, Any]]:
    """The stored policies in demo mode, with the field names of PolicyValues (pipeline/handoff.py)."""
    return [{**{k: v for k, v in s.expected.items() if k != "complete"}, **s.cover} for s in policy_specs()]
