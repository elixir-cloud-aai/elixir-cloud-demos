#!/usr/bin/env python3
r"""Register the tools of a catalogue folder in a TRS-Filer instance.

Reads ``<payloads>/<tool id>/tool.json`` and
``<payloads>/<tool id>/<version id>/version.json`` (the layout of
``catalogue/nextflow/``) and adds what the instance lacks:

- ``GET /tools/{id}``: ``404`` adds the tool with ``PUT /tools/{id}``
  (``tool.json``, without versions); ``200`` keeps it, if organization,
  name and tool class are those of ``tool.json`` (else it stops: another
  tool has this id);
- ``GET /tools/{id}/versions/{version_id}``: ``200`` skips the version,
  ``404`` adds it with ``PUT /tools/{id}/versions/{version_id}``.

Existing tools and versions are never changed; the content of an existing
version isn't compared with the catalogue. Any other status (redirects
included, which are never followed), no answer at all, and any answer but
``200`` to a ``PUT`` stop the script (exit status 2) before the next
request; all payloads are read before the first request. Without
``--apply``, it only reads, anonymously, and prints what it would add (dry
run); where reads need a login, or for tools pending approval that only
their owner sees, the dry run differs from ``--apply``. With ``--apply``, it
needs an access token of the instance's identity provider in the environment
variable ``TRS_FILER_TOKEN``: TRS-Filer lets any authenticated user add
tools, who then owns them; adding versions to an existing tool needs its
owner or maintainer role. The token is sent only as a bearer token and never
printed. Every ``PUT`` is appended to the log file as two JSON lines: status
``null`` before the request, then the answer's status (0: no answer, the
change may have been made). An answer that takes longer than ``DEADLINE`` in
all counts as no answer. Running it again skips what is done. TRS-Filer's
``PUT`` replaces: run one registration per instance at a time.

Example (dry run)::

    python scripts/register_trs.py --payloads catalogue/nextflow \\
        --base-url https://trs.example.org/ga4gh/trs/v2
"""

import argparse
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import quote

TOKEN_VARIABLE = "TRS_FILER_TOKEN"
TIMEOUT = 60
# Longest time for one request and its whole answer, in seconds
DEADLINE = 300
# The clock of the deadline (replaceable in tests)
clock = time.monotonic

# (method, url, body or None, headers) -> (status, response text)
Transport = Callable[[str, str, bytes | None, dict[str, str]], tuple[int, str]]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Return redirects as HTTP errors instead of following them."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        """Follow no redirect, so that the 3xx reaches the caller."""
        return None


@dataclass
class ToolPayloads:
    """The payloads of one tool folder.

    Attributes:
        tool_id: The tool id (the folder name).
        tool: The payload of ``tool.json``.
        versions: Version id and payload of each ``version.json``.
    """

    tool_id: str
    tool: Any
    versions: list[tuple[str, Any]]


def load_tool(folder: Path) -> ToolPayloads:
    """Read and parse all payloads of a tool folder.

    Args:
        folder: The tool folder: ``tool.json`` and one folder per version.

    Returns:
        The payloads.

    Raises:
        OSError: If a file is missing or can't be read.
        ValueError: If a file isn't JSON.
    """
    versions = [
        (version.name, json.loads((version / "version.json").read_text()))
        for version in sorted(p for p in folder.iterdir() if p.is_dir())
    ]
    tool = json.loads((folder / "tool.json").read_text())
    return ToolPayloads(folder.name, tool, versions)


def urllib_transport(
    method: str, url: str, body: bytes | None, headers: dict[str, str]
) -> tuple[int, str]:
    """Send one HTTP request with urllib.

    Args:
        method: The HTTP method.
        url: The URL.
        body: The request body, if any.
        headers: The request headers.

    Returns:
        The status and the response text; HTTP errors are returned, not
        raised.

    Raises:
        TimeoutError: If the answer takes longer than ``DEADLINE`` in all
            (``TIMEOUT`` limits only each wait for data).
    """
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    # Redirects aren't followed: urllib would resend the token to the target
    opener = urllib.request.build_opener(_NoRedirect)
    deadline = clock() + DEADLINE
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            return int(response.status), _read(response, deadline)
    except urllib.error.HTTPError as error:
        return int(error.code), _read(error, deadline)


def _read(response: Any, deadline: float) -> str:
    """Read an answer in chunks until its end or the deadline."""
    chunks: list[bytes] = []
    while chunk := response.read(65536):
        chunks.append(chunk)
        if clock() > deadline:
            raise TimeoutError(f"no complete answer within {DEADLINE} s")
    return b"".join(chunks).decode(errors="replace")


# Fields that must agree before versions are added to an existing tool
IDENTITY_FIELDS = ("organization", "name", "toolclass.id")


def _field(document: Any, dotted: str) -> Any:
    """Return a (dotted) field of a JSON object, or ``None``."""
    for key in dotted.split("."):
        document = document.get(key) if isinstance(document, dict) else None
    return document


class UnexpectedResponseError(RuntimeError):
    """An answer that the registration doesn't expect."""


