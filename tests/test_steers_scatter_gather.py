"""Tests for the scatter/gather demo of the ELIXIR-STEERS locality work."""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

import scatter_gather as sg

REPO_ROOT = Path(__file__).resolve().parents[1]
FOLDER = REPO_ROOT / "demos" / "steers-scatter-gather"
SCRIPT = FOLDER / "scatter_gather.py"
SHA_A = "a" * 64


def _fasta(tmp_path: Path, name: str, text: str) -> Path:
    """Write a FASTA file and return its path."""
    path = tmp_path / name
    path.write_text(text)
    return path


def _summary(site: str, name: str, **values: object) -> dict[str, object]:
    """Build a shard summary with defaults for the counts."""
    summary: dict[str, object] = {
        "site": site,
        "name": name,
        "bytes": 10,
        "sha256": SHA_A,
        "sequences": 1,
        "bases": 8,
        "gc": 4,
    }
    summary.update(values)
    return summary


def _sheet(tmp_path: Path, text: str) -> Path:
    """Write a shard sheet and return its path."""
    path = tmp_path / "shards.csv"
    path.write_text(text)
    return path


# --- step 1: summarise one shard -------------------------------------------


def test_summarise_counts_sequences_bases_and_gc(tmp_path: Path) -> None:
    """Headers count sequences; other lines count bases and G/C."""
    text = ">s1 first\nACGT\nGGcc\n\n>s2\nAT\n"
    path = _fasta(tmp_path, "x.fa", text)
    summary = sg.summarise_fasta(path, site="FI", name="x.fa")
    assert summary == {
        "site": "FI",
        "name": "x.fa",
        "bytes": len(text),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "sequences": 2,
        "bases": 10,
        "gc": 6,
    }


def test_summarise_handles_crlf_and_no_final_newline(tmp_path: Path) -> None:
    """Line ends and a missing last newline don't change the counts."""
    path = _fasta(tmp_path, "x.fa", ">s\r\nGC\r\nAT")
    summary = sg.summarise_fasta(path, site="CZ", name="x.fa")
    assert (summary["sequences"], summary["bases"], summary["gc"]) == (1, 4, 2)


@pytest.mark.parametrize("chunk", [1, 2, 3, 5, 1 << 20])
def test_summarise_counts_the_same_in_any_chunk_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chunk: int
) -> None:
    """Lines and headers that span chunks are counted once."""
    text = ">s1 GGGG\nAC GT\r\nGGcc\n\n>s2\nAT"
    path = _fasta(tmp_path, "x.fa", text)
    monkeypatch.setattr(sg, "CHUNK", chunk)
    summary = sg.summarise_fasta(path, site="FI", name="x.fa")
    assert (summary["sequences"], summary["bases"], summary["gc"]) == (2, 10, 6)
    assert summary["bytes"] == len(text)


def test_summarise_accepts_matching_checksum(tmp_path: Path) -> None:
    """A matching expected checksum passes."""
    text = ">s\nACGT\n"
    path = _fasta(tmp_path, "x.fa", text)
    sha = hashlib.sha256(text.encode()).hexdigest()
    summary = sg.summarise_fasta(path, "FI", "x.fa", expected_sha256=sha.upper())
    assert summary["sha256"] == sha


def test_summarise_rejects_wrong_checksum(tmp_path: Path) -> None:
    """A shard that differs from the expected checksum fails the task."""
    path = _fasta(tmp_path, "x.fa", ">s\nACGT\n")
    with pytest.raises(ValueError, match="checksum"):
        sg.summarise_fasta(path, "FI", "x.fa", expected_sha256=SHA_A)


@pytest.mark.parametrize(
    ("text", "message"),
    [("", "no sequence"), ("ACGT\n", "before the first header"), (">s\n", "no bases")],
)
def test_summarise_rejects_invalid_fasta(
    tmp_path: Path, text: str, message: str
) -> None:
    """Empty files, data before a header and headers only are errors."""
    path = _fasta(tmp_path, "x.fa", text)
    with pytest.raises(ValueError, match=message):
        sg.summarise_fasta(path, "FI", "x.fa")


