"""Tests for the nf-core config for TES servers that replace the entrypoint.

The last test needs Nextflow (the command ``nextflow``, or its path in
``NEXTFLOW``), but no network or container engine. Without Nextflow it is
skipped; CI runs it in the job "Workflow test".
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
FOLDER = REPO_ROOT / "demos" / "nf-core-tes"
README = FOLDER / "README.md"
PIPELINES = ("methylseq", "rnaseq", "sarek")
PROGRAMS = "/opt/wave/.pixi/envs/default/bin"
NEXTFLOW = os.environ.get("NEXTFLOW") or shutil.which("nextflow")

# A pipeline that loads the config as nf-core pipelines do, and sets its own
# `MULTIQC` options afterwards
PIPELINE_CONFIG = """
params.custom_config_base = null
includeConfig "${params.custom_config_base}/nfcore_custom.config"
includeConfig "${params.custom_config_base}/pipeline/NAME.config"
process.shell = ['bash', '-C', '-e', '-u', '-o', 'pipefail']
process { withName: 'MULTIQC' { ext.args = '--title later' } }
"""
PIPELINE = """
process MULTIQC {
    output: stdout
    script: "echo 'MULTIQC' '${task.ext.args}' \\"\\$PATH\\""
}
process OTHER {
    output: stdout
    script: "echo 'OTHER' \\"\\$PATH\\""
}
workflow {
    MULTIQC().view()
    OTHER().view()
}
"""


@pytest.mark.parametrize("name", PIPELINES)
def test_folder_has_the_files_the_pipelines_load(name: str) -> None:
    """A pipeline loads both files and stops if one is missing."""
    assert (FOLDER / "nfcore_custom.config").is_file()
    assert (FOLDER / "pipeline" / f"{name}.config").is_file()


def test_readme_url_points_at_the_config() -> None:
    """The folder in the usage example holds the config the pipelines load."""
    prefix = (
        "https://raw.githubusercontent.com/elixir-cloud-aai/elixir-cloud-demos/"
        "<commit>/"
    )
    match = re.search(re.escape(prefix) + r"(\S+)", README.read_text())
    assert match is not None
    assert (REPO_ROOT / match.group(1) / "nfcore_custom.config").is_file()


@pytest.mark.skipif(NEXTFLOW is None, reason="needs Nextflow")
@pytest.mark.parametrize("parser", ["v1", "v2"])
@pytest.mark.parametrize("name", PIPELINES)
def test_multiqc_step_finds_the_programs(
    tmp_path: Path, name: str, parser: str
) -> None:
    """Only ``MULTIQC`` gets the folder, first and next to the old ``PATH``."""
    (tmp_path / "main.nf").write_text(PIPELINE)
    (tmp_path / "nextflow.config").write_text(PIPELINE_CONFIG.replace("NAME", name))
    env = {**os.environ, "NXF_OFFLINE": "true", "NXF_SYNTAX_PARSER": parser}
    env.setdefault("NXF_HOME", str(tmp_path / "nxf-home"))
    command = [str(NEXTFLOW), "run", "main.nf", "-ansi-log", "false"]
    command += ["--custom_config_base", str(FOLDER)]
    # NEXTFLOW comes from whoever runs the tests (their own Nextflow), and
    # the arguments are a list, without a shell: not an injection
    run = subprocess.run(  # noqa: S603
        command,  # nosemgrep
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    multiqc = re.search(r"^MULTIQC --title later (.*)$", run.stdout, re.M)
    other = re.search(r"^OTHER (.*)$", run.stdout, re.M)
    assert multiqc is not None
    assert other is not None
    assert PROGRAMS not in other.group(1)
    assert multiqc.group(1) == f"{PROGRAMS}:{other.group(1)}"
