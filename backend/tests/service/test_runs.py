"""The service (service/, with database/ and integrations/): HIPPO inside Horizon. A fake pipeline and a fake Horizon:
no API is called, nothing leaves the test."""

from __future__ import annotations

import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from integrations.horizon import HttpAnswer
from service.multipart import parse_form
from integrations.pipeline import PipelineClient, PipelineDown, ReadFailed, result_line
from service.api import create_service
from service.settings import RunServiceSettings
from database import RunStore

PDF = b"%PDF-1.4 test policy"
READY = ("Vesterhavets Byggeselskab A/S: policy 40-118-0233 (commercial property: building), "
         "2027-01-01 to 2027-12-31, premium DKK 38,450.00. Ready to store in the administrative tool.")


def answer(status="ok", problems=(), **values):
    vals = dict(insurer="Tryg Forsikring A/S", policyholder="Vesterhavets Byggeselskab A/S",
                policy_number="40-118-0233", line_of_business="commercial property: building",
                period_start="2027-01-01", period_end="2027-12-31", currency="DKK", sum_insured=42000000.0,
                deductible=10000.0, premium=38450.0, coverage_lines=["Fire", "Storm"], exclusions=["War"],
                issues=[], complete=True)
    vals.update(values)
    return {
        "status": status,
        "policy": {"company": "", "pdf_path": "x.pdf", "status": status, "values": vals, "warnings": [], "nodes": {}},
        "steps": {"parse": {"status": "ok"}, "policy": {"status": "ok"}, "cover": {"status": "ok"},
                  "check": {"status": "ok"}},
        "problems": list(problems),
    }


class FakePipeline:
    """Answers each read with the next answer (the last one repeats); records the file names."""

    def __init__(self, *answers):
        self.answers = list(answers) or [answer()]
        self.read_names: list[str] = []

    def __call__(self, pdf, file_name):
        self.read_names.append(file_name)
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return a


class FakeHorizon:
    """Records the updates and answers like Horizon, with the card (and its number,
    shortId); set `down` to make it unreachable."""

    def __init__(self):
        self.calls: list[tuple[str, str, dict]] = []
        self.down = False
        self.cards: dict[str, str] = {}  # externalId -> shortId

    def __call__(self, method, url, body, api_key):
        if self.down:
            raise ConnectionError("Horizon is down")
        assert api_key == "hz_hippo"
        self.calls.append((method, url, body))
        external_id = body.get("externalId") or url.rsplit("/", 1)[-1]
        if method == "GET" and external_id not in self.cards:
            return HttpAnswer(404, '{"error": "Task not found"}')
        short = self.cards.setdefault(external_id, f"c{len(self.cards) + 1:03d}")
        return HttpAnswer(201 if method == "POST" else 200, json.dumps({"externalId": external_id, "shortId": short}))

    def updates(self, run_id):
        return [c[2] for c in self.calls if c[1].endswith(f"/api/v1/tasks/{run_id}")]


def settings(tmp_path: Path, **kw) -> RunServiceSettings:
    values = dict(
        database_url=f"sqlite:///{tmp_path}/data/runs.db",
        public_url="http://hippo.test",
        horizon_url="http://horizon.test",
        horizon_api_key="hz_hippo",
        horizon_public_url="http://board.test",
        inbox_token="secret",
        demo_mode=True,
        demo_control_token="demo",
        retry_seconds=(0,),
    )
    return RunServiceSettings(**{**values, **kw})


def multipart(files: list[tuple[str, bytes]], note: dict) -> tuple[bytes, str]:
    """Exactly how Horizon's mail handler builds its POST /inbox body (mailhandler/handler.py)."""
    boundary = f"----horizon{secrets.token_hex(12)}"
    out = b""
    for name, data in files:
        out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"{name}\"\r\n"
                f"Content-Type: application/pdf\r\n\r\n").encode() + data + b"\r\n"
    out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"note\"\r\n"
            f"Content-Type: application/json\r\n\r\n").encode() + json.dumps(note).encode() + b"\r\n"
    out += f"--{boundary}--\r\n".encode()
    return out, f"multipart/form-data; boundary={boundary}"


def mail(mail_id="m7"):
    return {"mail_id": mail_id, "from": "Anna <anna@broker.test>", "subject": "Three new policies",
            "url": f"http://mail.test/mails/{mail_id}"}


