#!/usr/bin/env python3
"""Check the workflow catalogue (``catalogue/``).

Every workflow version of the catalogue is a folder
``catalogue/<language>/<tool id>/<version id>/`` with three files:

- ``ga4gh-io.schema.json``: the GA4GH I/O Schema of its inputs and outputs;
- ``test-values.json``: the input values of its test profile;
- ``version.json``: the TRS-Filer payload of the tool version
  (``PUT /tools/{id}/versions/{version_id}``).

Next to the version folders, ``tool.json`` is the payload of the tool
(``PUT /tools/{id}``), without versions. The check validates the schemas
against the GA4GH I/O Schema profile of the pinned ``ga4gh-io-schema``
package, the test values against their schema, the payloads against the
OpenAPI specification of TRS-Filer in ``catalogue/openapi/``, and that ids,
checksums and the embedded I/O Schema agree.

Run ``python scripts/catalogue.py`` from the repository root; it lists every
problem and exits with 1 if there is one.
"""

import argparse
import hashlib
import json
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import jsonschema
import yaml
from ga4gh_io_schema.validator import validate_schema
from ga4gh_io_schema.wes import TranslationError, to_workflow_params
from ga4gh_io_schema.workflow import check_workflow
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT7

REPO_ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = REPO_ROOT / "catalogue"
# The OpenAPI files of TRS-Filer, merged in this order (`api.specs.trs.path`
# of its `config.yaml`, without the service info, which no payload uses)
OPENAPI_FILES = ("20250902.4854e2f.openapi.yaml", "additions.openapi.yaml")
OPENAPI_DIR = CATALOGUE / "openapi" / "trs-filer-0.6.0"
SPEC_URI = "urn:trs-filer:openapi"
# Test data may live on S3 (e.g. nf-core/sarek's test profile)
ALLOWED_SCHEMES = ("drs", "https", "s3")
LANGUAGES = {"nextflow": "NFL", "snakemake": "SMK", "wdl": "WDL"}
SCHEMA_FILE = "ga4gh-io.schema.json"
VALUES_FILE = "test-values.json"
VERSION_FILE = "version.json"
TOOL_FILE = "tool.json"


def merge(base: Any, addition: Any) -> Any:
    """Merge an OpenAPI addition into a base, as TRS-Filer (FOCA) does.

    Mappings are merged key by key, ``None`` in the addition removes a key,
    and any other value of the addition (lists included) replaces that of
    the base.

    Args:
        base: The base document.
        addition: The document merged into it.

    Returns:
        The merged document; the inputs are left unchanged.
    """
    if not isinstance(base, dict) or not isinstance(addition, dict):
        return addition
    merged = dict(base)
    for key, value in addition.items():
        if value is None:
            merged.pop(key, None)
        elif key in merged:
            merged[key] = merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_openapi(directory: Path = OPENAPI_DIR) -> dict[str, Any]:
    """Load and merge the OpenAPI files of TRS-Filer.

    Args:
        directory: The folder with the files of ``OPENAPI_FILES``.

    Returns:
        The merged specification.
    """
    spec: dict[str, Any] = {}
    for name in OPENAPI_FILES:
        spec = merge(spec, yaml.safe_load((directory / name).read_text()))
    return spec


def payload_errors(
    spec: Mapping[str, Any], schema_name: str, payload: Any
) -> list[str]:
    """Validate a payload against a schema of the OpenAPI components.

    Args:
        spec: The merged OpenAPI specification.
        schema_name: The name of the schema in ``components.schemas``.
        payload: The payload.

    Returns:
        One message per validation error.
    """
    registry: Registry[Any] = Registry().with_resource(
        SPEC_URI, Resource.from_contents(dict(spec), default_specification=DRAFT7)
    )
    validator = jsonschema.Draft7Validator(
        {"$ref": f"{SPEC_URI}#/components/schemas/{schema_name}"},
        registry=registry,
    )
    return [
        f"{schema_name}: {error.message} (at {error.json_path})"
        for error in sorted(validator.iter_errors(payload), key=str)
    ]


