#!/usr/bin/env python3
"""Steps of the scatter/gather demo, and its TES tasks.

The demo reads input shards (FASTA files) that sit at several sites and
are served over https:

1. ``summarise``: one task per shard counts its bytes, sequences, bases and
   G/C bases and computes its SHA-256 checksum (the scatter step);
2. ``gather``: combines the summaries per site and in total;
3. ``report``: writes the result as a Markdown report.

The Nextflow workflow ``main.nf`` runs these steps. ``tasks`` writes the
scatter step as plain GA4GH TES tasks instead, one JSON file per shard, for
a client such as the GA4GH SDK command line; their summaries come back in the
task logs, so the tasks need no output storage.

It needs only the Python standard library, so that any Python image can run
it.
"""

import argparse
import csv
import hashlib
import json
import re
import sys
import urllib.parse
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

# Python image of the tasks: multi-arch index digest on Amazon ECR Public (no
# Docker Hub rate limit); the same as in ``nextflow.config`` (tests check it)
DEFAULT_IMAGE = (
    "public.ecr.aws/docker/library/python:3.13.18-slim"
    "@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534"
)
TASK_DIR = "/data"
TAG_PIPELINE = "gateway.pipeline"
# Space for the shard: without it, a TES uses its own default (TESK: 0.1 GB)
DISK_GB = 1.0
COUNTS = ("bytes", "sequences", "bases", "gc")
CHUNK = 1 << 20
_WHITESPACE = b" \t\r\v\f"

# Labels end up in file names, task names and command lines: keep them plain.
# Sites have no dots, so "<site>.<name>" names a shard without ambiguity
_SITE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_SHA256 = re.compile(r"[0-9a-f]{64}")

Summary = dict[str, Any]


@dataclass(frozen=True)
class Shard:
    """An input shard of the sheet.

    Attributes:
        site: Label of the site that holds the shard.
        url: https URL of the shard.
        name: File name of the shard (last part of the URL path).
        sha256: Expected SHA-256 checksum (lower case), if known.
    """

    site: str
    url: str
    name: str
    sha256: str | None


def _check(pattern: re.Pattern[str], value: str, what: str) -> str:
    """Return ``value`` if it matches ``pattern`` in full.

    Args:
        pattern: Allowed form.
        value: Value to check.
        what: Name of the value, for the error message.

    Returns:
        The value.

    Raises:
        ValueError: If the value doesn't match.
    """
    if not pattern.fullmatch(value):
        raise ValueError(f"invalid {what} {value!r}")
    return value


def _check_sha256(value: str) -> str:
    """Normalise and check a SHA-256 checksum.

    Args:
        value: Checksum as hex digits.

    Returns:
        The checksum in lower case.
    """
    return _check(_SHA256, value.strip().lower(), "SHA-256 checksum")


# --- step 1 -----------------------------------------------------------------


def summarise_fasta(
    path: Path, site: str, name: str, expected_sha256: str | None = None
) -> Summary:
    """Summarise one FASTA shard.

    Args:
        path: Path of the shard.
        site: Label of the site that holds it.
        name: Name of the shard.
        expected_sha256: Checksum the shard must have, if given.

    Returns:
        ``site``, ``name``, ``bytes``, ``sha256``, ``sequences``, ``bases``
        and ``gc`` (G and C bases, either case).

    Raises:
        ValueError: If a label or checksum is invalid, the shard isn't FASTA
            (no header, data before the first header, no bases) or its
            checksum differs from the expected one.
    """
    _check(_SITE, site, "site")
    _check(_NAME, name, "shard name")
    expected = _check_sha256(expected_sha256) if expected_sha256 else None
    digest = hashlib.sha256()
    size = sequences = bases = gc = 0
    # Read in chunks, so that a long unwrapped sequence line needs no more
    # memory than a chunk; a line may span chunks
    line_start, in_header = True, False
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
            size += len(chunk)
            parts = chunk.split(b"\n")
            for idx, part in enumerate(parts):
                if line_start and part.startswith(b">"):
                    sequences += 1
                    in_header = True
                if not in_header:
                    seq = part.translate(None, _WHITESPACE)
                    if seq and not sequences:
                        raise ValueError(
                            f"{name}: sequence data before the first header"
                        )
                    bases += len(seq)
                    gc += sum(seq.count(base) for base in b"GCgc")
                if idx < len(parts) - 1:
                    line_start, in_header = True, False
                else:
                    line_start = line_start and not part
    if not sequences:
        raise ValueError(f"{name}: no sequence header, not a FASTA file")
    if not bases:
        raise ValueError(f"{name}: no bases")
    sha256 = digest.hexdigest()
    if expected and sha256 != expected:
        raise ValueError(f"{name}: checksum {sha256} differs from {expected}")
    return {
        "site": site,
        "name": name,
        "bytes": size,
        "sha256": sha256,
        "sequences": sequences,
        "bases": bases,
        "gc": gc,
    }


