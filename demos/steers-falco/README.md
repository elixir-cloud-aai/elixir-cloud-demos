# Demonstrator steers-falco

The ELIXIR-STEERS benchmark workflow `steers_falco` of
[scorreard/steers_test](https://github.com/scorreard/steers_test) (commit
[254b8c4](https://github.com/scorreard/steers_test/tree/254b8c4be39072657e8bda884a3867d6770f0fdd/steers_falco)),
a Nextflow workflow, ported to Snakemake and WDL. It is the sibling of
`steers_fastqc` ([`steers-fastqc`](../steers-fastqc/README.md)) with
[Falco](https://github.com/smithlabcode/falco) in place of FastQC; all other
steps are the same. It was written for the
[ELIXIR-STEERS](https://cordis.europa.eu/project/id/101131096) work on the
TES gateway.

| Engine | File | Tested with |
| --- | --- | --- |
| Nextflow (the original) | `steers_falco/main.nf` of scorreard/steers_test | Nextflow 25.10.4 |
| Snakemake | [`snakemake/Snakefile`](snakemake/Snakefile) | Snakemake 9.17.3 |
| WDL 1.0 | [`wdl/steers_falco.wdl`](wdl/steers_falco.wdl) | miniwdl 1.12.1 |

The workflow catalogue describes both ports (GA4GH I/O Schema, test values,
TRS-Filer payloads): [`catalogue/snakemake/steers-test-falco-smk`](../../catalogue/snakemake/steers-test-falco-smk)
and [`catalogue/wdl/steers-test-falco-wdl`](../../catalogue/wdl/steers-test-falco-wdl).

## What the workflow does

Four steps on one file of HiFi reads (gzipped FASTQ):

1. **Falco** on the reads: `<id>_report.html`, `<id>_fastqc_data.txt` (in
   FastQC's format) and `<id>_summary.txt`.
2. **cutadapt**, 3. **hifiasm** and 4. **software versions**, as in
   [`steers-fastqc`](../steers-fastqc/README.md#what-the-workflow-does).

The ports run the same commands as the Nextflow workflow's processes (from
nf-core/modules), in the same container images, pinned by digest only.
Falco's is `quay.io/biocontainers/falco` (tag `1.2.1--h867801b_3`); the others
are those of `steers-fastqc`.

## Parameters and resources

The parameters, their checks and their defaults are those of
[`steers-fastqc`](../steers-fastqc/README.md#parameters), except that `id` is
`test-steers-falco` by default.

Each step asks for the resources of its Nextflow process label, capped by
`max_cpus` and `max_memory_gb`: Falco and the software versions 1 CPU and
6 GB, cutadapt and hifiasm 6 CPUs and 36 GB. So Falco asks for less than
FastQC does in `steers_fastqc` (6 CPUs and 36 GB).

## How to run it

The test input is the repository's `test_hifi.fastq.gz` (3 MB):
`https://raw.githubusercontent.com/scorreard/steers_test/254b8c4be39072657e8bda884a3867d6770f0fdd/test_hifi.fastq.gz`.

**Snakemake** (9.17.3; containers need Apptainer or Singularity):

```sh
snakemake -s demos/steers-falco/snakemake/Snakefile --cores 2 \
  --sdm apptainer --directory /tmp/steers-falco-smk \
  --config input=<URL of the reads> max_cpus=2 max_memory_gb=6 \
    hifiasm_args=-f0 container_prefix=docker://
```

**WDL** (miniwdl 1.12.1 with Docker):

```sh
cat > inputs.json <<'EOF'
{"steers_falco.reads": "<URL of the reads>", "steers_falco.max_cpus": 2,
 "steers_falco.max_memory_gb": 6, "steers_falco.hifiasm_args": "-f0"}
EOF
miniwdl run demos/steers-falco/wdl/steers_falco.wdl -i inputs.json
```

**Through a GA4GH WES service** such as Conquest: as described for
[`steers-fastqc`](../steers-fastqc/README.md#how-to-run-it), with this
folder's paths and `steers_falco` as the prefix of the WDL inputs.

Jobs may write only to their declared outputs (and `/tmp`): see
[`steers-fastqc`](../steers-fastqc/README.md#where-jobs-may-write).

## Differences to the Nextflow workflow

Those of the ports of `steers_fastqc`
([list](../steers-fastqc/README.md#differences-to-the-nextflow-workflow)), and:

- **The name of the reads:** Falco writes the file name of its input into
  each of its outputs, and Nextflow keeps the name of a file that it stages.
  To get the same outputs, the Snakemake port gives Falco the reads under the
  file name in their URL (without the query; characters other than letters,
  digits, `.`, `_` and `-` become `_`), and the WDL port under the name that
  the engine gives them. With miniwdl, that is the name in the URL too, so the
  outputs are the same for names of these characters only.
- **Names that don't tell the format:** Falco finds out the format of the
  reads from the name. If it doesn't end in `.fastq.gz` or `.fq.gz` (for
  example `https://example.org/reads.fastq.gz/content`), the ports use
  `<id>.fastq.gz` instead, where the Nextflow workflow fails.
- **Software versions:** the entry that the ports' name replaces is
  `nf-core/steersfalco`.

## What has been run

On a laptop (Linux x86_64), on the test input with 2 CPUs, 6 GB and `-f0`, on
30 December 2026: Nextflow 25.10.4 (`-profile docker`, with
`--custom_config_base` pointing at `demos/steers-nf-bench`), Snakemake 9.17.3
(`--sdm apptainer`, Apptainer) and miniwdl 1.12.1 (Docker). All steps
completed with each engine. The outputs compared across the three engines:

| Output | Across the three engines |
| --- | --- |
| Trimmed reads (`<id>.trim.fastq.gz`), uncompressed | identical |
| Falco's `<id>_fastqc_data.txt` and `<id>_summary.txt` | identical, also to the results that the upstream repository holds |
| hifiasm's five graphs and `<id>.ovlp.*.bin` | identical |
| Falco's `<id>_report.html` | differs only in the time of the run |
| cutadapt's log | differs in the paths of its command line |
| hifiasm's `<id>.ec.bin` and log | differ between runs |
| `software_versions.yml` | the same tools and versions; the `Workflow` entry names the engine and the port |

Port version 1.0.1 of the Snakemake port, which changes only how the last job
reads the versions, was run the same way next to 1.0.0 on 2 January 2027: the
results are the same, except for the port's version in `software_versions.yml`
and what differs between any two runs (Falco's report, hifiasm's `ec.bin` and
log).

## Licence

The ports are under the Apache License 2.0 of this repository. Their
commands follow the nf-core modules that the Nextflow workflow uses
([nf-core/modules](https://github.com/nf-core/modules), MIT License).
