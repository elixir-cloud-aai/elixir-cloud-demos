"""Tests for the registration of catalogue tools in TRS-Filer."""

import http.client
import http.server
import io
import json
import shutil
import threading
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import register_trs
from catalogue import CATALOGUE
from register_trs import Registrar, UnexpectedResponseError, main, urllib_transport

BASE = "https://trs.example.org/ga4gh/trs/v2"
TOOL = "nextflow-io-rnaseq-nf"
TOOL_URL = f"{BASE}/tools/{TOOL}"
VERSION_URL = f"{TOOL_URL}/versions/v2.4"


class FakeServer:
    """Answers requests from a table and records them."""

    def __init__(self, answers: dict[tuple[str, str], int | tuple[int, str]]) -> None:
        """Set the status (and text) per (method, url); others get 500."""
        self.answers = answers
        self.requests: list[tuple[str, str, Any, dict[str, str]]] = []

    def __call__(
        self, method: str, url: str, body: bytes | None, headers: dict[str, str]
    ) -> tuple[int, str]:
        """Record the request and answer it."""
        self.requests.append((method, url, json.loads(body) if body else None, headers))
        answer = self.answers.get((method, url), 500)
        if isinstance(answer, int):
            return answer, "answer"
        return answer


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
        (TOOL_URL, None),
        (TOOL_URL, 200),
        (VERSION_URL, None),
        (VERSION_URL, 200),
    ]
    assert "secret" not in out + log.read_text()


TOOL_JSON = json.dumps(
    json.loads((CATALOGUE / "nextflow" / TOOL / "tool.json").read_text())
)


def test_existing_tools_and_versions_are_skipped(
    payloads: Path, tmp_path: Path
) -> None:
    """Nothing that exists is changed."""
    server = FakeServer(
        {("GET", TOOL_URL): (200, TOOL_JSON), ("GET", VERSION_URL): (200, "{}")}
    )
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
    assert json.loads(log.read_text().splitlines()[-1])["status"] == 403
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


class _Handler(http.server.BaseHTTPRequestHandler):
    """Answers /ok with 200, /redirect with 302 to /ok, others with 404."""

    seen: list[tuple[str, str, str | None]] = []

    def _answer(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        _Handler.seen.append(
            (self.command, self.path, self.headers.get("Authorization"))
        )
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/ok")
            self.end_headers()
            return
        code, text = (200, b"fine") if self.path == "/ok" else (404, b"gone")
        self.send_response(code)
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text)

    do_GET = do_PUT = _answer

    def log_message(self, *args: Any) -> None:
        """Keep the test output clean."""


@pytest.fixture
def local_server() -> Iterator[str]:
    """A local HTTP server, for the real transport."""
    server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _Handler.seen = []
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_urllib_transport(local_server: str) -> None:
    """The transport returns status and text, also for HTTP errors."""
    headers = {"Authorization": "Bearer secret"}
    assert urllib_transport("PUT", f"{local_server}/ok", b"{}", headers) == (
        200,
        "fine",
    )
    assert urllib_transport("GET", f"{local_server}/x", None, {}) == (404, "gone")
    assert [s[0] for s in _Handler.seen] == ["PUT", "GET"]


def test_redirects_are_not_followed(local_server: str) -> None:
    """A redirect comes back as such, so the token isn't sent on."""
    headers = {"Authorization": "Bearer secret"}
    status, _ = urllib_transport("GET", f"{local_server}/redirect", None, headers)
    assert status == 302
    assert [s[1] for s in _Handler.seen] == ["/redirect"]


def test_payloads_are_read_before_any_request(payloads: Path) -> None:
    """A broken payload stops the run before the first request."""
    (payloads / TOOL / "v2.4" / "version.json").write_text("{")
    server = FakeServer({})
    status, out = _run(payloads, server, "--apply")
    assert status == 1
    assert "can't read the payloads" in out
    assert server.requests == []


def test_another_tool_with_the_id_stops(payloads: Path) -> None:
    """Versions never go into a tool that isn't the catalogue's one."""
    other = json.dumps({"organization": "someone", "toolclass": "x"})
    server = FakeServer({("GET", TOOL_URL): (200, other)})
    status, out = _run(payloads, server, "--apply")
    assert status == 2
    assert "differs in organization, name, toolclass.id" in out
    assert len(server.requests) == 1


def test_a_get_answer_that_is_no_json_stops(payloads: Path) -> None:
    """A 200 without JSON is unexpected."""
    server = FakeServer({("GET", TOOL_URL): (200, "<html>")})
    status, out = _run(payloads, server)
    assert status == 2
    assert f"stopped: GET {TOOL_URL}: 200 <html>" in out


def test_no_answer_to_a_put_is_logged_and_stops(payloads: Path, tmp_path: Path) -> None:
    """A PUT without an answer may have been applied: logged with status 0."""
    log = tmp_path / "log.jsonl"

    def transport(
        method: str, url: str, body: bytes | None, headers: dict[str, str]
    ) -> tuple[int, str]:
        if method == "GET":
            return 404, ""
        raise TimeoutError("timed out")

    out = io.StringIO()
    argv = ["--payloads", str(payloads), "--base-url", BASE, "--apply"]
    argv += ["--log", str(log)]
    environ = {"TRS_FILER_TOKEN": "t"}
    assert main(argv, transport=transport, environ=environ, out=out) == 2
    assert "no answer: TimeoutError('timed out')" in out.getvalue()
    assert json.loads(log.read_text().splitlines()[-1])["status"] == 0


