"""Tests for the check of the workflow catalogue."""

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from catalogue import (
    CATALOGUE,
    OPENAPI_DIR,
    check_catalogue,
    load_openapi,
    main,
    merge,
    payload_errors,
)

TOOL = "nextflow-io-rnaseq-nf"
VERSION = "v2.4"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A catalogue with one tool, copied from the real one."""
    shutil.copytree(CATALOGUE / "nextflow" / TOOL, tmp_path / "nextflow" / TOOL)
    return tmp_path


def _folder(root: Path) -> Path:
    return root / "nextflow" / TOOL / VERSION


def _read(path: Path) -> Any:
    return json.loads(path.read_text())


def _write(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n")


def _edit_version(root: Path, edit: Any) -> None:
    path = _folder(root) / "version.json"
    version = _read(path)
    edit(version)
    _write(path, version)


def _set_schema(root: Path, schema: dict[str, Any]) -> None:
    """Replace the schema and its copy in version.json, so they agree."""
    text = json.dumps(schema, indent=2) + "\n"
    (_folder(root) / "ga4gh-io.schema.json").write_text(text)

    def edit(version: dict[str, Any]) -> None:
        for entry in version["files"]:
            if entry["tool_file"]["file_type"] == "IO_SCHEMA":
                entry["file_wrapper"]["content"] = text
                entry["file_wrapper"]["checksum"] = [
                    {
                        "type": "sha-256",
                        "checksum": hashlib.sha256(text.encode()).hexdigest(),
                    }
                ]

    _edit_version(root, edit)


def _errors(root: Path) -> list[str]:
    return check_catalogue(root, OPENAPI_DIR)


def test_the_catalogue_is_valid() -> None:
    """The committed catalogue passes its check."""
    assert check_catalogue() == []


def test_main_reports_ok(capsys: pytest.CaptureFixture[str]) -> None:
    """Without problems, main says so and returns 0."""
    assert main([]) == 0
    assert capsys.readouterr().out == "catalogue OK\n"


def test_main_lists_problems(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """With problems, main prints each one and returns 1."""
    (_folder(root) / "extra.txt").write_text("x")
    assert main(["--root", str(root)]) == 1
    assert "expected" in capsys.readouterr().out


def test_the_copy_is_valid(root: Path) -> None:
    """The fixture starts valid, so each test sees only its own problem."""
    assert _errors(root) == []


def test_merge_removes_replaces_and_merges() -> None:
    """None removes keys, lists and scalars replace, mappings merge."""
    base = {"a": {"b": 1, "c": [1, 2]}, "d": 1, "e": 2}
    addition = {"a": {"c": [3], "f": 4}, "d": None, "g": 5}
    assert merge(base, addition) == {"a": {"b": 1, "c": [3], "f": 4}, "e": 2, "g": 5}
    assert base["d"] == 1


def test_payload_errors_name_the_problem() -> None:
    """Payloads are checked against TRS-Filer's register schemas."""
    errors = payload_errors(load_openapi(), "ToolRegister", {"versions": []})
    assert any("'organization' is a required property" in e for e in errors)


def test_extra_files_are_errors(root: Path) -> None:
    """A version folder holds exactly its three files."""
    (_folder(root) / "notes.md").write_text("x")
    assert "files are" in _errors(root)[0]


def test_an_invalid_schema_stops_the_version(root: Path) -> None:
    """A schema outside the profile is reported, and nothing else is checked."""
    schema = _read(_folder(root) / "ga4gh-io.schema.json")
    schema["properties"] = "none"
    _set_schema(root, schema)
    (errors,) = _errors(root)
    assert "ga4gh-io.schema.json:" in errors


def test_test_values_must_fit_the_schema(root: Path) -> None:
    """The test values are validated against the inputs."""
    _write(_folder(root) / "test-values.json", {"outdir": 5})
    assert any("test-values.json:" in e for e in _errors(root))


def test_version_payload_must_fit_trs_filer(root: Path) -> None:
    """version.json is validated against ToolVersionRegister."""
    _edit_version(root, lambda v: v.update(id=VERSION))
    assert any("ToolVersionRegister" in e for e in _errors(root))


def test_descriptor_type_and_file_types(root: Path) -> None:
    """The version lists the language's type, and every file is of it."""

    def edit(version: dict[str, Any]) -> None:
        version["descriptor_type"] = ["CWL"]
        version["files"][1]["type"] = "CWL"
        version["files"][1]["file_wrapper"]["checksum"] = []

    _edit_version(root, edit)
    errors = " | ".join(_errors(root))
    assert "descriptor_type lacks NFL" in errors
    assert "isn't of type NFL" in errors
    assert "has no sha-256 checksum" in errors


