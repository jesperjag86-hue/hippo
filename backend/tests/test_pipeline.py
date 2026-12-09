"""The pipeline: steps, cache, hyperparameters, evaluation (mocked Gemini: no API calls)."""

from __future__ import annotations

import dataclasses
import json
import time
from dataclasses import replace

import pytest

import hyperparams
from dummy_data.policies import make_bulk, policy_specs
from main import build_graph
from pipeline.app import AppSettings, cli, load_config
from pipeline.handoff import HandoffPayload
from pipeline.hashing import cache_key
from pipeline.nodes.check import check_policy
from pipeline.nodes.cover import clean
from pipeline.nodes.policy import currency_code, iso_date
from tests.conftest import get_config, run_one, run_pipeline


# ---- steps ----
def test_every_sample_matches_its_answer_file(tmp_path, mock_gemini, sample_data):
    pdfs = sorted(sample_data.glob("*/*.pdf"))
    assert len(pdfs) == len(policy_specs())
    for pdf in pdfs:
        values = run_one(pdf, get_config(), tmp_path)["values"]
        expected = json.loads(pdf.with_suffix(".json").read_text())
        assert {k: values.get(k) for k in expected} == expected, pdf.name


def test_cover_lists_come_from_the_cover_step(tmp_path, mock_gemini, sample_data):
    spec = next(s for s in policy_specs() if s.cover["issues"])
    payload = run_one(sample_data / spec.folder / spec.filename, get_config(), tmp_path)
    assert payload["values"]["coverage_lines"] == spec.cover["coverage_lines"]
    assert payload["values"]["issues"] == spec.cover["issues"]
    assert payload["status"] == "ok" and payload["warnings"] == []  # issues are for the underwriter, not failures
    assert payload["values"]["complete"] is True


@pytest.mark.parametrize("raw,iso", [("2027-01-01", "2027-01-01"), ("01.01.2027", None), ("", None), (None, None),
                                     ("2027-02-30", None)])
def test_dates_must_be_real_iso_dates(raw, iso):
    assert iso_date(raw) == iso


def test_currency_codes():
    assert currency_code(" dkk ") == "DKK" and currency_code("kr.") is None and currency_code(None) is None


def test_cover_lists_are_cleaned():
    assert clean([" Fire ", "", "Fire", "Storm"]) == ["Fire", "Storm"]


def features(**kw):
    base = dict(insurer="I", policyholder="P", policy_number="1", line_of_business="cargo",
                period_start="2027-01-01", period_end="2027-12-31", currency="DKK",
                sum_insured=1_000_000.0, deductible=5_000.0, premium=1_000.0)
    return {**base, **kw}


@pytest.mark.parametrize("kw,complete,warning", [
    ({}, True, None),
    ({"premium": None}, False, "not found in the policy: premium"),
    ({"period_end": "2026-12-31"}, False, "ends"),
    ({"period_end": "2027-01-10"}, False, "only 9 days"),
    ({"period_end": "2029-01-01"}, False, "more than 550"),
    ({"deductible": 2_000_000.0}, False, "above the sum insured"),
    ({"premium": 0.0}, False, "the premium is 0.00"),
])
def test_check_rules(kw, complete, warning):
    out = check_policy(features(**kw), hyperparams.CheckParams(), None).result
    assert out["complete"] is complete
    if warning:
        assert any(warning in w for w in out["warnings"]), out["warnings"]
    else:
        assert out["warnings"] == []


def test_check_with_nothing_found():
    out = check_policy({k: None for k in features()}, hyperparams.CheckParams(), None).result
    assert out["complete"] is None


def test_broken_pdf_is_recorded_not_raised(tmp_path, mock_gemini):
    bad = tmp_path / "data" / "x" / "broken.pdf"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"%PDF-1.4 not really")
    payload = run_one(bad, get_config(), tmp_path)
    assert payload["status"] == "failed"
    assert payload["nodes"]["parse"]["status"] == "error"
    assert payload["nodes"]["policy"]["status"] == "skipped"


# ---- runs and cache ----
def test_second_run_is_all_hits_and_no_llm_calls(workdir, mock_gemini):
    cfg = get_config()
    first = run_pipeline(cfg, data_dir=workdir["data"], run_root=workdir["runs"], cache_root=workdir["cache"])
    calls = len(mock_gemini.calls)
    second = run_pipeline(cfg, data_dir=workdir["data"], run_root=workdir["runs"], cache_root=workdir["cache"])
    assert first["summary"]["cache_misses"] > 0 and first["summary"]["llm_calls"] == calls
    assert second["summary"]["cache_misses"] == 0 and second["summary"]["llm_calls"] == 0
    assert len(mock_gemini.calls) == calls