def deliver(client, files, note=None, token="secret"):
    body, content_type = multipart(files, note or mail())
    return client.post("/inbox", content=body, headers={"Content-Type": content_type, "Authorization": f"Bearer {token}"})


@pytest.fixture
def hippo(tmp_path):
    horizon, pipeline = FakeHorizon(), FakePipeline()
    api = create_service(settings(tmp_path), read=pipeline, send=horizon, start_worker=False)
    with TestClient(api) as client:
        yield client, api.state, horizon, pipeline


def test_one_mail_with_three_policies_gives_three_runs_each_with_its_own_card_and_link(hippo):
    client, state, horizon, pipeline = hippo
    for name in ("a.pdf", "b.pdf", "c.pdf"):  # the mail handler hands over one PDF per call
        # three different policies
        assert deliver(client, [(name, PDF + name.encode())]).json() == {"ok": True, "placed": [name]}
    state.worker.run_once(wait=True)

    runs = client.get("/api/runs?mail=m7").json()["runs"]
    assert sorted(r["title"] for r in runs) == ["a.pdf", "b.pdf", "c.pdf"]
    assert sorted(pipeline.read_names) == ["a.pdf", "b.pdf", "c.pdf"]
    for r in runs:
        post = next(c[2] for c in horizon.calls if c[0] == "POST" and c[2]["externalId"] == r["id"])
        assert post["status"] == "STAGED" and post["title"] == r["title"] and post["mailTask"] == "mail-m7"
        assert 'Received by mail from Anna <anna@broker.test>: "Three new policies".' in post["description"]
        running, ready = horizon.updates(r["id"])
        assert running == {"status": "RUNNING"}
        assert ready == {"status": "READY", "result": READY,
                         "resultUrl": f"http://hippo.test/runs/{r['id']}"}  # one card, one run
    assert len({r["id"] for r in runs}) == 3


def test_a_run_keeps_the_pipelines_whole_answer_and_its_pdf(hippo):
    client, state, *_ = hippo
    deliver(client, [("police 40-118-0233.pdf", PDF)])
    state.worker.run_once(wait=True)
    run_id = client.get("/api/runs").json()["runs"][0]["id"]

    r = client.get(f"/api/runs/{run_id}").json()
    assert r["status"] == "READY" and r["status_label"] == "Ready to store" and r["reads"] == 1
    assert r["answer"]["steps"]["parse"]["status"] == "ok" and r["answer"]["policy"]["values"]["premium"] == 38450.0
    assert r["source"]["mail_id"] == "m7" and r["error"] is None
    pdf = client.get(r["pdf_url"])
    assert pdf.content == PDF and pdf.headers["content-type"] == "application/pdf"
    assert client.get("/api/runs/hippo-nope").status_code == 404
    assert client.get("/api/info").json() == {"app": "HIPPO", "horizon_url": "http://board.test"}


def test_store_completes_the_card_once(hippo):
    client, state, horizon, _ = hippo
    deliver(client, [("a.pdf", PDF)])
    state.worker.run_once(wait=True)
    run_id = client.get("/api/runs").json()["runs"][0]["id"]

    assert client.post(f"/api/runs/{run_id}/store").json()["status"] == "STORED"
    assert client.post(f"/api/runs/{run_id}/store").json()["status"] == "STORED"  # twice is harmless
    state.horizon.flush()
    assert horizon.updates(run_id)[-1] == {"status": "DONE"}
    assert horizon.updates(run_id).count({"status": "DONE"}) == 1
    assert client.post(f"/api/runs/{run_id}/read-again").status_code == 409  # its card is completed


def test_read_again_reads_the_pdf_with_the_settings_now_and_updates_the_card(tmp_path):
    horizon = FakeHorizon()
    pipeline = FakePipeline(answer("partial", ["policy: no premium found"], premium=None), answer())
    api = create_service(settings(tmp_path), read=pipeline, send=horizon, start_worker=False)
    with TestClient(api) as client:
        deliver(client, [("a.pdf", PDF)])
        api.state.worker.run_once(wait=True)
        run_id = client.get("/api/runs").json()["runs"][0]["id"]
        first = client.get(f"/api/runs/{run_id}").json()
        assert first["result"]["summary"].endswith("premium unknown. policy: no premium found. Needs an underwriter's check.")

        assert client.post(f"/api/runs/{run_id}/read-again").json()["status"] == "STAGED"
        api.state.worker.run_once(wait=True)
        again = client.get(f"/api/runs/{run_id}").json()
        assert again["reads"] == 2 and again["result"]["summary"] == READY
    statuses = [u.get("status") for u in horizon.updates(run_id)]
    assert statuses == ["RUNNING", "READY", "RUNNING", "READY"]  # the card goes back to Running, then Ready


