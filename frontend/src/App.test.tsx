import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { App } from "./App";
import { jsonResponse, mockApi, pdfFile, policyResponse } from "./test-helpers";

async function upload(files: File[]) {
  const user = userEvent.setup({ applyAccept: false });
  await user.upload(screen.getByTestId("file-input"), files);
}

describe("App", () => {
  it("shows the Howden name in the header", () => {
    render(<App api={mockApi(() => jsonResponse(policyResponse())).api} />);
    expect(screen.getByRole("banner")).toHaveTextContent("Howden");
    expect(screen.getByRole("heading", { name: "Policy reader" })).toBeInTheDocument();
  });

  it("shows the server as ready", async () => {
    render(<App api={mockApi(() => jsonResponse(policyResponse())).api} />);
    expect(await screen.findByText("Server ready")).toBeInTheDocument();
  });

  it("shows every extracted value, whatever its key, and the lists", async () => {
    render(<App api={mockApi(() => jsonResponse(policyResponse())).api} />);
    await upload([pdfFile("police.pdf")]);
    const card = await screen.findByRole("article", { name: "Result for police.pdf" });
    expect(await within(card).findByText("Policy number")).toBeInTheDocument();
    expect(within(card).getAllByText("ok")[0]).toHaveClass("badge-ok");
    expect(within(card).getByText("40-118-0233")).toBeInTheDocument();
    expect(within(card).getByText("Broker ref")).toBeInTheDocument(); // a key the UI does not know
    expect(within(card).getByText(/38.450.00/)).toBeInTheDocument();
    expect(within(card).getByRole("list", { name: "Coverage lines" })).toHaveTextContent("FireStorm");
    expect(within(card).getByRole("status", { name: "Every key feature found and consistent" })).toBeInTheDocument();
    expect(within(card).getByText("Steps (2)")).toBeInTheDocument();
  });

  it("shows partial results with their problems and the issues to check", async () => {
    const base = policyResponse();
    const partial = policyResponse({
      status: "partial",
      problems: ["check: not found in the policy: premium"],
      policy: { ...base.policy, values: { ...base.policy.values, issues: ["Clause 14 is not standard"], complete: false } },
    });
    render(<App api={mockApi(() => jsonResponse(partial)).api} />);
    await upload([pdfFile()]);
    expect(await screen.findByText("partial")).toHaveClass("badge-partial");
    expect(screen.getByRole("list", { name: "Problems" })).toHaveTextContent("not found in the policy: premium");
    expect(screen.getByRole("list", { name: "Issues" })).toHaveTextContent("Clause 14 is not standard");
    expect(screen.getByRole("status", { name: "Key features missing or inconsistent" })).toBeInTheDocument();
  });

  it("shows the API's error message", async () => {
    render(<App api={mockApi(() => jsonResponse({ detail: "The body is not a PDF" }, 400)).api} />);
    await upload([pdfFile("fake.pdf")]);
    expect(await screen.findByRole("alert")).toHaveTextContent("The body is not a PDF");
  });

  it("rejects non-PDFs and too-large files before sending", async () => {
    const { api, fetchFn } = mockApi(() => jsonResponse(policyResponse()));
    render(<App api={api} maxUploadMb={1} />);
    await upload([new File(["hi"], "notes.txt", { type: "text/plain" }), pdfFile("big.pdf", 2 * 1024 * 1024)]);
    const list = await screen.findByRole("alert", { name: "Rejected files" });
    expect(list).toHaveTextContent("notes.txt: not a PDF");
    expect(list).toHaveTextContent("big.pdf: larger than 1.0 MB");
    expect(fetchFn.mock.calls.filter(([url]) => String(url).endsWith("/policies"))).toHaveLength(0);
  });

  it("sends several files one after another", async () => {
    let inFlight = 0;
    let maxInFlight = 0;
    const { api } = mockApi(async () => {
      inFlight += 1;
      maxInFlight = Math.max(maxInFlight, inFlight);
      await new Promise((r) => setTimeout(r, 20));
      inFlight -= 1;
      return jsonResponse(policyResponse());
    });
    render(<App api={api} />);
    await upload([pdfFile("a.pdf"), pdfFile("b.pdf"), pdfFile("c.pdf")]);
    await waitFor(() => expect(screen.getAllByText(/^Done in/)).toHaveLength(3));
    expect(maxInFlight).toBe(1);
  });
});
