"""Check node: is the policy complete and consistent? No LLM: rules on what the policy
step read.

    required    every key feature in CheckParams.required was found
    period      the period ends after it starts, and is between min and max days long
    amounts     the premium and sum insured are above 0, and the deductible is not above
                the sum insured

complete is True (all right), False (something is missing or wrong: a warning says what),
or None (nothing to check: the policy step found nothing at all).
"""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Any

from . import NodeOutput

if TYPE_CHECKING:
    from hyperparams import CheckParams


def period_days(start: str | None, end: str | None) -> int | None:
    """Days from start to end (both YYYY-MM-DD), or None when one is missing."""
    if not start or not end:
        return None
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def check_policy(features: dict[str, Any], params: CheckParams, rt) -> NodeOutput:
    required, low, high = params.required, params.min_period_days, params.max_period_days
    if not any(v not in (None, "", []) for v in features.values()):
        return NodeOutput(result={"complete": None, "warnings": ["check: no key features were found in the policy"]})

    warnings = []
    missing = [name for name in required if features.get(name) in (None, "")]
    if missing:
        warnings.append(f"check: not found in the policy: {', '.join(m.replace('_', ' ') for m in missing)}")

    days = period_days(features.get("period_start"), features.get("period_end"))
    if days is not None:
        if days <= 0:
            warnings.append(f"check: the period ends ({features['period_end']}) before it starts ({features['period_start']})")
        elif days < low:
            warnings.append(f"check: the period is only {days} days long")
        elif days > high:
            warnings.append(f"check: the period is {days} days long (more than {high})")

    premium, sum_insured, deductible = features.get("premium"), features.get("sum_insured"), features.get("deductible")
    if premium is not None and premium <= 0:
        warnings.append(f"check: the premium is {premium:,.2f}")
    if sum_insured is not None and sum_insured <= 0:
        warnings.append(f"check: the sum insured is {sum_insured:,.2f}")
    if sum_insured is not None and deductible is not None and deductible > sum_insured:
        warnings.append(f"check: the deductible ({deductible:,.2f}) is above the sum insured ({sum_insured:,.2f})")

    return NodeOutput(result={"complete": not warnings, "warnings": warnings})