def test_a_failed_read_still_reaches_the_board_and_can_be_stored(tmp_path):
    for read_result, error in [
        (answer("failed", ["parse: LLAMA_CLOUD_API_KEY is not set"]), "parse: LLAMA_CLOUD_API_KEY is not set"),
        (ReadFailed("the pipeline refused the file (HTTP 502)"), "the pipeline refused the file (HTTP 502)"),
    ]:
        horizon = FakeHorizon()
        api = create_service(settings(tmp_path / error[:5]), read=FakePipeline(read_result), send=horizon,
                             start_worker=False)
        with TestClient(api) as client:
            deliver(client, [("a.pdf", PDF)])
            api.state.worker.run_once(wait=True)
            r = client.get("/api/runs").json()["runs"][0]
            assert r["error"] == error and r["status"] == "READY"
            assert horizon.updates(r["id"])[-1]["result"] == f"Could not read the PDF: {error}. Needs a manual check."
            assert client.post(f"/api/runs/{r['id']}/store").json()["status"] == "STORED"


def test_inbox_checks_the_token_and_the_files(hippo):
    client, state, horizon, _ = hippo
    assert deliver(client, [("a.pdf", PDF)], token="wrong").status_code == 401
    assert deliver(client, [("a.pdf", b"hello")]).status_code == 400  # not a PDF
    assert deliver(client, [("a.pdf", PDF)], note={"subject": "no id"}).status_code == 400
    assert deliver(client, []).status_code == 400
    r = client.post("/inbox", content=b"{}", headers={"Content-Type": "application/json", "Authorization": "Bearer secret"})
    assert r.status_code == 400
    assert deliver(client, [("../../etc/x.pdf", PDF)]).json()["placed"] == ["x.pdf"]
    assert client.get("/health").json()["status"] == "ok"


def test_inbox_is_off_without_a_token(tmp_path):
    api = create_service(settings(tmp_path, inbox_token=""), read=FakePipeline(), send=FakeHorizon(), start_worker=False)
    with TestClient(api) as client:
        assert deliver(client, [("a.pdf", PDF)]).status_code == 404


def test_updates_wait_while_horizon_is_down_and_go_out_in_order(hippo):
    client, state, horizon, _ = hippo
    horizon.down = True
    deliver(client, [("a.pdf", PDF)])
    state.worker.run_once(wait=True)
    assert horizon.calls == [] and client.get("/health").json()["outbox_pending"] == 3
    horizon.down = False
    state.horizon.flush()
    assert [c[2].get("status") for c in horizon.calls] == ["STAGED", "RUNNING", "READY"]


def test_without_horizon_nothing_is_reported(tmp_path):
    api = create_service(settings(tmp_path, horizon_url=""), read=FakePipeline(), send=FakeHorizon(), start_worker=False)
    with TestClient(api) as client:
        deliver(client, [("a.pdf", PDF)])
        api.state.worker.run_once(wait=True)
        assert client.get("/api/runs").json()["runs"][0]["status"] == "READY"
        assert client.get("/health").json() == {"status": "ok", "app": "HIPPO", "horizon": "not configured",
                                                "outbox_pending": 0, "paused": False}


def test_horizons_demo_controls(hippo, tmp_path):
    client, state, _, pipeline = hippo
    demo = {"x-demo-token": "demo"}
    assert client.get("/demo/status").status_code == 403
    assert client.post("/demo/pause", headers=demo).json()["paused"] is True
    deliver(client, [("a.pdf", PDF)])
    state.worker.run_once(wait=True)
    assert pipeline.read_names == []  # paused: waits
    assert client.post("/demo/resume", headers=demo).json() == {"app": "HIPPO", "paused": False, "open": 1}
    state.worker.run_once(wait=True)
    assert pipeline.read_names == ["a.pdf"]
    assert client.post("/demo/reset", headers=demo).json()["open"] == 0
    assert client.get("/api/runs").json() == {"runs": []}
    with state.store.engine.connect() as c:  # the PDFs are gone too
        assert c.execute(text("SELECT COUNT(*) FROM documents")).scalar() == 0

    off = create_service(settings(tmp_path / "off", demo_mode=False), read=FakePipeline(), send=FakeHorizon(),
                         start_worker=False)
    with TestClient(off) as c:
        assert c.get("/demo/status", headers=demo).status_code == 404