@pytest.mark.parametrize(
    ("site", "name"), [("F I", "x.fa"), ("FI", "../x.fa"), ("FI", "x;rm"), ("", "x")]
)
def test_summarise_rejects_unsafe_labels(tmp_path: Path, site: str, name: str) -> None:
    """Site and shard names are restricted to safe characters."""
    path = _fasta(tmp_path, "x.fa", ">s\nA\n")
    with pytest.raises(ValueError, match="invalid"):
        sg.summarise_fasta(path, site, name)


def test_summarise_rejects_malformed_checksum(tmp_path: Path) -> None:
    """An expected checksum must be 64 hex digits."""
    path = _fasta(tmp_path, "x.fa", ">s\nA\n")
    with pytest.raises(ValueError, match="invalid"):
        sg.summarise_fasta(path, "FI", "x.fa", expected_sha256="abc")


# --- step 2: gather ---------------------------------------------------------


def test_load_summary_takes_last_json_line() -> None:
    """Executor logs may hold other lines before the summary."""
    text = "some log line\n" + json.dumps(_summary("FI", "a.fa")) + "\n\n"
    assert sg.load_summary(text)["name"] == "a.fa"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json",
        "[1, 2]",
        json.dumps({"site": "FI"}),
        json.dumps(_summary("FI", "a.fa", bases=-1)),
        json.dumps(_summary("FI", "a.fa", gc=99)),
        json.dumps(_summary("FI", "a.fa", sequences=True)),
        json.dumps(_summary("FI", "a/b")),
        json.dumps(_summary("FI", "a.fa", sha256="xyz")),
    ],
)
def test_load_summary_rejects_malformed(text: str) -> None:
    """Missing fields, wrong types and impossible counts are errors."""
    with pytest.raises(ValueError):
        sg.load_summary(text)


def test_gather_totals_per_site_and_overall() -> None:
    """Shards are sorted and summed per site and in total."""
    summaries = [
        _summary("CZ", "c1.fa", bytes=5, sequences=1, bases=4, gc=1),
        _summary("FI", "f2.fa", bytes=7, sequences=2, bases=6, gc=3),
        _summary("FI", "f1.fa", bytes=3, sequences=1, bases=2, gc=2),
    ]
    gathered = sg.gather(summaries)
    assert [s["name"] for s in gathered["shards"]] == ["c1.fa", "f1.fa", "f2.fa"]
    assert gathered["sites"]["FI"] == {
        "shards": 2,
        "bytes": 10,
        "sequences": 3,
        "bases": 8,
        "gc": 5,
    }
    assert gathered["total"] == {
        "shards": 3,
        "bytes": 15,
        "sequences": 4,
        "bases": 12,
        "gc": 6,
    }


def test_gather_rejects_duplicates_and_empty_input() -> None:
    """The same file name twice (at any site), or no shard, is an error."""
    with pytest.raises(ValueError, match="twice"):
        sg.gather([_summary("FI", "a.fa"), _summary("FI", "a.fa")])
    with pytest.raises(ValueError, match="twice"):
        sg.gather([_summary("FI", "a.fa"), _summary("CZ", "a.fa")])
    with pytest.raises(ValueError, match="no shard"):
        sg.gather([])


def test_gather_checks_expected_count() -> None:
    """``expect`` catches a lost scatter task."""
    with pytest.raises(ValueError, match="expected 2"):
        sg.gather([_summary("FI", "a.fa")], expect=2)
    assert sg.gather([_summary("FI", "a.fa")], expect=1)["total"]["shards"] == 1


def test_gather_checks_the_sheet() -> None:
    """A summary of another shard can't stand in for a missing one."""
    sheet = [
        sg.Shard("FI", "https://a.example.org/a.fa", "a.fa", None),
        sg.Shard("CZ", "https://b.example.org/b.fa", "b.fa", None),
    ]
    summaries = [_summary("FI", "a.fa"), _summary("CZ", "old.fa")]
    with pytest.raises(
        ValueError, match=r"missing CZ\.b\.fa; not in the sheet CZ\.old"
    ):
        sg.gather(summaries, expect=2, shards_expected=sheet)
    ok = [_summary("FI", "a.fa"), _summary("CZ", "b.fa")]
    assert sg.gather(ok, shards_expected=sheet)["total"]["shards"] == 2


