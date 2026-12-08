import { vi } from "vitest";
import type { ApiOptions, PolicyResponse } from "./api";

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

export function pdfFile(name = "policy.pdf", bytes = 20): File {
  return new File([new Uint8Array(bytes)], name, { type: "application/pdf" });
}

export function policyResponse(overrides: Partial<PolicyResponse> = {}): PolicyResponse {
  return {
    status: "ok",
    policy: {
      company: "",
      pdf_path: "policy.pdf",
      status: "ok",
      values: {
        policyholder: "Vesterhavets Byggeselskab A/S",
        policy_number: "40-118-0233",
        period_start: "2027-01-01",
        currency: "DKK",
        premium: 38450,
        broker_ref: "BR-77", // a key the UI does not know
        coverage_lines: ["Fire", "Storm"],
        exclusions: ["War"],
        issues: [],
        complete: true,
      },
      warnings: [],
      nodes: {},
    },
    steps: {
      parse: { status: "ok", cache: "miss", seconds: 1.2, input_tokens: 0, output_tokens: 0 },
      policy: { status: "ok", cache: "miss", seconds: 0.8, input_tokens: 100, output_tokens: 20 },
    },
    problems: [],
    ...overrides,
  };
}

/** API options whose fetch is a mock: /health answers ok, /policies answers with `policies`. */
export function mockApi(policies: (request: RequestInit | undefined) => Response | Promise<Response>): {
  api: ApiOptions;
  fetchFn: ReturnType<typeof vi.fn>;
} {
  const fetchFn = vi.fn(async (url: string | URL | Request, init?: RequestInit) => {
    if (String(url).endsWith("/health")) return jsonResponse({ status: "ok" });
    return policies(init);
  });
  return { api: { base: "/api", fetchFn: fetchFn as unknown as typeof fetch }, fetchFn };
}