def test_a_run_shows_as_reading_only_once_its_read_starts(tmp_path):
    """One read at a time: the others stay waiting (Staging on the board), and a demo
    reset while they wait leaves nothing behind."""
    started, release = threading.Event(), threading.Event()

    def slow(pdf, file_name):
        started.set()
        release.wait(5)
        return answer()

    horizon = FakeHorizon()
    api = create_service(settings(tmp_path, read_workers=1), read=slow, send=horizon, start_worker=False)
    with TestClient(api) as client:
        deliver(client, [("a.pdf", PDF)])
        deliver(client, [("b.pdf", PDF)])
        api.state.worker.run_once()
        assert started.wait(5)
        status = {r["title"]: r["status"] for r in client.get("/api/runs").json()["runs"]}
        assert status == {"a.pdf": "RUNNING", "b.pdf": "STAGED"}  # b waits its turn
        api.state.worker.run_once()  # a second round doesn't queue b twice
        client.post("/demo/reset", headers={"x-demo-token": "demo"})
        release.set()
        api.state.worker._pool.shutdown(wait=True)
        assert client.get("/api/runs").json() == {"runs": []}
    reading = [c for c in horizon.calls if c[2] == {"status": "RUNNING"}]
    assert len(reading) == 1  # only a was ever reported as Running


def test_while_the_pipeline_cannot_be_reached_the_run_waits_and_is_tried_again(hippo):
    client, state, horizon, _ = hippo
    pipeline = FakePipeline(PipelineDown("the pipeline could not be reached"), answer())
    state.worker.read = pipeline
    deliver(client, [("a.pdf", PDF)])
    state.worker.run_once(wait=True)  # the pipeline is still starting
    r = client.get("/api/runs").json()["runs"][0]
    assert r["status"] == "STAGED" and r["error"] is None and r["reads"] == 0
    state.worker.run_once(wait=True)  # next round: it is up
    r = client.get(f"/api/runs/{r['id']}").json()
    assert r["status"] == "READY" and r["error"] is None and r["reads"] == 1
    assert [u.get("status") for u in horizon.updates(r["id"])] == ["RUNNING", "RUNNING", "READY"]


def with_settings(a, settings_hash):
    return {**a, "settings": {"hash": settings_hash, "params": {"policy": {"model": settings_hash}}}}


def test_every_read_is_kept_with_the_settings_that_made_it(tmp_path):
    pipeline = FakePipeline(with_settings(answer("partial", ["policy: no premium found"], premium=None), "aaaa"),
                            with_settings(answer(), "bbbb"))
    api = create_service(settings(tmp_path), read=pipeline, send=FakeHorizon(), start_worker=False)
    with TestClient(api) as client:
        deliver(client, [("a.pdf", PDF)])
        api.state.worker.run_once(wait=True)
        run_id = client.get("/api/runs").json()["runs"][0]["id"]
        client.post(f"/api/runs/{run_id}/read-again")
        api.state.worker.run_once(wait=True)

        r = client.get(f"/api/runs/{run_id}").json()
        assert [(h["number"], h["outcome"], h["settings_hash"]) for h in r["history"]] == [(1, "partial", "aaaa"), (2, "ok", "bbbb")]
        assert "premium unknown" in r["history"][0]["result"]["summary"]
        assert r["history"][1]["result"]["summary"] == READY
        assert r["reads"] == 2 and r["settings_hash"] == "bbbb"
        assert r["answer"]["policy"]["values"]["premium"] == 38450.0 and "settings" not in r["answer"]  # the latest
        with api.state.store.engine.connect() as c:  # the settings are stored with each read
            rows = c.execute(text("SELECT number, settings FROM reads ORDER BY number")).all()
        assert [(n, s if isinstance(s, dict) else json.loads(s)) for n, s in rows] == [
            (1, {"policy": {"model": "aaaa"}}), (2, {"policy": {"model": "bbbb"}})]