# --- step 2 -----------------------------------------------------------------


def load_summary(text: str) -> Summary:
    """Read a shard summary from step 1's output or a task's log.

    Args:
        text: Output whose last non-empty line is the summary as JSON.

    Returns:
        The summary.

    Raises:
        ValueError: If there is no summary, or it lacks a field, has a field
            of the wrong type or impossible counts.
    """
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise ValueError("no summary in the output")
    try:
        summary = json.loads(lines[-1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"summary is not JSON: {exc}") from None
    if not isinstance(summary, dict):
        raise ValueError("summary is not a JSON object")
    for key in ("site", "name", "sha256"):
        if not isinstance(summary.get(key), str):
            raise ValueError(f"summary lacks the text field {key!r}")
    _check(_SITE, summary["site"], "site")
    _check(_NAME, summary["name"], "shard name")
    _check(_SHA256, summary["sha256"], "SHA-256 checksum")
    for key in COUNTS:
        value = summary.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"summary field {key!r} is not a count")
    if summary["gc"] > summary["bases"]:
        raise ValueError("summary has more G/C bases than bases")
    return {key: summary[key] for key in ("site", "name", "sha256", *COUNTS)}


def _zero() -> dict[str, int]:
    """Return empty totals."""
    return dict.fromkeys(("shards", *COUNTS), 0)


def _add(totals: dict[str, int], summary: Summary) -> None:
    """Add a shard summary to totals.

    Args:
        totals: Totals to update.
        summary: Shard summary.
    """
    totals["shards"] += 1
    for key in COUNTS:
        totals[key] += summary[key]


def gather(
    summaries: Iterable[Summary],
    expect: int | None = None,
    shards_expected: Iterable[Shard] | None = None,
) -> dict[str, Any]:
    """Combine shard summaries per site and in total.

    Args:
        summaries: Summaries of step 1.
        expect: Number of shards there must be, if given.
        shards_expected: Shards of the sheet, if given: the summaries must be
            of exactly these shards.

    Returns:
        ``shards`` (sorted by site and name), ``sites`` (totals per site) and
        ``total``.

    Raises:
        ValueError: If there is no shard, a file name comes twice, the number
            of shards differs from ``expect``, or the shards differ from
            ``shards_expected``.
    """
    shards = sorted(summaries, key=lambda s: (s["site"], s["name"]))
    if not shards:
        raise ValueError("no shard summaries")
    if expect is not None and len(shards) != expect:
        raise ValueError(f"expected {expect} shard summaries, got {len(shards)}")
    sites: dict[str, dict[str, int]] = {}
    total = _zero()
    names = set()
    for summary in shards:
        if summary["name"] in names:
            raise ValueError(f"shard {summary['name']} comes twice")
        names.add(summary["name"])
        _add(sites.setdefault(summary["site"], _zero()), summary)
        _add(total, summary)
    if shards_expected is not None:
        want = {(s.site, s.name) for s in shards_expected}
        have = {(s["site"], s["name"]) for s in shards}
        if want != have:
            missing = ", ".join(f"{s}.{n}" for s, n in sorted(want - have)) or "-"
            extra = ", ".join(f"{s}.{n}" for s, n in sorted(have - want)) or "-"
            raise ValueError(
                f"summaries don't match the sheet: missing {missing}; "
                f"not in the sheet {extra}"
            )
    return {"shards": shards, "sites": sites, "total": total}