def test_load_gathered_recomputes_and_validates() -> None:
    """The report reads only checked summaries and fresh totals."""
    gathered = sg.gather([_summary("FI", "a.fa")])
    gathered["total"]["bytes"] = 999
    assert sg.load_gathered(json.dumps(gathered))["total"]["bytes"] == 10


@pytest.mark.parametrize(
    "text",
    [
        "nope",
        "[]",
        json.dumps({"shards": "x"}),
        json.dumps({"shards": [_summary("<b>", "a.fa")]}),
    ],
)
def test_load_gathered_rejects_malformed(text: str) -> None:
    """Anything but a gathered result is an error, not a traceback."""
    with pytest.raises(ValueError):
        sg.load_gathered(text)


# --- step 3: report ---------------------------------------------------------


def test_report_lists_shards_sites_and_total() -> None:
    """The Markdown report has one row per shard and per site, and a total."""
    gathered = sg.gather(
        [_summary("FI", "a.fa", bases=4, gc=1), _summary("CZ", "b.fa", bases=0, gc=0)]
    )
    report = sg.render_report(gathered)
    assert report.startswith("# Scatter/gather report\n")
    assert "| FI | a.fa | 10 | 1 | 4 | 25.00 % |" in report
    assert "| CZ | b.fa | 10 | 1 | 0 | - |" in report
    assert "| FI | 1 | 10 | 1 | 4 | 25.00 % |" in report
    assert "| **total** | 2 | 20 | 2 | 4 | 25.00 % |" in report
    assert SHA_A in report


# --- direct TES tasks (layer 1) ---------------------------------------------


def test_read_sheet_parses_rows(tmp_path: Path) -> None:
    """Rows give site, URL, file name and optional checksum."""
    path = _sheet(
        tmp_path,
        "site,url,sha256\n"
        f"FI,https://a.example.org/s/fi-1.fa,{SHA_A}\n"
        "CZ,https://b.example.org/s/cz-1.fa,\n",
    )
    shards = sg.read_sheet(path)
    assert shards == [
        sg.Shard("FI", "https://a.example.org/s/fi-1.fa", "fi-1.fa", SHA_A),
        sg.Shard("CZ", "https://b.example.org/s/cz-1.fa", "cz-1.fa", None),
    ]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("site,link\nFI,https://a.example.org/x.fa\n", "columns"),
        ("site,url\nFI,http://a.example.org/x.fa\n", "https"),
        ("site,url\nFI,https://a.example.org/\n", "file name"),
        ("site,url\nF I,https://a.example.org/x.fa\n", "invalid"),
        ("site,url,sha256\nFI,https://a.example.org/x.fa,zz\n", "invalid"),
        (
            "site,url\nFI,https://a.example.org/x.fa\nCZ,https://b.example.org/x.fa\n",
            "twice",
        ),
        ("site,url\n", "no shard"),
        ("site,url\nFI,https://u:p@a.example.org/x.fa\n", "credentials"),
        ("site,url\nFI,https://a.example.org/x.fa?X-Amz-Signature=1\n", "credentials"),
        ("site,url\nFI,https://a.example.org/x.fa#frag\n", "credentials"),
        ("", "columns"),
    ],
)
def test_read_sheet_rejects_invalid_rows(
    tmp_path: Path, text: str, message: str
) -> None:
    """Only https URLs, safe names and unique file names are accepted."""
    with pytest.raises(ValueError, match=message):
        sg.read_sheet(_sheet(tmp_path, text))