def test_the_same_pdf_is_stored_once_and_all_its_runs_are_found(hippo):
    client, state, *_ = hippo
    deliver(client, [("a.pdf", PDF)], note=mail("m1"))
    deliver(client, [("again.pdf", PDF)], note=mail("m2"))  # the same PDF in another mail
    deliver(client, [("other.pdf", b"%PDF-other")], note=mail("m3"))
    state.worker.run_once(wait=True)
    runs = client.get("/api/runs").json()["runs"]
    sha = next(r["pdf_sha256"] for r in runs if r["title"] == "a.pdf")
    same = client.get(f"/api/runs?pdf={sha}").json()["runs"]
    assert sorted(r["title"] for r in same) == ["a.pdf", "again.pdf"]
    with state.store.engine.connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM documents")).scalar() == 2
    assert client.get(same[0]["pdf_url"]).content == PDF


def test_run_results_has_a_row_per_read_with_the_values_as_columns(hippo):
    client, state, *_ = hippo
    deliver(client, [("a.pdf", PDF)])
    state.worker.run_once(wait=True)
    run_id = client.get("/api/runs").json()["runs"][0]["id"]
    client.post(f"/api/runs/{run_id}/read-again")
    state.worker.run_once(wait=True)
    client.post(f"/api/runs/{run_id}/store")
    with state.store.engine.connect() as c:
        rows = c.execute(text(
            "SELECT run_id, file_name, read_number, policyholder, policy_number, period_start, period_end, currency, "
            "sum_insured, deductible, premium, outcome, run_status, latest, mail_subject FROM run_results "
            "ORDER BY read_number")).all()
    row = ("Vesterhavets Byggeselskab A/S", "40-118-0233", "2027-01-01", "2027-12-31", "DKK", 42000000.0, 10000.0, 38450.0)
    assert [tuple(r) for r in rows] == [
        (run_id, "a.pdf", 1, *row, "ok", "STORED", 0, "Three new policies"),
        (run_id, "a.pdf", 2, *row, "ok", "STORED", 1, "Three new policies"),
    ]


def test_the_runs_survive_a_restart_of_the_service(tmp_path):
    first = create_service(settings(tmp_path), read=FakePipeline(), send=FakeHorizon(), start_worker=False)
    with TestClient(first) as client:
        deliver(client, [("a.pdf", PDF)])
        first.state.worker.run_once(wait=True)
    again = create_service(settings(tmp_path), read=FakePipeline(), send=FakeHorizon(), start_worker=False)
    with TestClient(again) as client:
        (r,) = client.get("/api/runs").json()["runs"]
        assert r["status"] == "READY" and r["reads"] == 1 and client.get(r["pdf_url"]).content == PDF


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="set TEST_DATABASE_URL to a PostgreSQL database")
def test_postgresql(tmp_path):
    """The same flow on PostgreSQL (e.g. TEST_DATABASE_URL=postgresql://hippo:...@localhost:5434/hippo_test).
    Empties the database first: never point it at real data."""
    url = os.environ["TEST_DATABASE_URL"]
    RunStore(url).reset()
    api = create_service(settings(tmp_path, database_url=url), read=FakePipeline(with_settings(answer(), "cccc")),
                         send=FakeHorizon(), start_worker=False)
    with TestClient(api) as client:
        deliver(client, [("a.pdf", PDF)])
        api.state.worker.run_once(wait=True)
        r = client.get("/api/runs").json()["runs"][0]
        client.post(f"/api/runs/{r['id']}/read-again")
        api.state.worker.run_once(wait=True)
        assert client.get(f"/api/runs/{r['id']}").json()["settings_hash"] == "cccc"
        assert client.get(r["pdf_url"]).content == PDF
        with api.state.store.engine.connect() as c:
            row = c.execute(text("SELECT premium, currency, latest FROM run_results WHERE read_number = 2")).one()
        assert (float(row.premium), row.currency, row.latest) == (38450.0, "DKK", True)
    RunStore(url).reset()


def test_each_run_knows_the_number_of_its_card_in_horizon(hippo):
    client, state, horizon, _ = hippo
    deliver(client, [("a.pdf", PDF)])
    deliver(client, [("b.pdf", PDF)])
    state.worker.run_once(wait=True)
    runs = {r["title"]: r for r in client.get("/api/runs").json()["runs"]}
    assert {t: r["task_short_id"] for t, r in runs.items()} == {
        t: horizon.cards[r["id"]] for t, r in runs.items()}  # the number Horizon shows on the card
    with state.store.engine.connect() as c:
        row = c.execute(text("SELECT task_short_id, file_name FROM run_results WHERE run_id = :id"),
                        {"id": runs["a.pdf"]["id"]}).one()
    assert row == (horizon.cards[runs["a.pdf"]["id"]], "a.pdf")


