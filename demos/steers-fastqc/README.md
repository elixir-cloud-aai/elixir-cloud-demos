# Demonstrator steers-fastqc

The ELIXIR-STEERS benchmark workflow `steers_fastqc` of
[scorreard/steers_test](https://github.com/scorreard/steers_test) (commit
[254b8c4](https://github.com/scorreard/steers_test/tree/254b8c4be39072657e8bda884a3867d6770f0fdd/steers_fastqc)),
a Nextflow workflow, ported to Snakemake and WDL, so that one workflow can be
run and compared through three workflow engines, for example through a GA4GH
WES service and a TES gateway. It was written for the
[ELIXIR-STEERS](https://cordis.europa.eu/project/id/101131096) work on the
TES gateway.

| Engine | File | Tested with |
| --- | --- | --- |
| Nextflow (the original) | `steers_fastqc/main.nf` of scorreard/steers_test | Nextflow 25.10.4 |
| Snakemake | [`snakemake/Snakefile`](snakemake/Snakefile) | Snakemake 9.17.3 |
| WDL 1.0 | [`wdl/steers_fastqc.wdl`](wdl/steers_fastqc.wdl) | miniwdl 1.12.1 |

The workflow catalogue describes both ports (GA4GH I/O Schema, test values,
TRS-Filer payloads): [`catalogue/snakemake/steers-test-fastqc-smk`](../../catalogue/snakemake/steers-test-fastqc-smk)
and [`catalogue/wdl/steers-test-fastqc-wdl`](../../catalogue/wdl/steers-test-fastqc-wdl).

## What the workflow does

Four steps on one file of HiFi reads (gzipped FASTQ):

1. **FastQC** on the reads: `<id>_fastqc.html` and `<id>_fastqc.zip`.
2. **cutadapt** on the reads (no adapter given, so it only re-compresses
   them): `<id>.trim.fastq.gz` and `<id>.cutadapt.log`.
3. **hifiasm** on the trimmed reads: contig and unitig graphs
   (`<id>.bp.p_ctg.gfa`, `<id>.bp.p_utg.gfa`, `<id>.bp.r_utg.gfa`,
   `<id>.bp.hap1.p_ctg.gfa`, `<id>.bp.hap2.p_ctg.gfa`), its binary files
   (`<id>.ec.bin`, `<id>.ovlp.source.bin`, `<id>.ovlp.reverse.bin`) and its
   log (`<id>.stderr.log`).
4. **Software versions** of the three tools (`software_versions.yml`).

The ports run the same commands as the Nextflow workflow's processes (from
nf-core/modules), in the same container images, pinned by digest only
(Apptainer refuses references with both a tag and a digest):

| Step | Image (tag) |
| --- | --- |
| FastQC | `quay.io/biocontainers/fastqc` (`0.12.1--hdfd78af_0`) |
| cutadapt | `community.wave.seqera.io/library/cutadapt` (`5.0--991bbd2e184b7014`) |
| hifiasm | `quay.io/biocontainers/hifiasm` (`0.25.0--h5ca1c30_0`) |
| Software versions | `quay.io/biocontainers/multiqc` (`1.17--pyhdfd78af_0`) |

## Parameters

| Snakemake (config) | WDL (input) | Nextflow | Default | Meaning |
| --- | --- | --- | --- | --- |
| `input` | `reads` | `--input` | (required) | The reads: an https URL (Snakemake; redirects only to https URLs); a `File`, also a URL with engines that download them (miniwdl does) |
| `id` | `id` | `--id` | `test-steers-fastqc` | Prefix of the output files: a letter or digit, then letters, digits, `_` and `-` (no `.`: FastQC strips extensions such as `.fq` from its reports' names) |
| `max_cpus` | `max_cpus` | `--max_cpus` | 16 | CPUs per step at most |
| `max_memory_gb` | `max_memory_gb` | `--max_memory` | 128 | Memory per step at most, in GB (Nextflow: a memory unit such as `6.GB`) |
| `hifiasm_args` | `hifiasm_args` | `ext.args` of `HIFIASM` in a config | `""` | Extra arguments of hifiasm, for example `-f0` (letters, digits, spaces and `. _ = , -`); none that changes which files hifiasm writes (such as `--primary`, or Hi-C and trio options): its outputs are fixed |
| `outdir` | - | `--outdir` | `results` | Output folder, relative, not in `reads/` or `versions/` (WDL engines decide where outputs go; the catalogue fixes it to `results`) |
| `container_prefix` | - | - | `""` | `docker://` for local runs with Snakemake's Apptainer support (see below) |

Each step asks for the resources of its Nextflow process label, capped by
`max_cpus` and `max_memory_gb` as the Nextflow workflow's `check_max()` caps
them: FastQC, cutadapt and hifiasm 6 CPUs and 36 GB, the software versions
1 CPU and 6 GB. The ELIXIR-STEERS benchmark runs all three engines with 2
CPUs, 6 GB and `-f0` for hifiasm, which turns off its 16 GB k-mer Bloom filter
for the small test input (see [`steers-nf-bench`](../steers-nf-bench/README.md)).

Both ports check `id`, `hifiasm_args`, `max_cpus` and `max_memory_gb` (at
least 1), since these values end up in command lines and file names: the
Snakemake port stops before planning, the WDL port fails its first job (WDL 1.0
can't stop a workflow on a value, so the jobs get the values with disallowed
characters removed and fail first thing if anything was removed). The I/O
Schemas of the catalogue state the same patterns for clients.

## How to run it

The test input is the repository's `test_hifi.fastq.gz` (3 MB):
`https://raw.githubusercontent.com/scorreard/steers_test/254b8c4be39072657e8bda884a3867d6770f0fdd/test_hifi.fastq.gz`.

**Snakemake** (9.17.3; containers need Apptainer or Singularity):

```sh
snakemake -s demos/steers-fastqc/snakemake/Snakefile --cores 2 \
  --sdm apptainer --directory /tmp/steers-fastqc-smk \
  --config input=<URL of the reads> max_cpus=2 max_memory_gb=6 \
    hifiasm_args=-f0 container_prefix=docker://
```

**WDL** (miniwdl 1.12.1 with Docker):

```sh
cat > inputs.json <<'EOF'
{"steers_fastqc.reads": "<URL of the reads>", "steers_fastqc.max_cpus": 2,
 "steers_fastqc.max_memory_gb": 6, "steers_fastqc.hifiasm_args": "-f0"}
EOF
miniwdl run demos/steers-fastqc/wdl/steers_fastqc.wdl -i inputs.json
```

**Through a GA4GH WES service** such as Conquest: the repository URL at a full
commit, with the run request's engine parameters `snakefile`
(`demos/steers-fastqc/snakemake/Snakefile`) and `directory`
(`demos/steers-fastqc/snakemake`) for Snakemake, or `main_workflow_path`
(`demos/steers-fastqc/wdl/steers_fastqc.wdl`) for WDL, and the test values of
the catalogue as `workflow_params` (for WDL with names qualified by the
workflow, `steers_fastqc.reads` and so on).

### Where jobs may write

Jobs may write only to their declared outputs: in the Snakemake port to the
folders of a rule's outputs, in the WDL port to the task's working directory,
which WDL engines make writable. Avoid temporary files; where a tool needs
one, use `mktemp`: `/tmp` is usually writable, but no TES server has to offer
it. The rest of the container can be read-only for a job: a TES server may
mount only the declared inputs and outputs and run the job as a user without
root rights, as Poiesis does with its
[`restricted` profile](https://github.com/JaeAeich/poiesis/blob/c506d9d04510accfc218056d8185fdd18b046963/docs/app/docs/guides/production.md).
Snakemake's working folder can then belong to root, and a job that writes a
file there fails with "Permission denied". Keep to this when you change a
port.

## Differences to the Nextflow workflow

- **The input's name:** `input` is a keyword in WDL, so the WDL input is
  called `reads` (the catalogue's I/O Schema maps `input` to it).
- **Downloading the reads:** Nextflow downloads a remote input itself before
  the first step. The Snakemake port downloads it in the local rule
  `fetch_reads`, where Snakemake runs, not as a job: Snakemake reads remote
  files only through storage plugins, and a TES executor plugin may support
  only some of them (Conquest's supports `s3://` only). Through a WES, the
  download then runs in the WES's own environment (as Nextflow's staging
  does), with that environment's network access; the port takes only https
  URLs of hosts with public addresses, also after redirects (a name that
  changes its addresses between the check and the connection isn't caught),
  stops above 200 GB or after 6 hours, tries network and server errors
  (5xx) up to three times and downloads again
  when the URL changes. In the WDL port, the jobs read the path of the reads
  from a file instead of putting it into their commands, since the engine
  takes it from the URL. The WDL port was run with miniwdl only. miniwdl downloads a `File`
  given as a URL in a job of its own (its `aria2c` image), which through a TES
  backend is one more job.
- **Output paths:** Snakemake writes to `<outdir>/<step>/`, as Nextflow
  publishes them; WDL engines keep each output under its own folder (miniwdl:
  `out/<output name>/`) and report them by name.
- **Software versions:** the `Workflow` entry names the engine and the
  port's version instead of Nextflow and `nf-core/steersfastqc`. WDL has no
  portable way to read the engine's version, so it names the language.
- **Memory:** Snakemake's port requests 1000 MB per GB (6 GB is 6000 MB),
  WDL and Nextflow GiB. How a TES executor converts either to the TES
  request's `ram_gb` is up to the engine; the benchmark records what each
  job asked for.
- **Images without a tag:** Snakemake's container directive and WDL's
  `docker` attribute name the images by digest only. TES servers take the
  reference as it is; Snakemake's own Apptainer support needs `docker://` in
  front of it (`container_prefix`).

## What has been run

On a laptop (Linux x86_64), on the test input with 2 CPUs, 6 GB and `-f0`, on
25 December 2026: Nextflow 25.10.4 (`-profile docker`, with
`--custom_config_base` pointing at `demos/steers-nf-bench`), Snakemake 9.17.3
(`--sdm apptainer`, Apptainer) and miniwdl 1.12.1 (Docker). All steps
completed with each engine. The outputs agree: the trimmed reads (their
content), FastQC's `fastqc_data.txt`, and every hifiasm graph and overlap
file are identical across the three engines; only hifiasm's `ec.bin` and log
differ between runs, and the command line in cutadapt's log.

Port version 1.0.1 of the Snakemake port, which changes only how the last job
reads the versions, was run the same way next to 1.0.0 on 2 January 2027: the
results are the same, except for the port's version in `software_versions.yml`
and what differs between any two runs (hifiasm's `ec.bin` and log, and the
FastQC zip, whose files are identical).

## Licence

The ports are under the Apache License 2.0 of this repository. Their
commands follow the nf-core modules that the Nextflow workflow uses
([nf-core/modules](https://github.com/nf-core/modules), MIT License).
