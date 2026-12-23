"""Runs of the scatter/gather Nextflow workflow on local shards.

They need Nextflow (the command ``nextflow``, or its path in ``NEXTFLOW``)
and Python 3 on the host, but no network or container engine: the tasks run
on the host, with shards from a temporary folder. Without Nextflow they are
skipped; CI runs them in the job "Workflow test".
"""

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

import scatter_gather as sg

REPO_ROOT = Path(__file__).resolve().parents[1]
MAIN = REPO_ROOT / "demos" / "steers-scatter-gather" / "main.nf"
NEXTFLOW = os.environ.get("NEXTFLOW") or shutil.which("nextflow")

pytestmark = pytest.mark.skipif(NEXTFLOW is None, reason="needs Nextflow")


def _shards(tmp_path: Path, bad_checksum: bool = False) -> tuple[Path, list[Path]]:
    """Write 3 shards for each of 3 sites and their sheet.

    Args:
        tmp_path: Folder to write to.
        bad_checksum: Give the first shard a wrong expected checksum.

    Returns:
        The sheet and the shard files.
    """
    rows = ["site,url,sha256"]
    files: list[Path] = []
    for site in ("site-a", "site-b", "site-c"):
        for idx in range(1, 4):
            path = tmp_path / "shards" / site / f"{site}-{idx}.fa"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f">{site}-{idx}\n" + "ACGTGC" * idx * 10 + "\nAT\n")
            sha = hashlib.sha256(path.read_bytes()).hexdigest() if idx != 2 else ""
            if bad_checksum and not files:
                sha = "0" * 64
            rows.append(f"{site},{path},{sha}")
            files.append(path)
    sheet = tmp_path / "shards.csv"
    sheet.write_text("\n".join(rows) + "\n")
    return sheet, files


def _run(tmp_path: Path, sheet: Path, parser: str) -> subprocess.CompletedProcess[str]:
    """Run the workflow.

    Args:
        tmp_path: Folder for the work dir, the outputs and the log.
        sheet: Shard sheet.
        parser: Nextflow's syntax parser (``v1`` or ``v2``).

    Returns:
        The finished process.
    """
    env = {**os.environ, "NXF_OFFLINE": "true", "NXF_SYNTAX_PARSER": parser}
    env.setdefault("NXF_HOME", str(tmp_path / "nxf-home"))
    command = [str(NEXTFLOW), "-log", str(tmp_path / "nextflow.log"), "run"]
    command += [str(MAIN), "--shards", str(sheet)]
    command += ["--outdir", str(tmp_path / "results")]
    command += ["-work-dir", str(tmp_path / "work")]
    # NEXTFLOW comes from whoever runs the tests (their own Nextflow), and
    # the arguments are a list, without a shell: not an injection
    return subprocess.run(  # noqa: S603
        command,  # nosemgrep
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )


@pytest.mark.parametrize("parser", ["v1", "v2"])
def test_workflow_gathers_all_shards(tmp_path: Path, parser: str) -> None:
    """Nine scatter tasks, a gather and a report give the local result."""
    sheet, files = _shards(tmp_path)
    result = _run(tmp_path, sheet, parser)
    assert result.returncode == 0, result.stdout + result.stderr
    expected = sg.gather(
        sg.summarise_fasta(path, path.parent.name, path.name) for path in files
    )
    gathered = json.loads((tmp_path / "results" / "gathered.json").read_text())
    assert gathered == expected
    report = (tmp_path / "results" / "report.md").read_text()
    assert report == sg.render_report(expected)
    assert "| **total** | 9 |" in report


def test_workflow_fails_on_wrong_checksum(tmp_path: Path) -> None:
    """A shard that differs from its expected checksum stops the run."""
    sheet, _ = _shards(tmp_path, bad_checksum=True)
    result = _run(tmp_path, sheet, "v1")
    assert result.returncode != 0
    assert "differs from" in result.stdout + result.stderr
    assert not (tmp_path / "results" / "report.md").exists()


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ("site;rm,{0}\n", "Invalid site"),
        ("site-a,{0},abc\n", "Invalid SHA-256 checksum"),
        ("site-a,\n", "Row without url"),
        ("", "No shards"),
        ("site-a,{0}\nsite-b,{0}\n", "more than once"),
    ],
)
def test_workflow_rejects_invalid_sheets(
    tmp_path: Path, rows: str, message: str
) -> None:
    """Invalid labels, missing URLs, no rows and repeated names stop the run."""
    sheet, files = _shards(tmp_path)
    sheet.write_text("site,url,sha256\n" + rows.format(files[0]))
    result = _run(tmp_path, sheet, "v1")
    assert result.returncode != 0
    assert message in result.stdout + result.stderr
    assert not (tmp_path / "results" / "report.md").exists()
