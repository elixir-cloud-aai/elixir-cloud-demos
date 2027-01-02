# Workflow catalogue

Real-world workflows, each at one released version (the STEERS workflows
at a pinned commit, and our Snakemake and WDL ports of them at a port
version), described so that clients
and services can use them as tests and benchmarks: a [GA4GH I/O
Schema][io-schema] of their inputs and outputs, the input values of their test
profile, and the payloads to register them in a [TRS-Filer][trs-filer]
instance (GA4GH Tool Registry Service, TRS 2.0).

| Tool id | Version | Workflow | Commit | Patterns in its code and test run |
| --- | --- | --- | --- | --- |
| `nf-core-rnaseq` | `3.28.0` | [nf-core/rnaseq](https://nf-co.re/rnaseq) | [f24c6c0](https://github.com/nf-core/rnaseq/tree/f24c6c0e9469d04975d87c3a8bf9020800978782) | 156 tasks; optional outputs, brace globs, `stageAs`, outputs in subdirectories of the task |
| `nf-core-sarek` | `3.12.0` | [nf-core/sarek](https://nf-co.re/sarek) | [786a11b](https://github.com/nf-core/sarek/tree/786a11bb4f989751d1c4bb87908ffc6096635ff3) | 22 tasks; optional outputs, brace globs, `stageAs`, `publishDir` per sample |
| `nf-core-methylseq` | `5.0.0` | [nf-core/methylseq](https://nf-co.re/methylseq) | [46c8b0a](https://github.com/nf-core/methylseq/tree/46c8b0a474ec379d4bd6b20d7f496c7d32455cc5) | 32 tasks; optional outputs, brace globs, `stageAs`, index directories as outputs |
| `nextflow-io-rnaseq-nf` | `v2.4` | [nextflow-io/rnaseq-nf](https://github.com/nextflow-io/rnaseq-nf) | [bad0c70](https://github.com/nextflow-io/rnaseq-nf/tree/bad0c709877f5091b27db3a7f38118424e242e3c) | 4 tasks; directories as outputs, data bundled with the workflow |
| `epi2me-labs-wf-alignment` | `v1.2.6` | [epi2me-labs/wf-alignment](https://github.com/epi2me-labs/wf-alignment) | [c84a379](https://github.com/epi2me-labs/wf-alignment/tree/c84a3790700fda06c5d54863dc813f8ec29529dd) | 52 tasks; outputs in subdirectories of the task (`fastq_chunks/*.fastq.gz`), `stageAs` |
| `steers-test-fastqc` | `254b8c4` | `steers_fastqc` of [scorreard/steers_test](https://github.com/scorreard/steers_test) | [254b8c4](https://github.com/scorreard/steers_test/tree/254b8c4be39072657e8bda884a3867d6770f0fdd/steers_fastqc) | ELIXIR-STEERS benchmark workflow (FastQC, cutadapt, hifiasm) |
| `steers-test-falco` | `254b8c4` | `steers_falco` of [scorreard/steers_test](https://github.com/scorreard/steers_test) | [254b8c4](https://github.com/scorreard/steers_test/tree/254b8c4be39072657e8bda884a3867d6770f0fdd/steers_falco) | ELIXIR-STEERS benchmark workflow (Falco, cutadapt, hifiasm) |
| `steers-test-fastqc-smk` | `1.0.1` | Snakemake port of `steers_fastqc` ([`demos/steers-fastqc`](../demos/steers-fastqc/README.md)) | (embedded) | ELIXIR-STEERS benchmark workflow (FastQC, cutadapt, hifiasm) as Snakemake |
| `steers-test-fastqc-wdl` | `1.0.0` | WDL port of `steers_fastqc` ([`demos/steers-fastqc`](../demos/steers-fastqc/README.md)) | (embedded) | ELIXIR-STEERS benchmark workflow (FastQC, cutadapt, hifiasm) as WDL 1.0 |
| `steers-test-falco-smk` | `1.0.1` | Snakemake port of `steers_falco` ([`demos/steers-falco`](../demos/steers-falco/README.md)) | (embedded) | ELIXIR-STEERS benchmark workflow (Falco, cutadapt, hifiasm) as Snakemake |
| `steers-test-falco-wdl` | `1.0.0` | WDL port of `steers_falco` ([`demos/steers-falco`](../demos/steers-falco/README.md)) | (embedded) | ELIXIR-STEERS benchmark workflow (Falco, cutadapt, hifiasm) as WDL 1.0 |

The five public workflows were run with their test profiles through a TES
backend (Funnel) with Nextflow 25.10.4 and 26.10.7 in
[generic-issues#264](https://github.com/elixir-cloud-aai/generic-issues/issues/264),
which lists the results; the STEERS workflows in
[`demos/steers-nf-bench`](../demos/steers-nf-bench/README.md), and the
ports in [`demos/steers-fastqc`](../demos/steers-fastqc/README.md) and
[`demos/steers-falco`](../demos/steers-falco/README.md).

## Layout

```text
catalogue/
  <language>/<tool id>/            nextflow (NFL), snakemake (SMK) or wdl (WDL)
    tool.json                      payload of PUT /tools/{id} (no versions)
    <version id>/
      ga4gh-io.schema.json         GA4GH I/O Schema of inputs and outputs
      test-values.json             input values of the test profile
      version.json                 payload of PUT /tools/{id}/versions/{version_id}
  openapi/trs-filer-0.6.0/         TRS-Filer's OpenAPI files, for the check
```

- The I/O Schemas follow the profile of
  [ga4gh-io-schema][io-schema] at commit
  [f85b042](https://github.com/elixir-cloud-aai/ga4gh-io-schema/tree/f85b0422a02fcab92e117e2a37d94686d1b2eeb7)
  (the proposal has no releases; `pyproject.toml` pins the commit). Their
  `x-ga4gh-workflow` block names the tool and version ids and the SHA-256
  checksum of the primary descriptor (`main.nf`) at the release commit.
- `version.json` points to `main.nf` and `nextflow.config` (and for
  rnaseq-nf, its modules) by URL at the release commit, each with its SHA-256
  checksum, and embeds the I/O Schema as a file of type `IO_SCHEMA` (a
  TRS-Filer extension). Versions are production versions (`is_production`)
  and not verified.
- The Snakemake and WDL ports live in this repository, so their
  `version.json` embeds the primary descriptor (`content`, with its SHA-256
  checksum) instead of pointing to it at a commit: the entry doesn't depend
  on the commit that merges it. A test (`tests/test_steers_ports.py`) checks
  that the embedded descriptor is the file in the demo's folder;
  change both together, and give the port a new version id when it changes
  (rename the version's folder; the old version stays in the git history).
  Their `descriptor_type_version` is the language version that GA4GH WES
  services list for them: the Snakemake version (`9.17.3`, as Conquest lists
  it) and `1.0` for WDL. The WDL I/O Schema names the entry point
  (for example `steers_fastqc`) and maps the input `input` to the WDL input `reads`
  (`x-ga4gh-parameter`); the globs of the Snakemake outputs are relative to
  Snakemake's working directory.
- `openapi/trs-filer-0.6.0/` holds `20250902.4854e2f.openapi.yaml` and
  `additions.openapi.yaml` of [TRS-Filer][trs-filer] at commit
  [f1e6e0d](https://github.com/elixir-cloud-aai/trs-filer/tree/f1e6e0dc8a344834b17a94b6020130d282fa91e5)
  (v0.6.0), unchanged (Apache License 2.0).

## Test values

`test-values.json` holds the parameters that the workflow's test profile sets
(`conf/test.config` of nf-core pipelines), with `outdir` set to a relative
path. Run a workflow with them and the profile of your container engine,
for example `-profile docker` (the values replace the test profile). Remarks:

- **nf-core/rnaseq**: the test profile runs many tools whose images add up to
  about 16 GB; generic-issues#264 skipped some with `--skip_bbsplit true
  --skip_qualimap true --skip_rseqc true --skip_dupradar true
  --skip_deseq2_qc true --skip_biotype_qc true`.
- **nf-core/sarek**: the test profile sets `sentieon_dnascope_model` to an
  `s3://` path on AWS (`s3://ngi-igenomes/...`), which nf-schema checks
  although the test run (Strelka) never reads it. The test values give the
  same public object as an `https://` URL instead: where Nextflow's S3
  client points at another object store (for example a WES's own, as with
  Conquest), the `s3://` path fails with `NoSuchBucket`
  ([generic-issues#264](https://github.com/elixir-cloud-aai/generic-issues/issues/264)).
- **epi2me-labs/wf-alignment**: the values are relative paths into the
  workflow's demo data, which must be unpacked next to the run:
  `wf-alignment-demo.tar.gz` from
  `https://ont-exd-int-s3-euwst1-epi2me-labs.s3.amazonaws.com/wf-alignment/`
  (SHA-256 `97fe05d15f1b06cb6bd598f338d2dc6f8c2fc7854895c32be93ab052562419c4`).
- **STEERS workflows**: the values are those of the benchmark
  ([`demos/steers-nf-bench`](../demos/steers-nf-bench/README.md)): the test
  reads of the repository, 2 CPUs, 6 GB and the config folder of this
  repository at a pinned commit.
- **Snakemake and WDL ports**: the same reads, 2 CPUs, 6 GB and `-f0` for
  hifiasm (`hifiasm_args`), which the Nextflow workflow gets from the config
  folder above.

## Check

CI runs, and you can run from the repository root (after `uv sync`):

```bash
uv run python scripts/catalogue.py
```

It validates each I/O Schema against the profile, the test values against
their schema (file references may use `drs`, `https` and `s3`), the payloads
against TRS-Filer's `ToolRegister` and `ToolVersionRegister`, and that the
ids, the checksums of the primary descriptor and the embedded I/O Schema
agree. It doesn't fetch the descriptors, so nothing here checks that their
checksums match the files at the URLs: compute them from the checkout at the
release commit when you add a version (`sha256sum main.nf`).

## Registration in TRS-Filer

`scripts/register_trs.py` adds the tools and versions of a payload folder to a
TRS-Filer instance. It is a dry run unless you pass `--apply`. It skips tools
and versions that exist and never changes them; it doesn't compare an
existing version's content with the catalogue. It adds versions to an existing
tool only if its organization, name and tool class are those of `tool.json`
(else another tool has the id, and it stops). It stops at the first unexpected
answer (redirects included: it never follows them, so the token goes to no
other host; `--base-url` must be an https URL; an answer that takes more than
5 minutes in all counts as no answer). It appends two lines per `PUT` to a log
file (`--log`, default `trs-registration.log.jsonl`): one with status `null`
before it sends the request, one with the answer's status after it (0: no
answer, the change may have been made); a `null` line without a second one
means the run was cut during that `PUT`. Run it again to continue where it
stopped. The dry run reads anonymously: on instances that need a login for
reads, and for tools pending approval that only their owner sees, it differs
from `--apply`.

Run one registration per instance at a time: TRS-Filer 0.6.0 has no
create-only write (its `PUT` replaces), so a tool or version that another
writer adds between the script's `GET` and its `PUT` is overwritten.

```bash
# Dry run: reads only, says what it would add
uv run python scripts/register_trs.py --payloads catalogue/nextflow \
  --base-url https://trs.example.org/ga4gh/trs/v2

# Add what is missing (token in the environment, never on the command line)
export TRS_FILER_TOKEN=...
uv run python scripts/register_trs.py --payloads catalogue/nextflow \
  --base-url https://trs.example.org/ga4gh/trs/v2 --apply
```

Each language has a payload folder of its own: register the ports with
`--payloads catalogue/snakemake` and `--payloads catalogue/wdl`, one run
each.

Credential: TRS-Filer lets any authenticated user add a tool, and makes them
its owner; versions of an existing tool need its owner or maintainer role (or
an admin). `TRS_FILER_TOKEN` must be an access token (RFC 9068 JWT) of an
issuer the instance accepts, with an audience in its configured audiences
(`security.auth` of TRS-Filer's `config.yaml`). Pass `--tool <id>` (repeatable)
to register only some tools.

## Adding a workflow version

1. Check out the workflow at its release commit and convert its
   `nextflow_schema.json` (if it has one) with the pinned converter, naming
   the outputs that its test run publishes:

   ```bash
   uv run ga4gh-io-schema convert nextflow <checkout>/nextflow_schema.json \
     -o ga4gh-io.schema.json \
     --out-file multiqc_report=multiqc/multiqc_report.html \
     --out-files alignments='*.bam' --out-dir pipeline_info=pipeline_info
   ```

   Workflows without a parameter schema need a hand-written one.
2. Add the `x-ga4gh-workflow` block (tool and version ids, `NFL`, `DSL2`,
   `main.nf` and its SHA-256 checksum at the commit), and set `$schema` to
   the profile's URL.
3. Write `test-values.json` from the test profile, and `tool.json` and
   `version.json` like those of the other entries (URLs at the commit,
   SHA-256 checksums, the schema embedded with its checksum).
4. Run `uv run python scripts/catalogue.py` until it passes. The I/O Schema
   is embedded in `version.json` a second time: after every schema change,
   copy it there again with its new SHA-256 checksum (the check reports a
   difference).

[io-schema]: https://github.com/elixir-cloud-aai/ga4gh-io-schema
[trs-filer]: https://github.com/elixir-cloud-aai/trs-filer
