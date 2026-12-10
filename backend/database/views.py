"""The view run_results: one row per finished read, the values as columns, for queries and exports (and dbt later). Rebuilt by every upgrade (upgrade.py)."""

from __future__ import annotations




def results_view(dialect: str) -> list[str]:
    """run_results: one row per finished read, the policy's key features as columns."""
    create = ["DROP VIEW IF EXISTS run_results", "CREATE VIEW run_results AS"]  # recreated by every upgrade (upgrade.py)
    if dialect == "postgresql":
        value = "x.answer->'policy'->'values'->>'{}'"
        number = "(" + value + ")::numeric"
        source = "r.source->>'{}'"
    else:
        value = "json_extract(x.answer, '$.policy.values.{}')"
        number = value
        source = "json_extract(r.source, '$.{}')"
    columns = ",\n  ".join([
        "r.id AS run_id", "r.task_short_id", "r.title AS file_name", "r.document_sha256 AS pdf_sha256", "r.mail_id",
        source.format("from") + " AS mail_from", source.format("subject") + " AS mail_subject",
        "x.number AS read_number", "x.started_at", "x.finished_at", "x.outcome", "x.settings_hash",
        *(value.format(k) + f" AS {k}" for k in (
            "insurer", "policyholder", "policy_number", "line_of_business", "period_start", "period_end", "currency")),
        *(number.format(k) + f" AS {k}" for k in ("sum_insured", "deductible", "premium")),
        (("x.result->>'summary'" if dialect == "postgresql" else "json_extract(x.result, '$.summary')") + " AS summary"),
        "x.result", "x.error", "r.status AS run_status", "r.stored_at", "r.stored_by",
        "x.number = (SELECT MAX(y.number) FROM reads y WHERE y.run_id = r.id AND y.finished_at IS NOT NULL) AS latest",
    ])
    body = f"SELECT\n  {columns}\nFROM runs r JOIN reads x ON x.run_id = r.id\nWHERE x.finished_at IS NOT NULL"
    return create[:-1] + [f"{create[-1]}\n{body}"]
