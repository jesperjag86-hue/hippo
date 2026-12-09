from __future__ import annotations

import json
import shutil
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

import hyperparams
from hyperparams import PipelineConfig
from main import build_graph, policy_graph
from pipeline import app
from pipeline.cache import Cache
from pipeline.llm import RateLimiter
from pipeline.nodes.parse import parse_pdf
from pipeline.runtime import Runtime


def local_parse() -> hyperparams.ParseParams:
    """PyMuPDF on the PDF's text layer: tests never call LlamaCloud."""
    return hyperparams.ParseParams(engine="pymupdf", ocr=False, result_type=None, tier=None, tier_version=None)


def unlimited(cfg: PipelineConfig) -> PipelineConfig:
    """cfg without the LLM rate limit: the mocked API answers instantly (the limiter has its own test)."""
    return replace(cfg, run=replace(cfg.run, llm_requests_per_minute={}, llm_default_requests_per_minute=0))


def get_config() -> PipelineConfig:
    """The configuration in hyperparams.py for tests: local PyMuPDF parsing and no LLM
    rate limit. LLM calls go to the mocked Gemini SDK (``mock_gemini``)."""
    return unlimited(replace(hyperparams.PipelineConfig(), parse=local_parse()))


def run_pipeline(cfg: PipelineConfig, **kwargs) -> dict:
    """Build main.build_graph for cfg and run it."""
    return app.run(build_graph, cfg, **kwargs)


def run_one(pdf: Path, cfg: PipelineConfig, tmp_path: Path) -> dict:
    """Run the per-policy graph on one PDF and return its handoff payload."""
    graph = policy_graph(cfg)
    rt = Runtime(cache=Cache(tmp_path / ".cache"), limiter=RateLimiter(0))
    run_dir = tmp_path / ".run" / "r"
    graph.invoke(
        {"pdf_path": str(pdf), "company": pdf.parent.name, "run_dir": str(run_dir)},
        config={"configurable": {"runtime": rt}},
    )
    return json.loads((run_dir / pdf.parent.name / pdf.stem / "handoff.json").read_text())


def policy_text(pdf: Path) -> str:
    """The text the pipeline's local parser produces for a PDF (what the LLM is sent)."""
    return parse_pdf(str(pdf), local_parse()).result["text"].strip()


class GeminiAPIMock:
    """Mock for ``google.genai.Client``: ``client.models.generate_content`` finds which
    known policy is in the prompt and replies like Gemini would: the policy step (its
    schema has policy_number) gets the answer file, the cover step (coverage_lines) the
    sample's cover. Everything else in the pipeline (GeminiLLM included) runs for real.
    ``calls`` holds each request's kwargs."""

    def __init__(self, *data_dirs: Path, delay: float = 0.0):
        self.delay = delay
        self.calls: list[dict] = []
        self._lock = threading.Lock()
        self.answers: list[tuple[str, dict, dict]] = []  # (text, answer file, cover)
        self.add(*data_dirs)
        self.client_class = mock.MagicMock(name="genai.Client")
        self.client_class.return_value.models.generate_content.side_effect = self.generate_content

    def add(self, *data_dirs: Path) -> None:
        """Learn the policies (and answer files) in more folders."""
        from dummy_data.policies import policy_specs

        covers = {s.filename: s.cover for s in policy_specs()}
        for d in data_dirs:
            for pdf in sorted(Path(d).glob("*/*.pdf")):
                if pdf.with_suffix(".json").is_file():
                    answer = json.loads(pdf.with_suffix(".json").read_text())
                    self.answers.append((policy_text(pdf), answer, covers.get(pdf.name, {})))

    @property
    def models_used(self) -> set[str]:
        return {c["model"] for c in self.calls}

    def generate_content(self, *, model, contents, config=None):
        with self._lock:
            self.calls.append({"model": model, "contents": contents, "config": config})
        if self.delay:
            time.sleep(self.delay)
        matches = [(answer, cover) for text, answer, cover in self.answers if text and text in contents]
        if not matches:
            raise AssertionError("Gemini mock: the prompt contains none of the known policies")
        answer, cover = matches[0]
        schema = (getattr(config, "response_json_schema", None) or {}).get("properties", {})
        reply = cover if "coverage_lines" in schema else answer
        usage = SimpleNamespace(prompt_token_count=100, candidates_token_count=20, thoughts_token_count=0)
        return SimpleNamespace(text=json.dumps(reply), usage_metadata=usage, prompt_feedback=None)


@pytest.fixture
def mock_gemini(monkeypatch, sample_data):
    """Mock the Gemini SDK for this test: no network, no real key. Answers for the
    sample policies; call ``mock_gemini.add(folder)`` for other policies."""
    api = GeminiAPIMock(sample_data)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr("google.genai.Client", api.client_class)
    return api


@pytest.fixture(autouse=True)
def no_api_keys(monkeypatch):
    """Tests never reach LlamaCloud, Claude or Gemini: without keys the real clients refuse to start."""
    for name in ("LLAMA_CLOUD_API_KEY", "ANTHROPIC_API_KEY", "LLAMA_CLOUD_BASE_URL",
                 "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]  # the project root (backend/tests/conftest.py)


@pytest.fixture(scope="session")
def sample_data(tmp_path_factory) -> Path:
    """The synthetic sample policies, generated once per test session (.data/ is not in
    the repository)."""
    from dummy_data import make_all

    data = tmp_path_factory.mktemp("sample_data")
    make_all(data)
    return data


@pytest.fixture
def workdir(tmp_path, sample_data):
    """A copy of the sample policies plus empty .run and .cache."""
    data = tmp_path / ".data"
    shutil.copytree(sample_data, data)
    return {"data": data, "runs": tmp_path / ".run", "cache": tmp_path / ".cache", "root": tmp_path}