def test_card_numbers_of_older_runs_are_asked_from_horizon(hippo):
    client, state, horizon, _ = hippo
    deliver(client, [("a.pdf", PDF)])
    deliver(client, [("gone.pdf", PDF)])
    state.worker.run_once(wait=True)
    a, gone = sorted(client.get("/api/runs").json()["runs"], key=lambda r: r["title"])
    with state.store.engine.begin() as c:  # as if made before HIPPO stored the numbers
        c.execute(text("UPDATE runs SET task_short_id = NULL"))
    del horizon.cards[gone["id"]]  # this card no longer exists in Horizon
    assert state.horizon.fill_in_card_numbers() == 1
    assert client.get(f"/api/runs/{a['id']}").json()["task_short_id"] == horizon.cards[a["id"]]
    assert client.get(f"/api/runs/{gone['id']}").json()["task_short_id"] is None
    assert horizon.calls[-1][0] == "GET"


def test_an_older_database_gets_the_new_columns_and_keeps_its_data(tmp_path):
    url = f"sqlite:///{tmp_path}/old.db"
    store = RunStore(url)
    store.add("a.pdf", PDF, mail())
    with store.engine.begin() as c:  # the database as an older version of HIPPO left it
        c.execute(text("DROP VIEW run_results"))
        c.execute(text("DROP TABLE alembic_version"))  # from before Alembic
        c.execute(text("DROP INDEX ix_runs_task_short_id"))
        c.execute(text("ALTER TABLE runs DROP COLUMN task_short_id"))
    newer = RunStore(url)
    (run,) = newer.latest()
    assert run.title == "a.pdf" and run.task_short_id is None
    newer.set_task_short_id(run.id, "by6f")
    assert newer.get(run.id).task_short_id == "by6f"


def test_the_result_is_json_with_the_summary_values_and_problems(tmp_path):
    a = answer("partial", ["check: not found in the policy: premium"], premium=None, complete=False)
    pipeline = FakePipeline(a)
    api = create_service(settings(tmp_path), read=pipeline, send=FakeHorizon(), start_worker=False)
    with TestClient(api) as client:
        deliver(client, [("a.pdf", PDF)])
        api.state.worker.run_once(wait=True)
        r = client.get("/api/runs").json()["runs"][0]
        assert r["result"] == {
            "summary": "Vesterhavets Byggeselskab A/S: policy 40-118-0233 (commercial property: building), "
                       "2027-01-01 to 2027-12-31, premium unknown. check: not found in the policy: premium. "
                       "Needs an underwriter's check.",
            "outcome": "partial",
            "values": a["policy"]["values"],
            "problems": ["check: not found in the policy: premium"],
            "error": None,
        }
        assert r["history"][0]["result"] == r["result"]
        with api.state.store.engine.connect() as c:  # queryable in SQL; the view has the summary as text
            assert c.execute(text("SELECT json_extract(result, '$.values.currency') FROM reads")).scalar() == "DKK"
            assert c.execute(text("SELECT summary FROM run_results")).scalar() == r["result"]["summary"]


def test_a_failed_read_has_its_error_in_the_result(tmp_path):
    api = create_service(settings(tmp_path), read=FakePipeline(ReadFailed("the pipeline refused the file (x)")),
                         send=FakeHorizon(), start_worker=False)
    with TestClient(api) as client:
        deliver(client, [("a.pdf", PDF)])
        api.state.worker.run_once(wait=True)
        result = client.get("/api/runs").json()["runs"][0]["result"]
    assert result == {"summary": "Could not read the PDF: the pipeline refused the file (x). Needs a manual check.",
                      "outcome": "failed", "values": {}, "problems": [], "error": "the pipeline refused the file (x)"}


def test_result_line():
    assert result_line(answer()) == (READY, None)
    assert result_line(answer("partial"))[0].endswith("DKK 38,450.00. Some values could not be read. Needs an underwriter's check.")
    assert result_line(answer(issues=["Clause 14 is not standard"]))[0].endswith(
        "DKK 38,450.00. Clause 14 is not standard. Needs an underwriter's check.")
    assert result_line(answer(policyholder=None, policy_number=None, line_of_business=None, period_start=None,
                              period_end=None, currency=None))[0] == (
        "Policyholder unknown: policy number unknown, premium 38,450.00. Ready to store in the administrative tool.")
    line, error = result_line(answer("failed", ["parse: not a PDF"]))
    assert line == "Could not read the PDF: parse: not a PDF. Needs a manual check." and error == "parse: not a PDF"