def test_changing_cover_params_reruns_only_cover(workdir, mock_gemini):
    cfg = get_config()
    run_pipeline(cfg, data_dir=workdir["data"], run_root=workdir["runs"], cache_root=workdir["cache"])
    edited = replace(cfg, cover=replace(cfg.cover, system_prompt=cfg.cover.system_prompt + " Be brief."))
    record = run_pipeline(edited, data_dir=workdir["data"], run_root=workdir["runs"], cache_root=workdir["cache"])
    for r in record["results"]:
        assert r["cache"] == {"parse": "hit", "policy": "hit", "cover": "miss", "check": "hit"}


def test_run_folder_and_evaluation(workdir, mock_gemini):
    record = run_pipeline(get_config(), evaluate=True, data_dir=workdir["data"], run_root=workdir["runs"],
                          cache_root=workdir["cache"])
    run_dir = workdir["runs"] / record["run_dir"].split("/")[-1]
    assert {"run.json", "summary.md", "summary.csv", "graph.png", "graph.mmd"} <= {p.name for p in run_dir.iterdir()}
    one = run_dir / "tryg_forsikring" / "policy_40-118-0233"
    assert {"1_parse.md", "2_policy.json", "3_cover.json", "4_check.json", "handoff.json", "eval.json"} <= {
        p.name for p in one.iterdir()}
    score = record["score"]
    assert score["with_answer_file"] == len(policy_specs())
    assert score["all_keys_correct"] == len(policy_specs())  # the mock answers with the answer files


def test_parallel_runs_and_a_broken_pdf_fails_alone(tmp_path, mock_gemini):
    data = tmp_path / "data"
    make_bulk(data, 8)
    (data / "bulk_co" / "broken.pdf").write_bytes(b"%PDF-1.4 broken")
    mock_gemini.add(data)
    mock_gemini.delay = 0.2
    cfg = replace(get_config(), run=replace(get_config().run, max_concurrency=8))
    t0 = time.perf_counter()
    record = run_pipeline(cfg, data_dir=data, run_root=tmp_path / ".run", cache_root=tmp_path / ".cache")
    assert time.perf_counter() - t0 < 8 * 2 * 0.2  # 16 LLM calls of 0.2 s, not one after another
    assert record["summary"]["pdfs"] == 9 and record["summary"]["failed"] == 1
    for r in record["results"]:
        HandoffPayload.model_validate(r["policy"])


# ---- hyperparameters ----
def test_default_config_flags_nothing(workdir, mock_gemini):
    record = run_pipeline(get_config(), data_dir=workdir["data"], run_root=workdir["runs"], cache_root=workdir["cache"])
    assert record["params_check"] == {"unused": {}, "not_run": []}


def test_strict_cli_exits_2_on_unused(workdir, mock_gemini, monkeypatch, capsys):
    cfg = get_config()
    flagged = replace(cfg, parse=replace(cfg.parse, language="da"))  # a LlamaParse option with pymupdf
    monkeypatch.setattr(hyperparams, "PipelineConfig", lambda: flagged)
    args = ["--strict", "--data", str(workdir["data"]), "--runs", str(workdir["runs"]), "--cache", str(workdir["cache"])]
    assert cli(build_graph, hyperparams, args, AppSettings(env_file=str(workdir["root"] / "none.env"))) == 2
    assert "parse.language" in capsys.readouterr().err


def test_every_field_is_part_of_the_cache_key():
    for section in ("parse", "policy", "cover", "check"):
        base = getattr(hyperparams.PipelineConfig(), section)
        key = cache_key(base, {"pdf_sha256": "a" * 64})
        for f in dataclasses.fields(base):
            value = getattr(base, f.name)
            new = (not value if isinstance(value, bool) else value + 1 if isinstance(value, int)
                   else (*value, "x") if isinstance(value, tuple) else f"{value}_changed")
            assert cache_key(replace(base, **{f.name: new}), {"pdf_sha256": "a" * 64}) != key, f"{section}.{f.name}"


def test_prompt_without_text_placeholder_fails_per_pdf(workdir, mock_gemini):
    cfg = get_config()
    broken = replace(cfg, policy=replace(cfg.policy, prompt="no placeholder"))
    record = run_pipeline(broken, data_dir=workdir["data"], run_root=workdir["runs"], cache_root=workdir["cache"])
    assert all(r["status"] == "partial" for r in record["results"])
    assert all(any("{text}" in e for e in r["errors"]) for r in record["results"])


def test_load_config_is_the_class_defaults():
    cfg = load_config(hyperparams)
    assert cfg == hyperparams.PipelineConfig()
    assert cfg.policy.provider == cfg.cover.provider == "gemini"
