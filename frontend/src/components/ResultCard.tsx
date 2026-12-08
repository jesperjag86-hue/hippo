import { useEffect, useState } from "react";
import type { PolicyResponse, StepReport, Value } from "../api";
import { formatSeconds, formatValue, label } from "../format";

export type ItemState = "waiting" | "running" | "done" | "error";

export interface QueueItem {
  id: string;
  file: File;
  state: ItemState;
  startedAt?: number;
  finishedAt?: number;
  result?: PolicyResponse;
  error?: string;
}

/** Shown as their own blocks, not as rows of the values table. */
const LIST_KEYS = ["coverage_lines", "exclusions", "issues"];

function useElapsed(item: QueueItem): number | null {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (item.state !== "running") return;
    const timer = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(timer);
  }, [item.state]);
  if (!item.startedAt) return null;
  return ((item.finishedAt ?? now) - item.startedAt) / 1000;
}

export function StatusBadge({ text }: { text: string }) {
  return <span className={`badge badge-${text}`}>{text}</span>;
}

/** Green: every key feature found and consistent (the check step); red: something to check. */
export function CompleteLamp({ complete }: { complete: Value | undefined }) {
  if (complete !== true && complete !== false) return null;
  const text = complete ? "Every key feature found and consistent" : "Key features missing or inconsistent";
  return (
    <p className={`lamp-row ${complete ? "lamp-ok" : "lamp-bad"}`} role="status" aria-label={text}>
      <span className={`lamp ${complete ? "lamp-on-green" : "lamp-on-red"}`} aria-hidden="true" />
      {text}
    </p>
  );
}

/** A small lamp for lists (the runs page). */
export function SmallLamp({ complete }: { complete: Value | undefined }) {
  if (complete !== true && complete !== false) return <span className="muted">—</span>;
  return (
    <span
      className={`lamp lamp-small ${complete ? "lamp-on-green" : "lamp-on-red"}`}
      role="img"
      aria-label={complete ? "Complete" : "Not complete"}
      title={complete ? "Every key feature found and consistent" : "Key features missing or inconsistent"}
    />
  );
}

export function StepsTable({ steps }: { steps: Record<string, StepReport> }) {
  const names = Object.keys(steps);
  return (
    <details className="steps">
      <summary>Steps ({names.length})</summary>
      <table>
        <thead>
          <tr>
            <th>Step</th>
            <th>Status</th>
            <th>Cache</th>
            <th>Time</th>
            <th>Tokens in / out</th>
            <th>Error</th>
          </tr>
        </thead>
        <tbody>
          {names.map((name) => {
            const step = steps[name];
            return (
              <tr key={name}>
                <td>{label(name)}</td>
                <td>
                  <StatusBadge text={step.status} />
                </td>
                <td>{step.cache ?? "—"}</td>
                <td>{formatSeconds(step.seconds)}</td>
                <td>
                  {step.input_tokens ?? 0} / {step.output_tokens ?? 0}
                </td>
                <td className="error-text">{step.error ?? ""}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </details>
  );
}

function ValueList({ name, items }: { name: string; items: Value | undefined }) {
  const list = Array.isArray(items) ? items : [];
  if (list.length === 0) return null;
  return (
    <section aria-label={label(name)}>
      <h3 className="small">{label(name)}</h3>
      <ul className={name === "issues" ? "problems" : "value-list"} aria-label={label(name)}>
        {list.map((item, i) => (
          <li key={i}>{formatValue(item)}</li>
        ))}
      </ul>
    </section>
  );
}

/** What the pipeline extracted: every value (whatever its key), the lists, the problems,
 * the steps. Shared by the upload page and the run page (/runs/<id>). */
export function PolicyDetails({
  result,
  readValues,
  problems,
}: {
  result: PolicyResponse;
  readValues?: Record<string, Value> | null; // corrected fields -> what the pipeline read
  problems?: string[]; // instead of the read's problems (corrected values are checked again)
}) {
  const values = result.policy.values;
  const shownProblems = problems ?? result.problems;
  return (
    <>
      <CompleteLamp complete={values.complete} />
      <table className="values">
        <tbody>
          {Object.entries(values)
            .filter(([key]) => !LIST_KEYS.includes(key) && key !== "complete")
            .map(([key, value]) => (
              <tr key={key} className={readValues && key in readValues ? "corrected" : undefined}>
                <th scope="row">{label(key)}</th>
                <td>
                  {formatValue(value)}
                  {readValues && key in readValues && (
                    <span className="corrected-note"> corrected · read: {formatValue(readValues[key])}</span>
                  )}
                </td>
              </tr>
            ))}
        </tbody>
      </table>

      {LIST_KEYS.map((key) => (
        <ValueList key={key} name={key} items={values[key]} />
      ))}

      {shownProblems.length > 0 && (
        <ul className="problems" aria-label="Problems">
          {shownProblems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      )}

      <StepsTable steps={result.steps} />
    </>
  );
}

/** One uploaded file: waiting, running (with elapsed time), its result, or its error. */
export function ResultCard({ item }: { item: QueueItem }) {
  const elapsed = useElapsed(item);
  const result = item.result;

  return (
    <article className="card" aria-label={`Result for ${item.file.name}`}>
      <header className="card-header">
        <h2>{item.file.name}</h2>
        {item.state === "waiting" && <span className="muted">Waiting…</span>}
        {item.state === "running" && (
          <span className="muted">
            <span className="spinner" aria-hidden="true" /> Reading policy… {elapsed !== null ? formatSeconds(elapsed) : ""}
          </span>
        )}
        {item.state === "done" && result && <StatusBadge text={result.status} />}
        {item.state === "error" && <StatusBadge text="error" />}
      </header>

      {item.state === "error" && <p className="error-text" role="alert">{item.error}</p>}

      {result && (
        <>
          <PolicyDetails result={result} />
          {elapsed !== null && <p className="muted small">Done in {formatSeconds(elapsed)}</p>}
        </>
      )}
    </article>
  );
}