def test_settings_come_from_environment_variables():
    s = RunServiceSettings.from_env({"PORT": "8002", "DEMO_MODE": "true", "PIPELINE_TIMEOUT": "30",
                                     "DATABASE_URL": "postgresql://hippo:pw@db:5432/hippo", "RETRY_SECONDS": "1,2", "HORIZON_URL": ""})
    assert (s.port, s.demo_mode, s.pipeline_timeout, s.retry_seconds) == (8002, True, 30.0, (1, 2))
    assert s.database_url == "postgresql://hippo:pw@db:5432/hippo"
    assert s.horizon_url == "" and not s.horizon_configured
    assert RunServiceSettings(public_url="http://x/").run_url("hippo-1") == "http://x/runs/hippo-1"


def test_parse_form_reads_the_mail_handlers_body():
    body, content_type = multipart([("a.pdf", PDF), ("b.pdf", b"%PDF-2")], mail())
    form = parse_form(body, content_type)
    assert form.files == [("a.pdf", PDF), ("b.pdf", b"%PDF-2")]
    assert json.loads(form.fields["note"])["mail_id"] == "m7"
    with pytest.raises(ValueError):
        parse_form(b"{}", "application/json")


def test_pipeline_client_posts_the_pdf_and_explains_failures():
    seen = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["path"], seen["name"] = self.path, self.headers["X-Filename"]
            seen["body"] = self.rfile.read(int(self.headers["Content-Length"]))
            status, body = self.server.reply  # type: ignore[attr-defined]
            self.send_response(status)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = PipelineClient(RunServiceSettings(pipeline_url=f"http://127.0.0.1:{server.server_port}/"))
    try:
        server.reply = (200, json.dumps(answer()).encode())  # type: ignore[attr-defined]
        assert client(PDF, "a b.pdf")["status"] == "ok"
        assert seen == {"path": "/policies", "name": "a%20b.pdf", "body": PDF}
        for reply, message in [
            ((400, b'{"detail": "The body is not a PDF"}'), r"refused the file \(The body is not a PDF\)"),
            ((502, b"bad gateway"), r"refused the file \(HTTP 502\)"),
            ((200, b"not json"), "did not answer with JSON"),
            ((200, b'{"x": 1}'), "did not return a policy"),
        ]:
            server.reply = reply  # type: ignore[attr-defined]
            with pytest.raises(ReadFailed, match=message):
                client(PDF, "a.pdf")
    finally:
        server.shutdown()
    with pytest.raises(PipelineDown, match="could not be reached"):
        PipelineClient(RunServiceSettings(pipeline_url="http://127.0.0.1:9", pipeline_timeout=2))(PDF, "a.pdf")


# ---- HIPPO: corrections, and the stored policies other apps look up ----
def ready_run(client, state, name="a.pdf", data=PDF):
    deliver(client, [(name, data)])
    state.worker.run_once(wait=True)
    return next(r for r in client.get("/api/runs").json()["runs"] if r["title"] == name)["id"]


def records(client, value, token="secret"):
    return client.get(f"/api/records?value={value}", headers={"Authorization": f"Bearer {token}"})


def test_a_correction_keeps_the_read_and_updates_the_card(hippo):
    client, state, horizon, _ = hippo
    state.worker.read = FakePipeline(answer("partial", ["check: not found in the policy: premium"], premium=None,
                                            complete=False))
    run_id = ready_run(client, state)

    body = {"by": "Anna Jensen", "changes": [{"field": "premium", "value": "38.450,00"},
                                             {"field": "coverage_lines", "value": "Fire\nStorm\n\nTheft"}]}
    r = client.post(f"/api/runs/{run_id}/corrections", json=body).json()
    assert r["corrected"]["values"]["premium"] == 38450.0
    assert r["corrected"]["values"]["coverage_lines"] == ["Fire", "Storm", "Theft"]
    assert r["corrected"]["values"]["complete"] is True  # checked again with the pipeline's check step
    assert r["corrected"]["read_values"] == {"premium": None, "coverage_lines": ["Fire", "Storm"]}
    assert r["card_line"] == READY
    assert r["result"]["values"]["premium"] is None  # the read is kept as it was
    assert [c["field"] for c in r["corrections"]] == ["premium", "coverage_lines"]
    assert r["corrections"][0]["corrected_by"] == "Anna Jensen"
    state.horizon.flush()
    assert horizon.updates(run_id)[-1]["result"] == READY

    again = client.post(f"/api/runs/{run_id}/corrections", json={**body, "changes": body["changes"][:1]}).json()
    assert len(again["corrections"]) == 2  # the same value again: nothing new


