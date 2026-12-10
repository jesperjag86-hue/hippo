"""What HIPPO and the underwriter do with a read policy, before and when storing it:

- corrections of values the pipeline misread (policies/corrections.py): the page, the card's
  line on Horizon's board and the stored policy then use the corrected values;
- storing: the policy becomes one of HIPPO's policies, which other apps look up by policy
  number (GET /api/records; HIRO checks premium invoices against them);
- accuracy: per field, how many stored policies needed a correction.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

from policies.corrections import CorrectionError, CorrectionRules, apply_corrections, check_field, parse_value
from integrations.pipeline import needs_check, policy_line
from database import Run, RunStore


@dataclass(frozen=True)
class Review:
    store: RunStore
    corrections_rules: CorrectionRules = field(default_factory=CorrectionRules)
    # Demo mode: the policies of HIRO's sample invoices (dummy_data/register.py), as if stored.
    demo_records: Callable[[], list[dict[str, Any]]] | None = None

    # ---- the values as the underwriter sees them ----
    def _latest_read(self, run: Run) -> int | None:
        return run.finished[-1].number if run.finished else None

    def effective(self, run: Run) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any], list[str] | None]:
        """(values, corrections of the latest read, field -> value read, the check's warnings
        for the corrected values; None without corrections)."""
        values = (run.result or {}).get("values") or {}
        number = self._latest_read(run)
        corrections = self.store.corrections(run.id, number) if number is not None else []
        if not corrections:
            return values, [], {}, None
        values, read_values, warnings = apply_corrections(values, corrections, self.corrections_rules)
        return values, corrections, read_values, warnings

    def summary(self, values: dict[str, Any], warnings: list[str]) -> str:
        """The card's line for corrected values: the underwriter has seen the reader's
        issues, so only what the check finds now still needs a check."""
        line = policy_line(values)
        return needs_check(line, warnings) if warnings else f"{line} Ready to store in the administrative tool."

    def view(self, run: Run) -> dict[str, Any]:
        """The run as the page shows it: as read, plus the corrections and the card's line now."""
        data = run.to_json()
        values, corrections, read_values, warnings = self.effective(run) if run.result and not run.error else ({}, [], {}, None)
        data["corrections"] = corrections
        data["corrected"] = {
            "values": values, "read_values": read_values, "problems": warnings or [],
            "summary": self.summary(values, warnings or []),
        } if corrections else None
        data["card_line"] = data["corrected"]["summary"] if corrections else (run.result or {}).get("summary")
        return data

    # ---- corrections ----
    def correct(self, run: Run, changes: list[dict[str, Any]], by: str | None) -> str:
        """Saves the corrections (field, value) that change something; returns the card's new
        line. Raises CorrectionError (shown to the employee)."""
        if run.status != "READY" or run.error:
            raise CorrectionError("Only a result that is ready to store can be corrected")
        number = self._latest_read(run)
        read = (run.result or {}).get("values") or {}
        current, _, _, _ = self.effective(run)
        rows = []
        for change in changes:
            name = check_field(str(change.get("field") or ""), self.corrections_rules)
            value = parse_value(name, change.get("value"), self.corrections_rules)
            if value != current.get(name):
                rows.append({"field": name, "read_value": read.get(name), "new_value": value})
        if rows:
            self.store.add_corrections(run.id, number, rows, by)
        updated = self.view(self.store.get(run.id) or run)
        return updated["card_line"] or ""

    def accuracy(self) -> dict[str, Any]:
        """Per field: of the stored runs, how many needed a correction."""
        counts = self.store.correction_counts()
        runs_per_field: dict[str, set[str]] = defaultdict(set)
        for run_id, name in counts["corrected"]:
            runs_per_field[name].add(run_id)
        stored = counts["stored_runs"]
        fields = [{"field": name, "corrected_runs": len(ids),
                   "right_pct": round(100 * (1 - len(ids) / stored), 1) if stored else None}
                  for name, ids in sorted(runs_per_field.items(), key=lambda x: -len(x[1]))]
        return {"stored_runs": stored, "corrected_runs": len({r for r, _ in counts["corrected"]}), "fields": fields}

    # ---- HIPPO's policies, for other apps ----
    def records(self, field_name: str, value: str) -> list[dict[str, Any]]:
        """The stored policies whose field equals value (as corrected), newest first; in demo
        mode also the demo register's. Each with where it came from."""
        found = []
        for run in self.store.stored():
            if run.error:
                continue  # "marked as handled": nothing was read, so it is not a policy
            values, _, _, _ = self.effective(run)
            if str(values.get(field_name) or "") == value:
                found.append({**values, "run_id": run.id, "stored_at": run.stored_at, "stored_by": run.stored_by,
                              "source": "stored"})
        if self.demo_records:
            found += [{**r, "source": "demo register"} for r in self.demo_records()
                      if str(r.get(field_name) or "") == value]
        return found


__all__ = ["CorrectionError", "Review"]
