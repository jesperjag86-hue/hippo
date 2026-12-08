"""Cover extractor node: parsed text -> what the policy covers, what it excludes, and
what an underwriter must check before storing it, via an LLM."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from ..params import render_prompt, require_llm_settings
from . import NodeOutput

if TYPE_CHECKING:
    from hyperparams import CoverParams


class PolicyCover(BaseModel):
    coverage_lines: list[str] = Field(default_factory=list, description="Each covered risk or coverage line, briefly")
    exclusions: list[str] = Field(default_factory=list, description="Each exclusion, briefly")
    issues: list[str] = Field(
        default_factory=list,
        description="Anything an underwriter must check before storing: non-standard clauses, missing or "
        "contradictory limits, unreadable parts. Empty if there is nothing.",
    )


def clean(items: list[str]) -> list[str]:
    """Stripped, without empty entries or repeats, in order."""
    return list(dict.fromkeys(s.strip() for s in items if s and s.strip()))


def extract_cover(parsed: dict, params: CoverParams, rt) -> NodeOutput:
    require_llm_settings(params)
    res = rt.call_llm(
        provider=params.provider,
        model=params.model,
        system=params.system_prompt,
        prompt=render_prompt(params.prompt, parsed["text"]),
        schema=PolicyCover,
    )
    out = res.output
    return NodeOutput(
        result={"coverage_lines": clean(out.coverage_lines), "exclusions": clean(out.exclusions),
                "issues": clean(out.issues)},
        input_tokens=res.input_tokens,
        output_tokens=res.output_tokens,
    )