def test_make_task_reads_shard_over_https_without_outputs() -> None:
    """A scatter task reads its shard by URL and prints its summary only."""
    shard = sg.Shard("FI", "https://a.example.org/fi-1.fa", "fi-1.fa", SHA_A)
    task = sg.make_task(shard, script="print()", image="img", pipeline="locality")
    assert task["name"] == "steers-scatter-gather-FI-fi-1.fa"
    assert task["inputs"][0] == {
        "url": "https://a.example.org/fi-1.fa",
        "path": "/data/shards/fi-1.fa",
        "type": "FILE",
    }
    assert task["inputs"][1]["content"] == "print()"
    assert "outputs" not in task
    # Without `disk_gb`, a TES may give the task too little space for the shard
    assert task["resources"] == {"cpu_cores": 1, "ram_gb": 1.0, "disk_gb": 1.0}
    command = task["executors"][0]["command"]
    assert command[:3] == ["python3", "/data/scatter_gather.py", "summarise"]
    assert command[-2:] == ["--expected-sha256", SHA_A]
    assert task["tags"] == {"gateway.pipeline": "locality"}


def test_make_task_without_preset_or_checksum_has_no_tags() -> None:
    """Without a preset, the gateway routes the task by its defaults."""
    shard = sg.Shard("CZ", "https://b.example.org/cz-1.fa", "cz-1.fa", None)
    task = sg.make_task(shard, script="", image="img", pipeline="")
    assert "tags" not in task
    assert "--expected-sha256" not in task["executors"][0]["command"]


def test_make_task_rejects_unsafe_preset() -> None:
    """The preset name is restricted to safe characters."""
    shard = sg.Shard("CZ", "https://b.example.org/cz-1.fa", "cz-1.fa", None)
    with pytest.raises(ValueError, match="invalid"):
        sg.make_task(shard, script="", image="img", pipeline="a b")


# --- command line -----------------------------------------------------------