def test_embedded_schema_must_match_the_file(root: Path) -> None:
    """The IO_SCHEMA content is the schema file, with its checksum."""

    def content(version: dict[str, Any]) -> None:
        version["files"][-1]["file_wrapper"]["content"] += " "

    _edit_version(root, content)
    assert any("IO_SCHEMA content differs" in e for e in _errors(root))


def test_embedded_schema_checksum(root: Path) -> None:
    """A wrong checksum of the IO_SCHEMA content is reported."""

    def checksum(version: dict[str, Any]) -> None:
        version["files"][-1]["file_wrapper"]["checksum"][0]["checksum"] = "0" * 64

    _edit_version(root, checksum)
    assert any("IO_SCHEMA checksum" in e for e in _errors(root))


def test_exactly_one_io_schema(root: Path) -> None:
    """A version without an IO_SCHEMA file is reported."""
    _edit_version(root, lambda v: v["files"].pop())
    assert any("0 files of type IO_SCHEMA" in e for e in _errors(root))


def test_exactly_one_primary_descriptor(root: Path) -> None:
    """A version without a primary descriptor is reported."""
    _edit_version(root, lambda v: v["files"].pop(0))
    assert any("0 primary descriptors" in e for e in _errors(root))


def test_workflow_block_must_match(root: Path) -> None:
    """Path, ids and checksum of x-ga4gh-workflow match the version."""
    schema = _read(_folder(root) / "ga4gh-io.schema.json")
    schema["x-ga4gh-workflow"]["primary_descriptor_path"] = "other.nf"
    schema["x-ga4gh-workflow"]["checksum"][0]["checksum"] = "0" * 64
    _set_schema(root, schema)
    errors = " | ".join(_errors(root))
    assert "primary_descriptor_path" in errors
    assert "x-ga4gh-workflow doesn't match" in errors


def test_workflow_block_without_checksum(root: Path) -> None:
    """A workflow block whose checksum can't be compared isn't verified."""
    schema = _read(_folder(root) / "ga4gh-io.schema.json")
    del schema["x-ga4gh-workflow"]["checksum"]
    _set_schema(root, schema)
    assert any("no checksum compared" in e for e in _errors(root))


def test_tool_payload(root: Path) -> None:
    """tool.json fits ToolRegister and has no versions."""
    path = root / "nextflow" / TOOL / "tool.json"
    tool = _read(path)
    del tool["organization"]
    tool["versions"] = [{"id": "x"}]
    _write(path, tool)
    errors = " | ".join(_errors(root))
    assert "ToolRegister" in errors
    assert "versions must be empty" in errors


def test_missing_tool_payload_and_versions(root: Path) -> None:
    """A tool folder needs tool.json and at least one version."""
    folder = root / "nextflow" / TOOL
    (folder / "tool.json").unlink()
    shutil.rmtree(folder / VERSION)
    assert _errors(root) == [
        f"nextflow/{TOOL}: no tool.json",
        f"nextflow/{TOOL}: no versions",
    ]


def test_empty_catalogue(tmp_path: Path) -> None:
    """A catalogue without tools is an error."""
    assert _errors(tmp_path) == [f"{tmp_path}: no tools"]


def test_invalid_json_is_reported(root: Path) -> None:
    """Malformed files are listed as problems, not tracebacks."""
    (_folder(root) / "test-values.json").write_text("{")
    (root / "nextflow" / TOOL / "tool.json").write_text("{")
    errors = " | ".join(_errors(root))
    assert "tool.json: invalid JSON" in errors
    assert f"{VERSION}: invalid JSON" in errors


@pytest.mark.parametrize("text", ["[]", "1", "null"])
def test_a_tool_payload_that_is_no_object(root: Path, text: str) -> None:
    """A tool.json that isn't an object is a problem, not a traceback."""
    (root / "nextflow" / TOOL / "tool.json").write_text(text)
    errors = " | ".join(_errors(root))
    assert "tool.json" in errors


@pytest.mark.parametrize(
    "name", ["ga4gh-io.schema.json", "test-values.json", "version.json"]
)
def test_version_files_that_are_no_objects(root: Path, name: str) -> None:
    """Version files that aren't JSON objects are problems."""
    (_folder(root) / name).write_text("[]")
    assert f"{name}: not a JSON object" in " | ".join(_errors(root))


def test_a_version_file_that_is_a_folder(root: Path) -> None:
    """An expected file that is a folder is a problem, not a traceback."""
    path = _folder(root) / "test-values.json"
    path.unlink()
    path.mkdir()
    assert "test-values.json: not a file" in " | ".join(_errors(root))
