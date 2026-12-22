"""Tests for the registration of catalogue tools in TRS-Filer."""

import io
import json
import shutil
import urllib.error
from email.message import Message
from pathlib import Path
from typing import Any

import pytest

import register_trs
from catalogue import CATALOGUE
from register_trs import main, urllib_transport

BASE = "https://trs.example.org/ga4gh/trs/v2"
TOOL = "nextflow-io-rnaseq-nf"
TOOL_URL = f"{BASE}/tools/{TOOL}"
VERSION_URL = f"{TOOL_URL}/versions/v2.4"


class FakeServer:
    """Answers requests from a table and records them."""

    def __init__(self, answers: dict[tuple[str, str], int]) -> None:
        """Set the status per (method, url); unknown requests get 500."""
        self.answers = answers
        self.requests: list[tuple[str, str, Any, dict[str, str]]] = []

    def __call__(
        self, method: str, url: str, body: bytes | None, headers: dict[str, str]
    ) -> tuple[int, str]:
        """Record the request and answer it."""
        self.requests.append((method, url, json.loads(body) if body else None, headers))
        return self.answers.get((method, url), 500), "answer"


@pytest.fixture
def payloads(tmp_path: Path) -> Path:
    """A payload folder with one tool, copied from the catalogue."""
    shutil.copytree(CATALOGUE / "nextflow" / TOOL, tmp_path / "nextflow" / TOOL)
    (tmp_path / "nextflow" / "not-a-tool").mkdir()
    return tmp_path / "nextflow"


def _run(
    payloads: Path, server: FakeServer, *extra: str, token: str | None = "secret"
) -> tuple[int, str]:
    out = io.StringIO()
    environ = {} if token is None else {"TRS_FILER_TOKEN": token}
    argv = ["--payloads", str(payloads), "--base-url", BASE + "/", *extra]
    return main(argv, transport=server, environ=environ, out=out), out.getvalue()


def test_dry_run_only_reads(payloads: Path) -> None:
    """The dry run sends GETs without the token and says what it would add."""
    server = FakeServer({("GET", TOOL_URL): 404, ("GET", VERSION_URL): 404})
    status, out = _run(payloads, server)
    assert status == 0
    assert [r[0] for r in server.requests] == ["GET", "GET"]
    assert all("Authorization" not in r[3] for r in server.requests)
    assert f"would PUT {TOOL_URL}" in out
    assert f"would PUT {VERSION_URL}" in out
    assert "secret" not in out


def test_apply_adds_what_is_missing(payloads: Path, tmp_path: Path) -> None:
    """With --apply, missing tools and versions are added and logged."""
    log = tmp_path / "log.jsonl"
    server = FakeServer(
        {
            ("GET", TOOL_URL): 404,
            ("PUT", TOOL_URL): 200,
            ("GET", VERSION_URL): 404,
            ("PUT", VERSION_URL): 200,
        }
    )
    status, out = _run(payloads, server, "--apply", "--log", str(log))
    assert status == 0
    puts = [r for r in server.requests if r[0] == "PUT"]
    assert [r[1] for r in puts] == [TOOL_URL, VERSION_URL]
    assert puts[0][2]["versions"] == []
    assert puts[1][2]["descriptor_type"] == ["NFL"]
    assert puts[0][3]["Authorization"] == "Bearer secret"
    assert puts[0][3]["Content-Type"] == "application/json"
    entries = [json.loads(line) for line in log.read_text().splitlines()]
    assert [(e["url"], e["status"]) for e in entries] == [
        (TOOL_URL, 200),
        (VERSION_URL, 200),
    ]
    assert "secret" not in out + log.read_text()


def test_existing_tools_and_versions_are_skipped(
    payloads: Path, tmp_path: Path
) -> None:
    """Nothing that exists is changed."""
    server = FakeServer({("GET", TOOL_URL): 200, ("GET", VERSION_URL): 200})
    log = tmp_path / "log.jsonl"
    status, out = _run(payloads, server, "--apply", "--tool", TOOL, "--log", str(log))
    assert status == 0
    assert all(r[0] == "GET" for r in server.requests)
    assert out.count("exists") == 2
    assert log.read_text() == ""


def test_unexpected_get_stops(payloads: Path) -> None:
    """A status other than 200 or 404 stops before any change."""
    server = FakeServer({("GET", TOOL_URL): 401})
    status, out = _run(payloads, server, "--apply")
    assert status == 2
    assert f"stopped: GET {TOOL_URL}: 401" in out
    assert len(server.requests) == 1


def test_failed_put_stops_and_is_logged(payloads: Path, tmp_path: Path) -> None:
    """A PUT that isn't answered with 200 stops the run, after logging it."""
    log = tmp_path / "log.jsonl"
    server = FakeServer({("GET", TOOL_URL): 404, ("PUT", TOOL_URL): 403})
    status, out = _run(payloads, server, "--apply", "--log", str(log))
    assert status == 2
    assert "stopped: PUT" in out
    assert json.loads(log.read_text())["status"] == 403
    assert len(server.requests) == 2


def test_apply_needs_a_token(payloads: Path) -> None:
    """--apply without a token is a usage error."""
    status, out = _run(payloads, FakeServer({}), "--apply", token=None)
    assert status == 1
    assert "TRS_FILER_TOKEN" in out


def test_base_url_must_be_https(payloads: Path) -> None:
    """Tokens never go over plain HTTP."""
    out = io.StringIO()
    argv = ["--payloads", str(payloads), "--base-url", "http://trs.example.org"]
    assert main(argv, transport=FakeServer({}), environ={}, out=out) == 1
    assert "https" in out.getvalue()


def test_unknown_tool(payloads: Path) -> None:
    """--tool names tools of the payload folder only."""
    status, out = _run(payloads, FakeServer({}), "--tool", "nope")
    assert status == 1
    assert "unknown tools: nope" in out


def test_no_tools(tmp_path: Path) -> None:
    """An empty payload folder is a usage error."""
    status, out = _run(tmp_path, FakeServer({}))
    assert status == 1
    assert "no tools" in out


class _Response(io.BytesIO):
    status = 200


def test_urllib_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    """The transport returns status and text, also for HTTP errors."""
    seen: list[Any] = []

    def ok(request: Any, timeout: int) -> _Response:
        seen.append((request.get_method(), request.full_url, request.data, timeout))
        return _Response(b"fine")

    monkeypatch.setattr("urllib.request.urlopen", ok)
    assert urllib_transport("PUT", BASE, b"{}", {"A": "b"}) == (200, "fine")
    assert seen == [("PUT", BASE, b"{}", register_trs.TIMEOUT)]

    def error(request: Any, timeout: int) -> _Response:
        raise urllib.error.HTTPError(
            BASE, 404, "Not Found", Message(), io.BytesIO(b"gone")
        )

    monkeypatch.setattr("urllib.request.urlopen", error)
    assert urllib_transport("GET", BASE, None, {}) == (404, "gone")