def test_a_cut_answer_to_a_put_is_logged_and_stops(
    payloads: Path, tmp_path: Path
) -> None:
    """Broken HTTP answers count as no answer, as network errors do."""
    log = tmp_path / "log.jsonl"

    def transport(
        method: str, url: str, body: bytes | None, headers: dict[str, str]
    ) -> tuple[int, str]:
        if method == "GET":
            return 404, ""
        raise http.client.IncompleteRead(b"")

    out = io.StringIO()
    argv = ["--payloads", str(payloads), "--base-url", BASE, "--apply"]
    argv += ["--log", str(log)]
    environ = {"TRS_FILER_TOKEN": "t"}
    assert main(argv, transport=transport, environ=environ, out=out) == 2
    assert "IncompleteRead" in out.getvalue()
    assert json.loads(log.read_text().splitlines()[-1])["status"] == 0


@pytest.mark.parametrize("text", ["null", "[]"])
def test_a_get_answer_that_is_no_object_stops(payloads: Path, text: str) -> None:
    """A 200 with JSON that isn't an object never counts as missing."""
    server = FakeServer({("GET", TOOL_URL): (200, text)})
    status, out = _run(payloads, server, "--apply")
    assert status == 2
    assert all(r[0] == "GET" for r in server.requests)


def test_log_that_cant_be_opened(payloads: Path, tmp_path: Path) -> None:
    """An unusable log path is a usage error, before any request."""
    server = FakeServer({})
    log = tmp_path / "missing" / "log.jsonl"
    status, out = _run(payloads, server, "--apply", "--log", str(log))
    assert status == 1
    assert "can't open the log" in out
    assert server.requests == []


def test_a_missing_payload_folder(tmp_path: Path) -> None:
    """A payload folder that can't be listed is a usage error."""
    status, out = _run(tmp_path / "missing", FakeServer({}))
    assert status == 1
    assert "can't read the payloads" in out


def test_a_malformed_base_url(payloads: Path) -> None:
    """A base URL that urllib can't parse is a usage error."""
    out = io.StringIO()
    argv = ["--payloads", str(payloads), "--base-url", "https://[::1"]
    assert main(argv, transport=FakeServer({}), environ={}, out=out) == 1
    assert "--base-url" in out.getvalue()


def test_the_intent_is_logged_before_the_put(payloads: Path, tmp_path: Path) -> None:
    """Each PUT is logged before it is sent, so a cut run stays auditable."""
    log = tmp_path / "log.jsonl"
    seen: list[list[str]] = []

    def server(
        method: str, url: str, body: bytes | None, headers: dict[str, str]
    ) -> tuple[int, str]:
        if method == "PUT":
            seen.append(log.read_text().splitlines())
        return (404, "") if method == "GET" else (200, "")

    status = main(
        ["--payloads", str(payloads), "--base-url", BASE, "--apply", "--log", str(log)],
        transport=server,
        environ={"TRS_FILER_TOKEN": "secret"},
        out=io.StringIO(),
    )
    assert status == 0
    assert json.loads(seen[0][-1])["status"] is None
    assert json.loads(seen[0][-1])["url"] == TOOL_URL
    records = [json.loads(line) for line in log.read_text().splitlines()]
    assert [r["status"] for r in records] == [None, 200, None, 200]


def test_a_log_that_fails_after_a_put(payloads: Path, tmp_path: Path) -> None:
    """A log write that fails after a PUT stops with an unknown outcome."""

    class BrokenLog(io.StringIO):
        def write(self, text: str) -> int:
            if '"status": 200' in text:
                raise OSError("disk full")
            return super().write(text)

    server = FakeServer({("PUT", TOOL_URL): 200})
    registrar = Registrar(BASE, True, "secret", server, BrokenLog(), io.StringIO())
    with pytest.raises(UnexpectedResponseError, match="outcome unknown"):
        registrar._put(TOOL_URL, {})


def test_a_log_that_fails_before_a_put(payloads: Path) -> None:
    """A log that can't take the intent stops the run before the PUT."""

    class BrokenLog(io.StringIO):
        def write(self, text: str) -> int:
            raise OSError("disk full")

    server = FakeServer({})
    registrar = Registrar(BASE, True, "secret", server, BrokenLog(), io.StringIO())
    with pytest.raises(UnexpectedResponseError, match="can't write the log"):
        registrar._put(TOOL_URL, {})
    assert server.requests == []


def test_put_without_a_log() -> None:
    """A registrar without a log still adds."""
    server = FakeServer({("PUT", TOOL_URL): 200})
    Registrar(BASE, True, "secret", server, None, io.StringIO())._put(TOOL_URL, {})
    assert [r[0] for r in server.requests] == ["PUT"]


def test_a_slow_answer_is_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    """An answer that trickles in past the deadline counts as no answer."""

    class Trickle:
        status = 200

        def __enter__(self) -> "Trickle":
            return self

        def __exit__(self, *args: Any) -> None:
            pass

        def read(self, size: int = -1) -> bytes:
            return b"x"

    class Opener:
        def open(self, request: Any, timeout: float) -> Trickle:
            return Trickle()

    times = iter(range(0, 10_000, 30))
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a: Opener())
    monkeypatch.setattr(register_trs, "clock", lambda: next(times))
    with pytest.raises(TimeoutError):
        urllib_transport("GET", "https://x.example/", None, {})
