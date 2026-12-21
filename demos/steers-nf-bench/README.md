# Nextflow config for the STEERS benchmark

A Nextflow config file that lets the ELIXIR-STEERS test workflows of
[scorreard/steers_test](https://github.com/scorreard/steers_test), for example
`steers_fastqc` (FastQC, cutadapt and hifiasm), run on small test inputs
within modest memory limits, without changing the workflows.

## Why

hifiasm's default k-mer Bloom filter (`-f 37`) allocates about 16 GB of
memory, whatever the size of the input. With a smaller memory limit, the
`HIFIASM` step is killed (exit code 137) even for the 3 MB test input of the
workflow. Clusters often cap the memory of a container at or below 16 GiB, so
a higher limit is no general fix.

[`nfcore_custom.config`](nfcore_custom.config) passes `-f0` to hifiasm, which
turns the Bloom filter off, as the
[hifiasm README](https://github.com/chhylp123/hifiasm#readme) recommends for
small genomes. The `HIFIASM` step then needs well under 1 GB for the test
input.

## Requirements

- [Git](https://git-scm.com/)
- [Nextflow](https://www.nextflow.io/) (tested with 25.10.4) and Java
- [Docker](https://www.docker.com/) or another container engine for which the
  workflows have a profile (Conda for the `_conda` workflows); the example
  below and the runs under "What has been run" use Docker

## How to use it

The workflows load `${params.custom_config_base}/nfcore_custom.config` at
start-up, and their nf-core `hifiasm` module appends `task.ext.args` to the
hifiasm command. Point `--custom_config_base` at this folder, at a pinned
commit of this repository, and cap the resources with `--max_cpus` and
`--max_memory`:

```sh
git clone https://github.com/scorreard/steers_test
git -C steers_test checkout 254b8c4be39072657e8bda884a3867d6770f0fdd
nextflow run steers_test/steers_fastqc/main.nf \
  -profile docker \
  --input https://raw.githubusercontent.com/scorreard/steers_test/254b8c4be39072657e8bda884a3867d6770f0fdd/test_hifi.fastq.gz \
  --outdir results \
  --max_cpus 2 --max_memory 6.GB --max_time 2.h --igenomes_ignore true \
  --custom_config_base https://raw.githubusercontent.com/elixir-cloud-aai/elixir-cloud-demos/<commit>/demos/steers-nf-bench
```

Replace `<commit>` with a full commit SHA, so that the config can't change
under a run. Like the workflow itself, the config is code that Nextflow runs:
load it only from a commit you have read. An absolute local path to this folder works too; a relative one
may not be found. The workflows' own `nextflow.config` needs no edit: the
parameters on the command line replace its defaults.

This config changes only hifiasm's arguments, not the resources that the
steps ask for. Without `--max_memory`, the workflows ask for 36 GB for
FastQC, cutadapt and `HIFIASM` (their `process_medium` label), doubled on a
retry after an out-of-memory kill, up to the default `max_memory` of 128 GB;
many clusters refuse such requests.

Through a GA4GH WES service, `custom_config_base` must reach Nextflow as a
run parameter before it reads the config (for example in a params file); this
has not been tested yet.

## Troubleshooting

The workflows load the config inside `try … catch`: if it can't be loaded (a
wrong or relative path, a wrong commit, or no access to `raw.githubusercontent.com`), the run
goes on without it and only prints
`WARNING: Could not load nf-core/config profiles: …`. `HIFIASM` then runs
with the Bloom filter and may be killed for lack of memory. Look for that
warning in the log, and for `hifiasm -f0` in the step's `.command.sh`.

## Limits

- `-f0` is meant for small test inputs. For real genomes, keep the Bloom
  filter and give the `HIFIASM` step enough memory.
- A workflow that sets `ext.args` for `HIFIASM` in a config it loads later
  (for example `conf/modules.config`) overrides this config; the workflows of
  `steers_test` set none.
- `--custom_config_base` replaces the default nf-core institutional configs, so
  no nf-core profile of an institution is loaded.

## What has been run

- `steers_fastqc` of `steers_test` at commit
  `254b8c4be39072657e8bda884a3867d6770f0fdd`, Nextflow 25.10.4 with Docker
  (`-profile docker`), `--max_cpus 2 --max_memory 6.GB`, which limits each
  container to 6 GiB (`docker run --memory 6144m`):
  - with `--custom_config_base` pointing at this folder, as a local path and
    as a `raw.githubusercontent.com` URL at a commit: all four steps
    completed; `HIFIASM` ran `hifiasm -f0` in about 5 s with a peak RSS of
    0.06 GB;
  - with `--custom_config_base none`: `HIFIASM` was killed (exit code 137),
    twice.