def sha256(text: str) -> str:
    """Return the hex SHA-256 digest of a text in UTF-8."""
    return hashlib.sha256(text.encode()).hexdigest()


def _checksums(wrapper: Mapping[str, Any]) -> dict[str, str]:
    """Map checksum types of a file wrapper to their (lower-case) digests."""
    return {
        str(item.get("type", "")).lower(): str(item.get("checksum", "")).lower()
        for item in wrapper.get("checksum", [])
        if isinstance(item, dict)
    }


def check_version(
    folder: Path, tool_id: str, descriptor_type: str, spec: Mapping[str, Any]
) -> list[str]:
    """Check one workflow version folder.

    Args:
        folder: The version folder; its name is the version id.
        tool_id: The tool id (the name of the parent folder).
        descriptor_type: The TRS descriptor type of the language (e.g. NFL).
        spec: The merged OpenAPI specification of TRS-Filer.

    Returns:
        One message per problem.
    """
    names = sorted(path.name for path in folder.iterdir())
    expected = sorted((SCHEMA_FILE, VALUES_FILE, VERSION_FILE))
    if names != expected:
        return [f"files are {names}, expected {expected}"]
    errors = [
        f"{name}: not a file" for name in expected if not (folder / name).is_file()
    ]
    if errors:
        return errors
    schema_text = (folder / SCHEMA_FILE).read_text()
    try:
        schema = json.loads(schema_text)
        values = json.loads((folder / VALUES_FILE).read_text())
        version = json.loads((folder / VERSION_FILE).read_text())
    except ValueError as error:
        return [f"invalid JSON: {error}"]
    parsed = {SCHEMA_FILE: schema, VALUES_FILE: values, VERSION_FILE: version}
    errors = [
        f"{name}: not a JSON object"
        for name, document in parsed.items()
        if not isinstance(document, dict)
    ]
    if errors:
        return errors
    try:
        validate_schema(schema)
    except jsonschema.ValidationError as error:
        errors.append(f"{SCHEMA_FILE}: {error.message} (at {error.json_path})")
        return errors
    try:
        to_workflow_params(schema, values, allowed_schemes=ALLOWED_SCHEMES)
    except (TranslationError, jsonschema.ValidationError) as error:
        errors.append(f"{VALUES_FILE}: {error}")
    version_errors = payload_errors(spec, "ToolVersionRegister", version)
    if version_errors:
        # The checks below rely on its structure
        return errors + [f"{VERSION_FILE}: {e}" for e in version_errors]
    files = [f for f in version.get("files", []) if isinstance(f, dict)]
    primary = [f for f in files if f["tool_file"]["file_type"] == "PRIMARY_DESCRIPTOR"]
    io_schemas = [f for f in files if f["tool_file"]["file_type"] == "IO_SCHEMA"]
    if descriptor_type not in version.get("descriptor_type", []):
        errors.append(f"{VERSION_FILE}: descriptor_type lacks {descriptor_type}")
    for entry in files:
        path = entry["tool_file"]["path"]
        if entry["type"] != descriptor_type:
            errors.append(f"{VERSION_FILE}: {path} isn't of type {descriptor_type}")
        if "sha-256" not in _checksums(entry["file_wrapper"]):
            errors.append(f"{VERSION_FILE}: {path} has no sha-256 checksum")
    if len(io_schemas) != 1:
        errors.append(
            f"{VERSION_FILE}: {len(io_schemas)} files of type IO_SCHEMA, expected 1"
        )
    else:
        wrapper = io_schemas[0]["file_wrapper"]
        if wrapper.get("content") != schema_text:
            errors.append(
                f"{VERSION_FILE}: the IO_SCHEMA content differs from {SCHEMA_FILE}"
            )
        elif _checksums(wrapper).get("sha-256") != sha256(schema_text):
            errors.append(
                f"{VERSION_FILE}: the IO_SCHEMA checksum doesn't match its content"
            )
    if len(primary) != 1:
        errors.append(f"{VERSION_FILE}: {len(primary)} primary descriptors, expected 1")
        return errors
    workflow = schema.get("x-ga4gh-workflow", {})
    if workflow.get("primary_descriptor_path") != primary[0]["tool_file"]["path"]:
        errors.append(
            f"{SCHEMA_FILE}: primary_descriptor_path isn't that of {VERSION_FILE}"
        )
    result = check_workflow(
        schema,
        trs_tool_id=tool_id,
        trs_version_id=folder.name,
        descriptor_type=descriptor_type,
        checksums=primary[0]["file_wrapper"].get("checksum", []),
    )
    if not result.verified:
        errors.append(
            f"{SCHEMA_FILE}: x-ga4gh-workflow doesn't match the version: "
            f"{result.mismatch_message or 'no checksum compared'}"
        )
    return errors


