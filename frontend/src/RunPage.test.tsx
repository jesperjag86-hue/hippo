import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { ApiOptions } from "./api";
import { RunPage } from "./components/RunPage";
import { RunsPage } from "./components/RunsPage";
import { pageFor } from "./routes";
import type { Run } from "./runs";
import { jsonResponse, policyResponse } from "./test-helpers";

const ID = "hippo-20261208-aaaa";
const INFO = { app: "HIPPO", horizon_url: "http://localhost:3000" };
const SUMMARY = "Vesterhavets Byggeselskab A/S: policy 40-118-0233, premium DKK 38,450.00. Ready to store in the administrative tool.";

function run(overrides: Partial<Run> = {}): Run {
  return {
    id: ID,
    task_short_id: "by6f",
    title: "policy_40-118-0233.pdf",
    status: "READY",
    status_label: "Ready to store",
    source: { mail_id: "m7", from: "anna@broker.test", subject: "New policies", url: "http://mail.test/m7" },
    answer: policyResponse(),
    result: { summary: SUMMARY, values: policyResponse().policy.values },
    error: null,
    reads: 1,
    history: [
      {
        number: 1,
        started_at: "2026-12-08T09:00:02+00:00",
        finished_at: "2026-12-08T09:00:20+00:00",
        outcome: "ok",
        settings_hash: "1a2b3c4d5e6f7a8b",
        result: { summary: SUMMARY },
        error: null,
      },
    ],
    settings_hash: "1a2b3c4d5e6f7a8b",
    pdf_sha256: "ab".repeat(32),
    pdf_url: `/api/runs/${ID}/pdf`,
    created_at: "2026-12-08T09:00:00+00:00",
    started_at: "2026-12-08T09:00:02+00:00",
    ready_at: "2026-12-08T09:00:20+00:00",
    stored_at: null,
    ...overrides,
  };
}

/** A fake run service: `routes` maps "METHOD path" to a response body (or a function returning a Response). */
function fakeService(routes: Record<string, unknown | (() => Response)>) {
  const fetchFn = vi.fn(async (url: string | URL | Request, init?: RequestInit) => {
    const answer = routes[`${init?.method ?? "GET"} ${String(url)}`];
    if (answer === undefined) return jsonResponse({ detail: "HIPPO has no run with this id" }, 404);
    return typeof answer === "function" ? (answer as () => Response)() : jsonResponse(answer);
  });
  const api: ApiOptions = { base: "/api", fetchFn: fetchFn as unknown as typeof fetch };
  return { api, fetchFn };
}

