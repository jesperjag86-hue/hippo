"""Hyperparameters: one frozen class per node; the defaults are the values used.

Parsing: LlamaParse (LLAMA_CLOUD_API_KEY in .env). The policy's key features and its
cover: Gemini (GEMINI_API_KEY in .env). With a key from a Google project without
billing this runs on Gemini's free tier. Free-tier prompts and responses may be used
by Google to improve its products and read by human reviewers; Google says not to
send confidential or personal data there, and to use the paid tier for services
offered to users in the EEA, Switzerland or the UK. Use a paid key for real policies.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ParseParams:
    engine: str = "llamaparse"  # "llamaparse" (LlamaCloud, key in .env) or "pymupdf" (local)
    ocr: bool = True
    result_type: str | None = "markdown"  # llamaparse: "markdown" or "text"
    # llamaparse tier, credits per page: "fast" 1 (no AI model, text-layer PDFs),
    # "cost_effective" 3, "agentic" 10, "agentic_plus" 25. Credit = $0.0015 (pay as you go).
    tier: str | None = "fast"
    tier_version: str | None = "latest"  # pin a dated version (e.g. "2026-01-08") for stable results
    language: str | None = None  # llamaparse: e.g. "en", "da"; None = LlamaParse default


@dataclass(frozen=True)
class PolicyParams:
    provider: str = "gemini"  # "gemini" or "anthropic" (Claude); API keys in .env
    model: str = "gemini-3.5-flash-lite"  # free tier 15 RPM / 500 per day
    system_prompt: str = """\
You are an underwriting assistant. You read one insurance policy document (a policy schedule, certificate or renewal) and extract its key features, so they can be stored in the insurer's administrative tool.

Return:
- insurer: who issues the policy; policyholder: who is insured (the company or person named as policyholder).
- policy_number: as printed.
- line_of_business: the kind of cover in English, whatever the policy's language, for example "commercial property: building", "commercial property: contents", "business interruption", "liability", "motor: van", "motor fleet", "cargo", "workers' compensation", "cyber".
- period_start and period_end: the period of insurance.
- currency: the ISO 4217 code the policy is written in (for example DKK, SEK, GBP). "kr." on a Danish policy is DKK.
- sum_insured: the total sum insured or limit of liability (the highest one if there are several sub-limits).
- deductible: the deductible (excess, selvrisiko, självrisk) per claim.
- premium: the annual premium before insurance taxes.

Write dates as YYYY-MM-DD (numeric dates are day-first unless the year comes first) and amounts as plain numbers with a dot as decimal separator (1.234,56 becomes 1234.56; 12 500,00 becomes 12500.00). Use null for anything the policy does not state; never guess.
"""
    prompt: str = "<policy>\n{text}\n</policy>"  # {text} = the parsed policy text


@dataclass(frozen=True)
class CoverParams:
    provider: str = "gemini"  # "gemini" or "anthropic" (Claude); API keys in .env
    model: str = "gemini-3.5-flash-lite"  # list output: a Gemini model, not Gemma
    system_prompt: str = """\
You are an underwriting assistant. You read one insurance policy document and list what it covers and what it excludes.

Return:
- coverage_lines: each covered risk or coverage line, in order, a few words each in the policy's own terms (for example "Fire", "Storm", "Theft", "Product liability").
- exclusions: each exclusion, a few words each.
- issues: anything an underwriter must check before the policy is stored: a clause that does not match a standard clause, a missing or contradictory limit or deductible, an unusual condition, or a part of the document that could not be read. Empty when the policy is complete and clear.

Use the policy's own wording, shortened; never add cover or exclusions the policy does not state.
"""
    prompt: str = "<policy>\n{text}\n</policy>"  # {text} = the parsed policy text


@dataclass(frozen=True)
class CheckParams:
    min_period_days: int = 28  # shorter: probably a misread date (short-term policies are rare)
    max_period_days: int = 550  # longer than about 18 months: check it
    required: tuple[str, ...] = ("policyholder", "policy_number", "period_start", "period_end", "currency", "premium")


@dataclass(frozen=True)
class RunSettings:
    max_concurrency: int = 8
    # Requests per minute per model, at or below your free-tier limits
    # (https://aistudio.google.com/rate-limit). One call per PDF per LLM step.
    llm_requests_per_minute: dict[str, float] = field(default_factory=lambda: {
        "gemini-3.5-flash-lite": 15,
        "gemini-3.1-flash-lite": 15,
    })
    llm_default_requests_per_minute: float = 10.0  # models not listed above
    llm_retries: int = 5  # retries with growing waits on 429 "too many requests" / server errors


@dataclass(frozen=True)
class PipelineConfig:
    parse: ParseParams = field(default_factory=ParseParams)
    policy: PolicyParams = field(default_factory=PolicyParams)
    cover: CoverParams = field(default_factory=CoverParams)
    check: CheckParams = field(default_factory=CheckParams)
    run: RunSettings = field(default_factory=RunSettings)
