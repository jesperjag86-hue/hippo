"""Policy extractor node: parsed text -> the policy's key features (who, which policy,
the period, currency, sum insured, deductible, premium), via an LLM."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from ..params import render_prompt, require_llm_settings
from . import NodeOutput

if TYPE_CHECKING:
    from hyperparams import PolicyParams


class PolicyFeatures(BaseModel):
    insurer: str | None = Field(default=None, description="Who issues the policy, or null")
    policyholder: str | None = Field(default=None, description="Who is insured (the policyholder), or null")
    policy_number: str | None = Field(default=None, description="The policy number as printed, or null")
    line_of_business: str | None = Field(
        default=None,
        description="The kind of cover in English, e.g. 'commercial property: building', 'liability', "
        "'motor fleet', 'cargo', 'cyber', or null",
    )
    period_start: str | None = Field(default=None, description="Start of the period of insurance, YYYY-MM-DD, or null")
    period_end: str | None = Field(default=None, description="End of the period of insurance, YYYY-MM-DD, or null")
    currency: str | None = Field(default=None, description="ISO 4217 code, e.g. DKK, or null")
    sum_insured: float | None = Field(default=None, description="Total sum insured or limit of liability, or null")
    deductible: float | None = Field(default=None, description="Deductible per claim, or null")
    premium: float | None = Field(default=None, description="Annual premium before insurance taxes, or null")


def iso_date(value: str | None) -> str | None:
    """The value if it is a real YYYY-MM-DD date, else None."""
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError:
        return None


def currency_code(value: str | None) -> str | None:
    """'dkk ' -> 'DKK'; anything that is not three letters -> None."""
    code = (value or "").strip().upper()
    return code if len(code) == 3 and code.isalpha() else None


def extract_policy(parsed: dict, params: PolicyParams, rt) -> NodeOutput:
    require_llm_settings(params)
    res = rt.call_llm(
        provider=params.provider,
        model=params.model,
        system=params.system_prompt,
        prompt=render_prompt(params.prompt, parsed["text"]),
        schema=PolicyFeatures,
    )
    out = res.output.model_dump()
    out["period_start"], out["period_end"] = iso_date(out["period_start"]), iso_date(out["period_end"])
    out["currency"] = currency_code(out["currency"])
    return NodeOutput(result=out, input_tokens=res.input_tokens, output_tokens=res.output_tokens)