describe("RunPage", () => {
  it("shows the run a Horizon card links to: the policy's values and steps, the PDF and the mail", async () => {
    const { api } = fakeService({ "GET /api/info": INFO, [`GET /api/runs/${ID}`]: run() });
    render(<RunPage id={ID} api={api} />);
    const card = await screen.findByRole("article", { name: "Run policy_40-118-0233.pdf" });
    expect(within(card).getByText("Ready to store")).toHaveClass("badge-run-ready");
    expect(within(card).getByText("40-118-0233")).toBeInTheDocument(); // from the pipeline's answer
    expect(within(card).getByText("Steps (2)")).toBeInTheDocument();
    expect(within(card).getByText(/Received by mail from anna@broker.test/)).toHaveTextContent("New policies");
    expect(within(card).getByRole("link", { name: "Open the PDF" })).toHaveAttribute("href", `/api/runs/${ID}/pdf`);
    expect(await screen.findByRole("link", { name: "← Horizon" })).toHaveAttribute("href", "http://localhost:3000");
    expect(within(card).getByRole("link", { name: "Card #by6f ↗" })).toHaveAttribute("href", "http://localhost:3000/t/by6f");
  });

  it("links the other policies from the same mail, each to its own run", async () => {
    const others = [run(), run({ id: "hippo-b", title: "b.pdf" }), run({ id: "hippo-c", title: "c.pdf", status: "RUNNING" })];
    const { api } = fakeService({ [`GET /api/runs/${ID}`]: run(), "GET /api/runs?mail=m7": { runs: others } });
    render(<RunPage id={ID} api={api} />);
    const section = await screen.findByRole("region", { name: "Also from this mail" });
    expect(within(section).getByRole("heading")).toHaveTextContent("Also from this mail (2)");
    expect(within(section).getByRole("link", { name: "b.pdf" })).toHaveAttribute("href", "/runs/hippo-b");
    expect(within(section).getByRole("link", { name: "c.pdf" })).toHaveAttribute("href", "/runs/hippo-c");
    expect(within(section).queryByRole("link", { name: "policy_40-118-0233.pdf" })).toBeNull(); // not itself
  });

  it("stores the policy in the administrative tool", async () => {
    const stored = run({ status: "STORED", status_label: "Stored", stored_at: "2026-12-08T09:05:00+00:00" });
    const { api, fetchFn } = fakeService({ [`GET /api/runs/${ID}`]: run(), [`POST /api/runs/${ID}/store`]: stored });
    render(<RunPage id={ID} api={api} />);
    await userEvent.click(await screen.findByRole("button", { name: "Store in the administrative tool" }));
    const done = await screen.findByText(/Stored in the administrative tool/);
    expect(done).toHaveTextContent("The card in Horizon is completed.");
    expect(screen.queryByRole("button", { name: "Read again" })).toBeNull();
    expect(fetchFn.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(1);
  });

  it("reads the PDF again and shows the new result when it is there", async () => {
    let reads = 0;
    const { api } = fakeService({
      [`GET /api/runs/${ID}`]: () =>
        jsonResponse(reads === 0 ? run() : run({ reads: 2, result: { summary: "Read again: ready to store." } })),
      [`POST /api/runs/${ID}/read-again`]: () => {
        reads += 1;
        return jsonResponse(run({ status: "STAGED", status_label: "Waiting", reads: 1 }));
      },
    });
    render(<RunPage id={ID} api={api} pollMs={10} />);
    await userEvent.click(await screen.findByRole("button", { name: "Read again" }));
    expect(await screen.findByText(/Waiting to be read/)).toBeInTheDocument();
    expect(await screen.findByText("Read again: ready to store.")).toBeInTheDocument();
    expect(screen.getByText(/read 2 times/)).toBeInTheDocument();
  });

  it("shows a failed read, which can be marked as handled", async () => {
    const failed = run({ answer: null, error: "parse: LLAMA_CLOUD_API_KEY is not set", result: null });
    const { api } = fakeService({ [`GET /api/runs/${ID}`]: failed });
    render(<RunPage id={ID} api={api} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not read the PDF: parse: LLAMA_CLOUD_API_KEY is not set");
    expect(screen.getByRole("button", { name: "Mark as handled" })).toBeInTheDocument();
  });

  it("shows every read, newest first, with the settings that made it", async () => {
    const first = run().history[0];
    const second = { ...first, number: 2, settings_hash: "ffff0000ffff0000", result: { summary: "Read with new settings." } };
    const { api } = fakeService({ [`GET /api/runs/${ID}`]: run({ reads: 2, history: [first, second] }) });
    render(<RunPage id={ID} api={api} />);
    const reads = await screen.findByRole("region", { name: "Reads" });
    const rows = within(reads).getAllByRole("row").slice(1);
    expect(rows.map((r) => r.textContent)).toEqual([
      expect.stringContaining("ffff0000ffff0000Read with new settings."),
      expect.stringContaining("1a2b3c4d5e6f7a8b" + SUMMARY),
    ]);
    expect(within(reads).getByText(/PDF fingerprint/)).toHaveTextContent("abababababababab");
  });

  it("links the other runs of the same PDF", async () => {
    const sha = "ab".repeat(32);
    const { api } = fakeService({
      [`GET /api/runs/${ID}`]: run(),
      [`GET /api/runs?pdf=${sha}`]: { runs: [run(), run({ id: "hippo-old", title: "resent.pdf" })] },
    });
    render(<RunPage id={ID} api={api} />);
    const section = await screen.findByRole("region", { name: "The same PDF in other runs" });
    expect(within(section).getByRole("link", { name: "resent.pdf" })).toHaveAttribute("href", "/runs/hippo-old");
    expect(within(section).getAllByRole("link")).toHaveLength(1); // not itself
  });

  it("says when there is no such run", async () => {
    const { api } = fakeService({});
    render(<RunPage id="nope" api={api} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("HIPPO has no run with this id");
  });
});

describe("Corrections", () => {
  it("sends only what changed, with the name, and shows the corrected values", async () => {
    localStorage.setItem("hippo-editor-name", "Anna Jensen");
    const base = run();
    const corrected = run({
      corrections: [
        { read_number: 1, field: "premium", read_value: 38450, new_value: 39000, corrected_by: "Anna Jensen", corrected_at: "2026-12-08T09:10:00+00:00" },
      ],
      corrected: {
        values: { ...base.answer!.policy.values, premium: 39000 },
        read_values: { premium: 38450 },
        problems: [],
        summary: "Corrected line.",
      },
      card_line: "Corrected line.",
    });
    const { api, fetchFn } = fakeService({ [`GET /api/runs/${ID}`]: base, [`POST /api/runs/${ID}/corrections`]: corrected });
    render(<RunPage id={ID} api={api} />);
    await userEvent.click(await screen.findByRole("button", { name: "Correct values" }));
    const premium = screen.getByRole("textbox", { name: "Premium" });
    await userEvent.clear(premium);
    await userEvent.type(premium, "39000");
    await userEvent.click(screen.getByRole("button", { name: "Save corrections" }));
    expect(await screen.findByText("Corrected line.")).toBeInTheDocument();
    expect(screen.getByText(/corrected · read:/)).toHaveTextContent(/38.450.00/); // locale formatting
    expect(screen.getByRole("region", { name: "Corrections" })).toHaveTextContent("Anna Jensen");
    const post = fetchFn.mock.calls.find(([, init]) => init?.method === "POST")!;
    expect(JSON.parse(String(post[1]?.body))).toEqual({ by: "Anna Jensen", changes: [{ field: "premium", value: "39000" }] });
    localStorage.clear();
  });
});

describe("RunsPage", () => {
  it("lists the latest runs, each linking to its own page", async () => {
    const { api } = fakeService({
      "GET /api/info": INFO,
      "GET /api/runs": { runs: [run(), run({ id: "hippo-b", title: "b.pdf", task_short_id: null })] },
    });
    render(<RunsPage api={api} />);
    const table = await screen.findByRole("table", { name: "Runs" });
    expect(within(table).getByRole("link", { name: "b.pdf" })).toHaveAttribute("href", "/runs/hippo-b");
    expect(await within(table).findByRole("link", { name: "#by6f" })).toHaveAttribute("href", "http://localhost:3000/t/by6f");
    expect(within(table).getAllByText("New policies")).toHaveLength(2);
    expect(within(table).getAllByText("40-118-0233")).toHaveLength(2);
  });

  it("says when there are no runs yet", async () => {
    const { api } = fakeService({ "GET /api/runs": { runs: [] } });
    render(<RunsPage api={api} />);
    expect(await screen.findByText(/No runs yet/)).toBeInTheDocument();
  });
});

describe("pageFor", () => {
  it("picks the page from the path", () => {
    expect(pageFor("/runs/hippo-1").props).toMatchObject({ id: "hippo-1" });
    expect(pageFor("/runs/a%20b/").props).toMatchObject({ id: "a b" });
    expect(pageFor("/runs").type).toBe(RunsPage);
    expect(pageFor("/").type).not.toBe(RunsPage);
  });
});
