# nf-core config for TES servers that replace the entrypoint

A Nextflow config that lets the MultiQC step of
[nf-core/rnaseq](https://github.com/nf-core/rnaseq) 3.28.0,
[nf-core/sarek](https://github.com/nf-core/sarek) 3.12.0 and
[nf-core/methylseq](https://github.com/nf-core/methylseq) 5.0.0 run on
[TES](https://github.com/ga4gh/task-execution-schemas) servers that replace
the entrypoint of a container image, without changing the pipelines.

## Why

The three pipelines run MultiQC in the image
`community.wave.seqera.io/library/multiqc:1.35--c17fb751507e9dfc`. This image
adds the folder of its programs to `PATH` only in its entrypoint
(`/shell-hook.sh`), not in its environment. Some TES servers, for example
TESK and Poiesis, run the command of a job as the `command` of a Kubernetes
container, which
[replaces the entrypoint](https://kubernetes.io/docs/tasks/inject-data-application/define-command-argument-container/).
The step, the last one of the pipelines, then stops with
`multiqc: command not found` (exit code 127), as
[six runs on TESK and Poiesis](https://github.com/elixir-cloud-aai/elixir-cloud-demos/issues/25)
showed.

[`nfcore_custom.config`](nfcore_custom.config) gives the `MULTIQC` step a
[`beforeScript`](https://www.nextflow.io/docs/latest/reference/process.html#beforescript)
that adds the same folder to `PATH`.

## When you need it

You need it if a run stops at `MULTIQC` with the error above. Where the
entrypoint is kept, you don't need it, but it does no harm:

- **TES:** the script that Nextflow writes for a step runs inside the
  container, and so does the `beforeScript`. If the entrypoint has already
  added the folder, it is in `PATH` twice, which changes nothing.
- **Docker on your computer:** the `beforeScript` runs on the host, outside
  the container, and adds a folder there that normally doesn't exist. The
  container doesn't see this change; its own entrypoint sets `PATH`.

## Requirements

- [Nextflow](https://www.nextflow.io/) (tested with 25.10.4) and Java
- The plugin [nf-ga4gh](https://github.com/nextflow-io/nf-ga4gh) and a TES
  server, set up for your pipeline runs

## How to use it

Add `--custom_config_base` to the command of your run and point it at this
folder, at a pinned commit of this repository:

```sh
nextflow run nf-core/rnaseq -r 3.28.0 \
  <your profiles, config files and parameters> \
  --custom_config_base https://raw.githubusercontent.com/elixir-cloud-aai/elixir-cloud-demos/<commit>/demos/nf-core-tes
```

Replace `<commit>` with a full commit SHA, so that the config can't change
under a run. Like the pipeline itself, the config is code that Nextflow runs:
load it only from a commit you have read. An absolute local path to this
folder works too.

The pipelines load two files from there and stop if one is missing:
`nfcore_custom.config` and `pipeline/<name>.config`. The second one is empty
here. For another nf-core pipeline with the same problem, copy the folder and
add a file with the name of that pipeline.

Through a GA4GH WES service, `custom_config_base` must reach Nextflow as a
run parameter before it reads the config (for example in a params file); this
has not been tested yet.

## Other images of this kind

If another step stops with `command not found` although the program is in its
image, compare the entrypoint and the environment of the image:

```sh
docker pull <image>
docker image inspect --format '{{json .Config.Entrypoint}} {{json .Config.Env}}' <image>
```

For the MultiQC image, this prints an entrypoint with a script, and a `PATH`
with system folders only:

```text
["/bin/bash","/shell-hook.sh"] ["PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","USER=root"]
```

Then look for the program with the entrypoint replaced, and read what the
entrypoint adds to `PATH`:

```sh
docker run --rm --entrypoint bash <image> -c 'command -v <program>'
docker run --rm --entrypoint grep <image> '^export PATH=' /shell-hook.sh
```

If the first command prints nothing, the image is of this kind. Copy this
folder and add a `withName` block for the step, with the folder that the
second command shows.

## Troubleshooting

- `Config file does not exist` at the start: the path is wrong, or the folder
  has no `pipeline/<name>.config` for your pipeline.
- The step still stops with `multiqc: command not found`: look for the line
  `# beforeScript directive` in the step's `.command.run`. If it is missing,
  the config was not loaded. The pipelines skip it without a message if the
  environment variable `NXF_OFFLINE` is set and `--custom_config_base` is a
  URL; use a local path then.

## Limits

- The folder is the one of the image above. A pipeline release with another
  MultiQC image may need another folder, or no config at all.
- A `beforeScript` that you set for all steps doesn't run for `MULTIQC`: the
  one in this config replaces it. If you need both, copy the folder and put
  both into one `beforeScript`.
- `--custom_config_base` replaces the default nf-core institutional configs,
  so no nf-core profile of an institution is loaded.

## What has been run

With Nextflow 25.10.4:

- `nextflow config -profile test,docker` for the three releases, with this
  folder as `custom_config_base`: the resolved config has the `beforeScript`
  for `MULTIQC`, next to the options that the pipelines set for this step.
- The `MULTIQC` module of nf-core/rnaseq 3.28.0 on a small table, its
  `.command.run` started with `bash` in the image, in place of the
  entrypoint: with this config, MultiQC wrote its report; without it, the
  step stopped with exit code 127.
- The same module with Docker as the container engine and the entrypoint
  kept: it completed with this config.

No full pipeline has been run with this config on a TES server yet.