@dataclass
class Registrar:
    """Adds missing tools and versions to one TRS-Filer instance.

    Attributes:
        base_url: The TRS base URL, e.g. ``https://host/ga4gh/trs/v2``.
        apply: Whether to add (``True``) or only report (dry run).
        token: The bearer token; needed with ``apply``.
        transport: Sends the requests.
        log: Where changes are appended as JSON lines (with ``apply``).
        out: Where progress is printed.
    """

    base_url: str
    apply: bool
    token: str | None
    transport: Transport
    log: TextIO | None
    out: TextIO

    def _request(self, method: str, url: str, payload: Any = None) -> tuple[int, str]:
        """Send a request, with the token if there is one."""
        headers = {"Accept": "application/json"}
        body = None
        if payload is not None:
            body = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            return self.transport(method, url, body, headers)
        # urllib's URLError, timeouts, resets, and broken or cut answers
        except (OSError, ValueError, http.client.HTTPException) as error:
            return 0, f"no answer: {error!r}"

    def _get(self, url: str) -> Any:
        """Return the JSON of a resource, or ``None`` if it doesn't exist."""
        status, text = self._request("GET", url)
        if status == 404:
            return None
        if status == 200:
            try:
                document = json.loads(text)
            except ValueError:
                document = None
            # Anything but an object is unexpected, never "doesn't exist"
            if isinstance(document, dict):
                return document
        raise UnexpectedResponseError(f"GET {url}: {status} {text[:500]}")

    def _log(self, url: str, status: int | None) -> None:
        """Append one PUT record to the log (status ``None``: about to send)."""
        if self.log is None:
            return
        entry = {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "method": "PUT",
            "url": url,
            "status": status,
        }
        self.log.write(json.dumps(entry) + "\n")
        self.log.flush()

    def _put(self, url: str, payload: Any) -> None:
        """Add a resource, or say what would be added."""
        if not self.apply:
            print(f"would PUT {url}", file=self.out)
            return
        # The intent goes first, so a run cut during the PUT stays auditable;
        # a log that can't be written stops the run before any change
        try:
            self._log(url, None)
        except OSError as error:
            raise UnexpectedResponseError(f"can't write the log: {error}") from error
        status, text = self._request("PUT", url, payload)
        # Status 0: no answer; the change may have been made
        try:
            self._log(url, status)
        except OSError as error:
            raise UnexpectedResponseError(
                f"PUT {url}: {status}, outcome unknown to the log "
                f"(can't write it: {error}); check the resource"
            ) from error
        if status != 200:
            raise UnexpectedResponseError(f"PUT {url}: {status} {text[:500]}")
        print(f"added {url}", file=self.out)

    def register_tool(self, payloads: ToolPayloads) -> None:
        """Add a tool and its versions, as far as they are missing.

        Args:
            payloads: The payloads of the tool.
        """
        tool_url = f"{self.base_url}/tools/{quote(payloads.tool_id, safe='')}"
        existing = self._get(tool_url)
        if existing is None:
            self._put(tool_url, payloads.tool)
        else:
            # Versions go only into a tool that is the catalogue's one
            differing = [
                key
                for key in IDENTITY_FIELDS
                if _field(existing, key) != _field(payloads.tool, key)
            ]
            if differing:
                raise UnexpectedResponseError(
                    f"GET {tool_url}: another tool with this id "
                    f"(differs in {', '.join(differing)})"
                )
            print(f"exists  {tool_url}", file=self.out)
        for version_id, version in payloads.versions:
            url = f"{tool_url}/versions/{quote(version_id, safe='')}"
            if self._get(url) is not None:
                print(f"exists  {url}", file=self.out)
            else:
                self._put(url, version)