def check_tool(
    folder: Path, descriptor_type: str, spec: Mapping[str, Any]
) -> Iterator[str]:
    """Check one tool folder and its versions.

    Args:
        folder: The tool folder; its name is the tool id.
        descriptor_type: The TRS descriptor type of the language.
        spec: The merged OpenAPI specification of TRS-Filer.

    Yields:
        One message per problem, prefixed with the folder.
    """
    prefix = f"{folder.parent.name}/{folder.name}"
    tool_path = folder / TOOL_FILE
    if not tool_path.is_file():
        yield f"{prefix}: no {TOOL_FILE}"
    else:
        try:
            tool = json.loads(tool_path.read_text())
        except ValueError as json_error:
            yield f"{prefix}/{TOOL_FILE}: invalid JSON: {json_error}"
        else:
            for error in payload_errors(spec, "ToolRegister", tool):
                yield f"{prefix}/{TOOL_FILE}: {error}"
            if not isinstance(tool, dict):
                yield f"{prefix}/{TOOL_FILE}: not a JSON object"
            elif tool.get("versions") != []:
                yield f"{prefix}/{TOOL_FILE}: versions must be empty (added one by one)"
    versions = sorted(path for path in folder.iterdir() if path.is_dir())
    if not versions:
        yield f"{prefix}: no versions"
    for version in versions:
        for error in check_version(version, folder.name, descriptor_type, spec):
            yield f"{prefix}/{version.name}: {error}"


def check_catalogue(
    root: Path = CATALOGUE, openapi_dir: Path = OPENAPI_DIR
) -> list[str]:
    """Check every tool of the catalogue.

    Args:
        root: The catalogue folder, with one folder per language.
        openapi_dir: The folder with the OpenAPI files of TRS-Filer.

    Returns:
        One message per problem; empty if there is none.
    """
    spec = load_openapi(openapi_dir)
    errors: list[str] = []
    tools = 0
    for language, descriptor_type in LANGUAGES.items():
        language_dir = root / language
        if not language_dir.is_dir():
            continue
        for folder in sorted(p for p in language_dir.iterdir() if p.is_dir()):
            tools += 1
            errors += check_tool(folder, descriptor_type, spec)
    if not tools:
        errors.append(f"{root}: no tools")
    return errors


def main(argv: Sequence[str] | None = None) -> int:
    """Check the catalogue and print every problem.

    Args:
        argv: Command-line arguments (default: those of the process).

    Returns:
        The exit status: 0 without problems, 1 otherwise.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--root", type=Path, default=CATALOGUE, help="catalogue folder")
    parser.add_argument(
        "--openapi-dir",
        type=Path,
        default=OPENAPI_DIR,
        help="folder of TRS-Filer's OpenAPI files",
    )
    args = parser.parse_args(argv)
    errors = check_catalogue(args.root, args.openapi_dir)
    for error in errors:
        print(error)
    if not errors:
        print("catalogue OK")
    return 1 if errors else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
