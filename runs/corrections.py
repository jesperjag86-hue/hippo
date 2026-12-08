"""Corrections: an underwriter fixes a value the pipeline misread, before storing the policy.

A correction never changes a read (the reads are kept as they were); it is its own row in
HIPPO's database (runs/store.py, table corrections) for one run and one read, and the
values shown, stored and looked up by other apps are the read's values with the
corrections on top. Read again starts from a new read, so earlier corrections no longer
apply to it. Every correction is kept, with who made it and when, which gives accuracy
numbers per field.

A field is a key feature of the policy: "premium", "period_end", or a list such as
"coverage_lines" (sent as a list, or as text with one entry per line). After corrections
the policy is checked again with the pipeline's own check step (pipeline/nodes/check.py,
the settings in hyperparams.py), so "complete" means the same everywhere.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from hyperparams import CheckParams
from pipeline.nodes.check import check_policy


@dataclass(frozen=True)
class CorrectionRules:
    """Which values can be corrected, and of what kind."""

    fields: tuple[str, ...] = (
        "insurer", "policyholder", "policy_number", "line_of_business", "period_start", "period_end",
        "currency", "sum_insured", "deductible", "premium", "coverage_lines", "exclusions",
    )
    numbers: tuple[str, ...] = ("sum_insured", "deductible", "premium")
    dates: tuple[str, ...] = ("period_start", "period_end")
    lists: tuple[str, ...] = ("coverage_lines", "exclusions")
    upper: tuple[str, ...] = ("currency",)  # ISO codes


class CorrectionError(ValueError):
    """A correction that cannot be made; the message is shown to the employee."""


def check_field(field: str, rules: CorrectionRules) -> str:
    if field not in rules.fields:
        raise CorrectionError(f"{field} cannot be corrected")
    return field


def parse_amount(field: str, raw: Any) -> float:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return round(float(raw), 2)
    text = str(raw).strip().replace(" ", "")
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+(,\d+)?", text) or re.fullmatch(r"-?\d+,\d+", text):
        text = text.replace(".", "").replace(",", ".")  # 1.234,56 -> 1234.56
    text = text.replace(",", "")  # 1,234.56 -> 1234.56
    try:
        return round(float(text), 2)
    except ValueError:
        raise CorrectionError(f"{field}: '{raw}' is not an amount") from None


def parse_value(field: str, raw: Any, rules: CorrectionRules) -> Any:
    """The typed value of a correction: a number, a YYYY-MM-DD date, a list of texts,
    text, or None (empty)."""
    name = check_field(field, rules)
    if name in rules.lists:
        items = raw if isinstance(raw, list) else str(raw or "").splitlines()
        return list(dict.fromkeys(str(i).strip() for i in items if str(i).strip()))
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        return None
    if name in rules.numbers:
        return parse_amount(field, raw)
    if name in rules.dates:
        try:
            return date.fromisoformat(str(raw).strip()).isoformat()
        except ValueError:
            raise CorrectionError(f"{field}: '{raw}' is not a date (YYYY-MM-DD)") from None
    if name in rules.upper:
        return str(raw).strip().upper()
    return str(raw).strip()


def recheck(values: dict[str, Any], check: CheckParams) -> tuple[dict[str, Any], list[str]]:
    """The values with `complete` worked out again, and the check's warnings."""
    features = {k: v for k, v in values.items() if k not in ("coverage_lines", "exclusions", "issues", "complete")}
    out = check_policy(features, check, None).result
    return {**values, "complete": out["complete"]}, out["warnings"]


def apply_corrections(
    values: dict[str, Any], corrections: list[dict[str, Any]], rules: CorrectionRules,
    check: CheckParams | None = None,
) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """(the values with the corrections on top, field -> the value the pipeline read, the
    check's warnings for the corrected values). Later corrections of the same field win."""
    out = copy.deepcopy(values)
    original: dict[str, Any] = {}
    for correction in corrections:
        field = correction["field"]
        if field not in rules.fields:
            continue  # a field this version no longer corrects
        original.setdefault(field, values.get(field))
        out[field] = correction["new_value"]
    out, warnings = recheck(out, check or CheckParams())
    return out, original, warnings