def test_main_runs_all_three_steps(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Summarise, gather and report chain through files, as in the workflow."""
    summaries = []
    for site, name in (("FI", "f.fa"), ("CZ", "c.fa")):
        fasta = _fasta(tmp_path, name, ">s\nGCAT\n")
        assert sg.main(["summarise", str(fasta), "--site", site, "--name", name]) == 0
        out = tmp_path / f"{name}.summary.json"
        out.write_text(capsys.readouterr().out)
        summaries.append(str(out))
    gathered = tmp_path / "gathered.json"
    assert sg.main(["gather", *summaries, "--expect", "2", "-o", str(gathered)]) == 0
    assert json.loads(gathered.read_text())["total"]["shards"] == 2
    report = tmp_path / "report.md"
    assert sg.main(["report", str(gathered), "-o", str(report)]) == 0
    assert "| **total** | 2 |" in report.read_text()
    assert sg.main(["report", str(gathered)]) == 0
    assert capsys.readouterr().out.startswith("# Scatter/gather report")


def test_main_gather_prints_to_stdout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without ``-o``, gather prints its JSON."""
    path = tmp_path / "a.json"
    path.write_text(json.dumps(_summary("FI", "a.fa")))
    assert sg.main(["gather", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["total"]["shards"] == 1


def test_main_tasks_writes_one_file_per_shard(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``tasks`` writes the TES task of every shard, with the script inline."""
    sheet = _sheet(
        tmp_path,
        "site,url\nFI,https://a.example.org/fi-1.fa\nCZ,https://b.example.org/c.fa\n",
    )
    out = tmp_path / "tasks"
    args = ["tasks", str(sheet), "--out-dir", str(out), "--pipeline", "locality"]
    assert sg.main(args) == 0
    files = sorted(p.name for p in out.iterdir())
    assert files == ["CZ.c.fa.json", "FI.fi-1.fa.json"]
    task = json.loads((out / "FI.fi-1.fa.json").read_text())
    assert task["inputs"][1]["content"] == SCRIPT.read_text()
    assert task["executors"][0]["image"] == sg.DEFAULT_IMAGE
    assert task["tags"] == {"gateway.pipeline": "locality"}
    assert str(out / "FI.fi-1.fa.json") in capsys.readouterr().out


def test_main_tasks_refuses_a_used_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Old task files can't be sent again with a new sheet."""
    sheet = _sheet(tmp_path, "site,url\nFI,https://a.example.org/x.fa\n")
    out = tmp_path / "tasks"
    assert sg.main(["tasks", str(sheet), "--out-dir", str(out)]) == 0
    assert sg.main(["tasks", str(sheet), "--out-dir", str(out)]) == 1
    assert "use a new folder" in capsys.readouterr().err


def test_main_gather_checks_the_sheet(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``gather --sheet`` refuses summaries of other shards."""
    sheet = _sheet(tmp_path, "site,url\nFI,https://a.example.org/x.fa\n")
    path = tmp_path / "a.json"
    path.write_text(json.dumps(_summary("FI", "a.fa")))
    assert sg.main(["gather", str(path), "--sheet", str(sheet)]) == 1
    assert "missing FI.x.fa" in capsys.readouterr().err


def test_main_tasks_file_names_are_unambiguous(tmp_path: Path) -> None:
    """Labels with dashes can't make two shards share a task file."""
    sheet = _sheet(
        tmp_path,
        "site,url\na,https://h.example.org/x/b-c.fa\na-b,https://h.example.org/y/c.fa\n",
    )
    out = tmp_path / "tasks"
    assert sg.main(["tasks", str(sheet), "--out-dir", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == ["a-b.c.fa.json", "a.b-c.fa.json"]


def test_main_reports_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Invalid input exits with 1 and a message, without a traceback."""
    fasta = _fasta(tmp_path, "x.fa", "")
    assert sg.main(["summarise", str(fasta), "--site", "FI", "--name", "x.fa"]) == 1
    assert "Error: " in capsys.readouterr().err
    assert sg.main(["gather", str(tmp_path / "missing.json")]) == 1
    assert "Error: " in capsys.readouterr().err


def test_runs_as_script(tmp_path: Path) -> None:
    """The workflow and the TES tasks call the file as a script."""
    fasta = _fasta(tmp_path, "x.fa", ">s\nGG\n")
    out = subprocess.run(  # noqa: S603 - fixed script
        [sys.executable, str(SCRIPT), "summarise", str(fasta), "--site", "FI"]
        + ["--name", "x.fa"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(out.stdout)["gc"] == 2


# --- workflow files ----------------------------------------------------------


def test_workflow_and_tasks_use_the_same_image() -> None:
    """The Nextflow config pins the image that the TES tasks use."""
    config = (FOLDER / "nextflow.config").read_text()
    match = re.search(r"image\s*=\s*'([^']+)'", config)
    assert match is not None
    assert match.group(1) == sg.DEFAULT_IMAGE
    assert re.fullmatch(r"\S+@sha256:[0-9a-f]{64}", sg.DEFAULT_IMAGE)


def test_workflow_checks_labels_like_the_script() -> None:
    """``main.nf`` uses the same label patterns as ``scatter_gather.py``."""
    code = (FOLDER / "main.nf").read_text()
    found = dict(
        (what, pattern)
        for pattern, what in re.findall(r"/(\S+)/, '([A-Za-z0-9 -]+)'\)", code)
    )
    assert found == {
        "site": sg._SITE.pattern,
        "shard name": sg._NAME.pattern,
        "SHA-256 checksum": f"({sg._SHA256.pattern})?",
    }


def test_example_sheet_is_valid_and_generic() -> None:
    """The example sheet parses and uses example.org hosts only."""
    shards = sg.read_sheet(FOLDER / "shards.example.csv")
    assert len(shards) == 9
    assert {s.site for s in shards} == {"site-a", "site-b", "site-c"}
    assert all(".example.org/" in s.url for s in shards)


def test_workflow_and_tasks_request_the_same_disk_space() -> None:
    """The Nextflow config requests the disk space that the TES tasks request."""
    config = (FOLDER / "nextflow.config").read_text()
    assert re.findall(r"^\s*disk = '(\d+) GB'$", config, re.M) == [f"{sg.DISK_GB:.0f}"]
