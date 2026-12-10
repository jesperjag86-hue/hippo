import { useState } from "react";
import { ApiError, type ApiOptions, type Value } from "../api";
import { editorName } from "../editor";
import { formatValue, formatWhen, label } from "../format";
import { correctRun, type Correction, type Run } from "../runs";

/** The values an underwriter can correct (policies/corrections.py, CorrectionRules). */
const FIELDS = [
  "policyholder",
  "insurer",
  "policy_number",
  "line_of_business",
  "period_start",
  "period_end",
  "currency",
  "sum_insured",
  "deductible",
  "premium",
];
const LISTS = ["coverage_lines", "exclusions"]; // one entry per line
const WIDE = ["policyholder", "insurer", "line_of_business"];

function asText(value: Value | undefined): string {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return value.map((v) => String(v)).join("\n");
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

/** "Correct values": every value that can be corrected; Save sends what changed. */
export function CorrectionForm({
  run,
  values,
  api,
  onSaved,
}: {
  run: Run;
  values: Record<string, Value>;
  api: ApiOptions;
  onSaved: (run: Run) => void;
}) {
  const current = (): Record<string, string> =>
    Object.fromEntries([...FIELDS, ...LISTS].map((f) => [f, asText(values[f])]));
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>(current);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function start() {
    setDraft(current());
    setError(null);
    setOpen(true);
  }

  async function save() {
    const before = current();
    const changes = Object.entries(draft)
      .filter(([field, value]) => value.trim() !== before[field].trim())
      .map(([field, value]) => ({ field, value }));
    if (changes.length === 0) return setOpen(false);
    if (!editorName()) return setError("Type your name at the top of the page first.");
    setBusy(true);
    setError(null);
    try {
      onSaved(await correctRun(run.id, changes, editorName(), api));
      setOpen(false);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <button type="button" className="secondary" onClick={start}>
        Correct values
      </button>
    );
  }
  const set = (field: string) => (e: { target: { value: string } }) => setDraft({ ...draft, [field]: e.target.value });
  return (
    <section className="correction-form" aria-label="Correct values">
      <h2>Correct values</h2>
      <p className="muted small">
        Change what the pipeline misread. The read is kept as it was; your corrections are stored with your name.
        Amounts as plain numbers (1234.56 or 1.234,56), dates as YYYY-MM-DD, lists with one entry per line.
      </p>
      <div className="correction-grid">
        {FIELDS.map((f) => (
          <label key={f} className={WIDE.includes(f) ? "wide" : undefined}>
            <span>{label(f)}</span>
            <input aria-label={label(f)} value={draft[f] ?? ""} onChange={set(f)} />
          </label>
        ))}
        {LISTS.map((f) => (
          <label key={f} className="wide">
            <span>{label(f)}</span>
            <textarea aria-label={label(f)} value={draft[f] ?? ""} onChange={set(f)} />
          </label>
        ))}
      </div>
      {error && (
        <p className="error-text" role="alert">
          {error}
        </p>
      )}
      <div className="run-actions">
        <button type="button" className="primary" onClick={save} disabled={busy}>
          Save corrections
        </button>
        <button type="button" className="secondary" onClick={() => setOpen(false)} disabled={busy}>
          Cancel
        </button>
      </div>
    </section>
  );
}

/** Every correction of the latest read: what was read, what it became, who, when. */
export function CorrectionsList({ corrections }: { corrections: Correction[] }) {
  if (corrections.length === 0) return null;
  return (
    <section className="card same-mail" aria-label="Corrections">
      <h2>Corrections ({corrections.length})</h2>
      <table className="values">
        <thead>
          <tr>
            <th>Value</th>
            <th>Read</th>
            <th>Corrected to</th>
            <th>By</th>
          </tr>
        </thead>
        <tbody>
          {corrections.map((c, i) => (
            <tr key={i}>
              <td>{label(c.field)}</td>
              <td>{formatValue(c.read_value)}</td>
              <td>{formatValue(c.new_value)}</td>
              <td className="small">
                {c.corrected_by ?? "—"}, {formatWhen(c.corrected_at)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
