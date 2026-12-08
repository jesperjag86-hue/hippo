"""The pipeline's HTTP API (python main.py --serve): one PDF in, its key features out."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from main import build_graph
from pipeline.app import AppSettings
from pipeline.server import create_app
from tests.conftest import get_config


@pytest.fixture
def client(mock_gemini):
    return TestClient(create_app(build_graph, get_config(), AppSettings(max_upload_mb=1)))


def post(client, data: bytes, name: str = "policy.pdf", content_type: str = "application/pdf"):
    return client.post("/policies", content=data, headers={"Content-Type": content_type, "X-Filename": name})


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_upload_returns_the_policy_and_its_settings(client, sample_data):
    pdf = sample_data / "lansforsakringar" / "policy_TRA-002214.pdf"
    r = post(client, pdf.read_bytes(), "f%C3%B6rs%C3%A4kring.pdf")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["problems"] == []
    assert body["policy"]["pdf_path"] == "försäkring.pdf"
    values = body["policy"]["values"]
    assert (values["policy_number"], values["premium"], values["currency"]) == ("TRA-002214", 19600.0, "SEK")
    assert set(body["steps"]) == {"parse", "policy", "cover", "check"}
    assert len(body["settings"]["hash"]) == 16 and "policy" in body["settings"]["params"]


def test_rejects_non_pdf_and_too_large(client):
    assert post(client, b"%PDF-1.4", content_type="multipart/form-data").status_code == 415
    assert post(client, b"hello").status_code == 400
    assert post(client, b"%PDF" + b"0" * (2 * 1024 * 1024)).status_code == 413


def test_broken_pdf_reports_failure(client):
    body = post(client, b"%PDF-1.4 broken").json()
    assert body["status"] == "failed" and body["problems"]