@pytest.mark.parametrize("change,message", [
    ({"field": "issues", "value": "x"}, "cannot be corrected"),
    ({"field": "premium", "value": "a lot"}, "not an amount"),
    ({"field": "period_end", "value": "31.12.2027"}, "not a date"),
])
def test_corrections_that_cannot_be_made(hippo, change, message):
    client, state, *_ = hippo
    run_id = ready_run(client, state)
    r = client.post(f"/api/runs/{run_id}/corrections", json={"by": "Anna", "changes": [change]})
    assert r.status_code == 400 and message in r.json()["detail"]
    assert client.post(f"/api/runs/{run_id}/corrections", json={"changes": [change]}).status_code == 400  # no name
    client.post(f"/api/runs/{run_id}/store")
    stored = client.post(f"/api/runs/{run_id}/corrections", json={"by": "Anna", "changes": [{"field": "premium", "value": 1}]})
    assert stored.status_code == 409


def test_stored_policies_are_found_by_policy_number_with_their_corrections(hippo):
    client, state, *_ = hippo
    run_id = ready_run(client, state)
    def stored_records():
        return [r for r in records(client, "40-118-0233").json()["records"] if r["source"] == "stored"]

    assert stored_records() == []  # read, not stored yet (demo mode: the demo register knows it too)
    client.post(f"/api/runs/{run_id}/corrections", json={"by": "Anna", "changes": [{"field": "premium", "value": 39000}]})
    client.post(f"/api/runs/{run_id}/store", json={"by": "Anna"})

    body = records(client, "40-118-0233").json()
    assert body["app"] == "HIPPO" and body["field"] == "policy_number"
    stored = stored_records()
    assert len(stored) == 1 and stored[0]["premium"] == 39000.0 and stored[0]["run_id"] == run_id
    assert stored[0]["stored_by"] == "Anna"
    assert records(client, "40-118-0233", token="wrong").status_code == 401


def test_in_demo_mode_the_register_answers_for_hiros_sample_invoices(tmp_path):
    for demo, expected in [(True, 1), (False, 0)]:
        api = create_service(settings(tmp_path / str(demo), demo_mode=demo), read=FakePipeline(), send=FakeHorizon(),
                             start_worker=False)
        with TestClient(api) as client:
            found = records(client, "CYB-55871-07").json()["records"]
            assert len(found) == expected
            if demo:
                assert found[0]["premium"] == 2150.0 and found[0]["source"] == "demo register"
            assert records(client, "AVB-339201").json()["records"] == []  # not in HIPPO: HIRO says so


def test_records_are_off_without_a_token(tmp_path):
    api = create_service(settings(tmp_path, inbox_token=""), read=FakePipeline(), send=FakeHorizon(), start_worker=False)
    with TestClient(api) as client:
        assert records(client, "40-118-0233").status_code == 404


def test_a_policy_marked_as_handled_is_not_a_stored_policy(tmp_path):
    api = create_service(settings(tmp_path, demo_mode=False), read=FakePipeline(ReadFailed("broken")),
                         send=FakeHorizon(), start_worker=False)
    with TestClient(api) as client:
        run_id = ready_run(client, api.state)
        client.post(f"/api/runs/{run_id}/store")
        assert records(client, "40-118-0233").json()["records"] == []


def test_accuracy_per_field(hippo):
    client, state, *_ = hippo
    a = ready_run(client, state, "a.pdf", PDF + b"a")
    b = ready_run(client, state, "b.pdf", PDF + b"b")
    client.post(f"/api/runs/{a}/corrections", json={"by": "Anna", "changes": [{"field": "deductible", "value": 5000}]})
    client.post(f"/api/runs/{a}/store")
    client.post(f"/api/runs/{b}/store")
    assert client.get("/api/accuracy").json() == {
        "stored_runs": 2, "corrected_runs": 1,
        "fields": [{"field": "deductible", "corrected_runs": 1, "right_pct": 50.0}]}