def load_gathered(text: str) -> dict[str, Any]:
    """Read the result of step 2 for the report.

    Every shard summary is checked again and the totals are computed anew,
    so a hand-made or damaged file can't put other content into the report.

    Args:
        text: ``gathered.json`` as step 2 writes it.

    Returns:
        The gathered result.

    Raises:
        ValueError: If the text isn't such a result.
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"gathered result is not JSON: {exc}") from None
    shards = data.get("shards") if isinstance(data, dict) else None
    if not isinstance(shards, list):
        raise ValueError("gathered result has no list of shards")
    return gather(load_summary(json.dumps(shard)) for shard in shards)


# --- step 3 -----------------------------------------------------------------


def _gc(totals: dict[str, Any]) -> str:
    """Format the G/C share of totals.

    Args:
        totals: A shard summary or totals with ``bases`` and ``gc``.

    Returns:
        The share in percent, or ``-`` without bases.
    """
    if not totals["bases"]:
        return "-"
    return f"{100 * totals['gc'] / totals['bases']:.2f} %"


def render_report(gathered: dict[str, Any]) -> str:
    """Write the gathered result as a Markdown report.

    Args:
        gathered: Result of ``gather``.

    Returns:
        The report.
    """
    lines = [
        "# Scatter/gather report",
        "",
        "## Shards",
        "",
        "| Site | Shard | Bytes | Sequences | Bases | G/C | SHA-256 |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for s in gathered["shards"]:
        lines.append(
            f"| {s['site']} | {s['name']} | {s['bytes']} | {s['sequences']} "
            f"| {s['bases']} | {_gc(s)} | `{s['sha256']}` |"
        )
    lines += [
        "",
        "## Sites",
        "",
        "| Site | Shards | Bytes | Sequences | Bases | G/C |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    rows = [*gathered["sites"].items(), ("**total**", gathered["total"])]
    for site, t in rows:
        lines.append(
            f"| {site} | {t['shards']} | {t['bytes']} | {t['sequences']} "
            f"| {t['bases']} | {_gc(t)} |"
        )
    return "\n".join(lines) + "\n"


# --- direct TES tasks -------------------------------------------------------


def read_sheet(path: Path) -> list[Shard]:
    """Read the shard sheet.

    Args:
        path: CSV file with the columns ``site`` and ``url``, and optionally
            ``sha256``.

    Returns:
        The shards, in the order of the sheet.

    Raises:
        ValueError: If a column is missing, a URL isn't https or has no file
            name, a label or checksum is invalid, a file name comes twice or
            there is no shard.
    """
    with path.open(newline="") as handle:
        reader = csv.DictReader(handle)
        if not {"site", "url"} <= set(reader.fieldnames or ()):
            raise ValueError(f"{path}: needs the columns site and url")
        shards = []
        names = set()
        for number, row in enumerate(reader, start=2):
            url = (row["url"] or "").strip()
            parsed = urllib.parse.urlsplit(url)
            if parsed.scheme != "https" or not parsed.hostname:
                raise ValueError(f"{path}, line {number}: the URL must be https")
            if "@" in parsed.netloc or parsed.query or parsed.fragment:
                raise ValueError(
                    f"{path}, line {number}: no user, query or fragment in the URL"
                    " (TES services must not get credentials)"
                )
            name = PurePosixPath(urllib.parse.unquote(parsed.path)).name
            if not name:
                raise ValueError(f"{path}, line {number}: the URL has no file name")
            _check(_NAME, name, "shard name")
            if name in names:
                raise ValueError(f"{path}, line {number}: file name {name} twice")
            names.add(name)
            sha = (row.get("sha256") or "").strip()
            shards.append(
                Shard(
                    site=_check(_SITE, (row["site"] or "").strip(), "site"),
                    url=url,
                    name=name,
                    sha256=_check_sha256(sha) if sha else None,
                )
            )
    if not shards:
        raise ValueError(f"{path}: no shard")
    return shards


def make_task(shard: Shard, script: str, image: str, pipeline: str) -> dict[str, Any]:
    """Build the TES task of the scatter step for one shard.

    The task reads the shard by its URL and prints its summary; it has no
    outputs, so the TES service needs no storage to write to.

    Args:
        shard: The shard.
        script: Source code of this script.
        image: Container image with Python 3.
        pipeline: Name of the gateway's routing preset (TES tag
            ``gateway.pipeline``); empty for the gateway's default.

    Returns:
        The task, as the TES API expects it.
    """
    script_path = f"{TASK_DIR}/scatter_gather.py"
    shard_path = f"{TASK_DIR}/shards/{shard.name}"
    command = ["python3", script_path, "summarise", shard_path]
    command += ["--site", shard.site, "--name", shard.name]
    if shard.sha256:
        command += ["--expected-sha256", shard.sha256]
    task: dict[str, Any] = {
        "name": f"steers-scatter-gather-{shard.site}-{shard.name}",
        "description": "Summary of one input shard (elixir-cloud-demos)",
        "inputs": [
            {"url": shard.url, "path": shard_path, "type": "FILE"},
            {"content": script, "path": script_path, "type": "FILE"},
        ],
        "executors": [{"image": image, "command": command}],
        "resources": {"cpu_cores": 1, "ram_gb": 1.0, "disk_gb": DISK_GB},
    }
    if pipeline:
        task["tags"] = {TAG_PIPELINE: _check(_SITE, pipeline, "preset name")}
    return task


# --- command line -----------------------------------------------------------


def _write(text: str, output: Path | None) -> None:
    """Write text to a file, or print it.

    Args:
        text: Text to write.
        output: File to write to; standard output if not given.
    """
    if output is None:
        sys.stdout.write(text)
    else:
        output.write_text(text)


def _parser() -> argparse.ArgumentParser:
    """Build the command line parser.

    Returns:
        The parser.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("summarise", help="step 1: summarise one shard (JSON)")
    p.add_argument("fasta", type=Path)
    p.add_argument("--site", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--expected-sha256")

    p = sub.add_parser("gather", help="step 2: combine shard summaries (JSON)")
    p.add_argument("summaries", type=Path, nargs="+")
    p.add_argument("--expect", type=int, help="number of shards there must be")
    p.add_argument("--sheet", type=Path, help="shard sheet the summaries must match")
    p.add_argument("-o", "--output", type=Path)

    p = sub.add_parser("report", help="step 3: write the report (Markdown)")
    p.add_argument("gathered", type=Path)
    p.add_argument("-o", "--output", type=Path)

    p = sub.add_parser("tasks", help="write the TES tasks of step 1 (JSON)")
    p.add_argument("sheet", type=Path)
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--pipeline", default="", help="routing preset of the gateway")
    p.add_argument("--image", default=DEFAULT_IMAGE)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run one step.

    Args:
        argv: Command line arguments; ``sys.argv[1:]`` if not given.

    Returns:
        The exit code.
    """
    args = _parser().parse_args(argv)
    try:
        if args.command == "summarise":
            summary = summarise_fasta(
                args.fasta, args.site, args.name, args.expected_sha256
            )
            print(json.dumps(summary, sort_keys=True))
        elif args.command == "gather":
            summaries = [load_summary(p.read_text()) for p in args.summaries]
            sheet = read_sheet(args.sheet) if args.sheet else None
            gathered = gather(summaries, args.expect, sheet)
            _write(json.dumps(gathered, indent=2, sort_keys=True) + "\n", args.output)
        elif args.command == "report":
            gathered = load_gathered(args.gathered.read_text())
            _write(render_report(gathered), args.output)
        else:
            script = Path(__file__).read_text()
            args.out_dir.mkdir(parents=True, exist_ok=True)
            if any(args.out_dir.glob("*.json")):
                raise ValueError(
                    f"{args.out_dir} holds task files already: use a new folder"
                )
            for shard in read_sheet(args.sheet):
                task = make_task(shard, script, args.image, args.pipeline)
                path = args.out_dir / f"{shard.site}.{shard.name}.json"
                path.write_text(json.dumps(task, indent=2) + "\n")
                print(path)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