def main(
    argv: Sequence[str] | None = None,
    transport: Transport = urllib_transport,
    environ: dict[str, str] | None = None,
    out: TextIO = sys.stdout,
) -> int:
    """Register the tools of a payload folder.

    Args:
        argv: Command-line arguments (default: those of the process).
        transport: Sends the requests.
        environ: The environment (default: that of the process).
        out: Where progress is printed.

    Returns:
        The exit status: 0 if done, 1 on a usage error, 2 on an unexpected
        answer.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument(
        "--payloads", type=Path, required=True, help="folder of tool folders"
    )
    parser.add_argument(
        "--base-url", required=True, help="TRS base URL, ending in /ga4gh/trs/v2"
    )
    parser.add_argument(
        "--tool", action="append", default=[], help="only this tool id (repeatable)"
    )
    parser.add_argument(
        "--apply", action="store_true", help="add what is missing (default: dry run)"
    )
    parser.add_argument(
        "--log",
        type=Path,
        default=Path("trs-registration.log.jsonl"),
        help="change log (with --apply)",
    )
    args = parser.parse_args(argv)
    environ = dict(os.environ) if environ is None else environ
    token = environ.get(TOKEN_VARIABLE) or None
    if args.apply and token is None:
        print(f"--apply needs a token in {TOKEN_VARIABLE}", file=out)
        return 1
    try:
        parsed = urllib.parse.urlsplit(args.base_url)
        valid = parsed.scheme == "https" and bool(parsed.hostname)
    except ValueError:
        valid = False
    if not valid:
        print("--base-url must be an https URL", file=out)
        return 1
    try:
        folders = sorted(
            p for p in args.payloads.iterdir() if (p / "tool.json").is_file()
        )
    except OSError as error:
        print(f"can't read the payloads: {error}", file=out)
        return 1
    if args.tool:
        unknown = sorted(set(args.tool) - {p.name for p in folders})
        if unknown:
            print(f"unknown tools: {', '.join(unknown)}", file=out)
            return 1
        folders = [p for p in folders if p.name in args.tool]
    if not folders:
        print(f"no tools in {args.payloads}", file=out)
        return 1
    # Read every payload before the first request, so a broken file stops
    # nothing half-way
    try:
        tools = [load_tool(folder) for folder in folders]
    except (OSError, ValueError) as error:
        print(f"can't read the payloads: {error}", file=out)
        return 1
    try:
        log = args.log.open("a") if args.apply else None
    except OSError as error:
        print(f"can't open the log: {error}", file=out)
        return 1
    print(("APPLY" if args.apply else "DRY RUN") + f": {args.base_url}", file=out)
    # The dry run sends no token: it only reads
    registrar = Registrar(
        args.base_url.rstrip("/"),
        args.apply,
        token if args.apply else None,
        transport,
        log,
        out,
    )
    try:
        for payloads in tools:
            registrar.register_tool(payloads)
    except UnexpectedResponseError as error:
        print(f"stopped: {error}", file=out)
        return 2
    finally:
        if log is not None:
            log.close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
