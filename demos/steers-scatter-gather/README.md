# Demonstrator steers-scatter-gather

A small scatter/gather workflow over input shards that sit at several sites,
for measuring routing by data locality in a TES gateway: does each job go to
a TES service near its shard? It was written for the
[ELIXIR-STEERS](https://cordis.europa.eu/project/id/101131096) work on
data-locality routing.

> [!IMPORTANT]
> Use synthetic shards only. Never run the demo on real, personal or other
> sensitive data.

## How it works

1. **Scatter:** one job per shard. It reads the shard (a FASTA file) and
   prints its summary: bytes, SHA-256 checksum, sequences, bases and G/C
   bases. With an expected checksum in the sheet, a shard that differs fails
   the job.
2. **Gather:** one job combines the summaries per site and in total
   (`gathered.json`). It fails if a summary is missing or comes twice.
3. **Report:** one job writes the result as Markdown (`report.md`).

All three steps are subcommands of [`scatter_gather.py`](scatter_gather.py),
which needs only Python 3. The Nextflow workflow [`main.nf`](main.nf) runs
them. For a TES service or gateway without a workflow engine, the same script
writes the scatter step as plain TES jobs (see
[Run as TES jobs](#run-as-tes-jobs)).

With 3 shards at each of 3 sites, a run has 11 jobs: 9 scatter jobs, the
gather and the report. Any number of sites and shards works.

## Shard sheet

A CSV file with one row per shard:

| Column | Meaning |
| --- | --- |
| `site` | Label of the site that holds the shard: letters, digits, `-` and `_`. |
| `url` | URL of the shard. The file name (last part of the path) must be unique in the sheet. For TES jobs, the URL must be https and readable without credentials: URLs with a user, a query or a fragment (for example presigned URLs) are refused, so that no credential reaches the TES services. |
| `sha256` | Optional. Expected SHA-256 checksum of the shard. |

[`shards.example.csv`](shards.example.csv) shows the form, with placeholder
hosts: replace them with the servers of your shards. Any synthetic FASTA
files will do.

## Requirements

- For the workflow: [Nextflow](https://www.nextflow.io/) 25.10 or later and
  Java, plus [Docker](https://www.docker.com/) for the `docker` profile
  (without it, the jobs run `python3` of your computer).
- For WES runs and TES jobs: the command line of the
  [GA4GH SDK](https://github.com/ga4gh/ga4gh-sdk) (`ga4gh-cli`), and an
  access token for the service if it needs one.

## Run the workflow on your computer

```sh
nextflow run demos/steers-scatter-gather/main.nf -profile docker \
  --shards shards.csv --outdir results
```

`results/report.md` and `results/gathered.json` hold the result. The tests
run the workflow this way, with local shards and without Docker.

| Parameter | Meaning |
| --- | --- |
| `--shards` | Shard sheet: path or URL (required). |
| `--outdir` | Where `gathered.json` and `report.md` go (default: `results`). |
| `--image` | Container image with Python 3 for the jobs (default: Python 3.13 slim from Amazon ECR Public, pinned by digest). |

Nextflow's `-work-dir` decides where the jobs' intermediate files go.

## Run through a WES service

A GA4GH WES service that runs Nextflow workflows (for example Conquest) can
run the workflow from this repository. Configure the GA4GH SDK command line
for the service: add a `WES` section to `~/.ga4gh-cli/config.json`,
keeping any other sections, for example:

```json
{"WES": {"base_path": "https://wes.example.org/ga4gh/wes/v1", "oauth_access_token_env": "WES_TOKEN"}}
```

Put the shard sheet where the service can read it (an https URL), then
submit the run, at a full commit SHA of this repository:

```sh
export WES_TOKEN=<access token for the WES service>
ga4gh-cli wes run https://github.com/elixir-cloud-aai/elixir-cloud-demos \
  --type NFL --type_version DSL2 --engine nextflow --engine_version 25.10.4 \
  --engine_parameter revision=<commit> \
  --engine_parameter main_script=demos/steers-scatter-gather/main.nf \
  --params '{"shards": "https://data.example.org/shards.csv"}' \
  --tag gateway.pipeline=<preset>
ga4gh-cli wes status <run ID>
ga4gh-cli wes get <run ID>
```

The service must offer Nextflow 25.10 or later (`--engine_version`; a
service's default may be older, and the workflow refuses to start on it).
`--tag gateway.pipeline=<preset>` asks the TES gateway behind the WES
service for a routing preset, for example one that routes by data locality.
It works only if the WES service passes this run tag on to its TES jobs
(for example with the `forward_run_tags` setting of the [elixir-cloud-aai
fork of Conquest](https://github.com/elixir-cloud-aai/conquest#readme)) and
the gateway grants you the preset; leave the tag out for the gateway's
default routing. The WES
service decides the work dir and where `outdir` goes; `wes get` lists the
run's outputs.

A workflow (and its Nextflow configuration) is code that runs at the WES
service: submit runs only to services that run every workflow as untrusted
code, in isolated runners without secrets.

> [!NOTE]
> Through a WES service, the gateway may never see where a shard sits:
> Conquest stages the inputs of every run into its own storage (see the
> findings on
> [generic-issues#223](https://github.com/elixir-cloud-aai/generic-issues/issues/223)),
> and Nextflow
> copies https inputs into its work dir when the work dir is object storage.
> The TES jobs then read the shards from that storage, so routing by data
> locality picks the site of that storage, not the shard's. To measure
> locality, run the scatter step as TES jobs.

## Run as TES jobs

The scatter step as plain TES jobs, one per shard, sent to a TES service or
gateway with the GA4GH SDK command line. Each job reads its shard by URL and
prints its summary; it has no outputs, so the TES service needs no storage to
write to, and the summaries come back in the job logs. Gather and report run
on your computer.

Write the jobs, one JSON file per shard (`tasks/<site>.<file name>.json`),
into a new folder (`tasks` refuses a folder that holds task files already):

```sh
python3 demos/steers-scatter-gather/scatter_gather.py tasks shards.csv \
  --out-dir tasks --pipeline <preset>
```

`--pipeline` sets the TES tag `gateway.pipeline`: the routing preset of the
gateway, for example one that routes by data locality. Leave it out for the
gateway's default routing. `--image` changes the container image.

Each job asks for 1 CPU core, 1 GB of memory and 1 GB of disk space, so a
shard must be smaller than 1 GB. For larger ones, raise `DISK_GB` in
`scatter_gather.py`. The workflow asks for the same: raise `disk` in
`nextflow.config` there.

Configure the command line for the gateway: add a `TES` section to
`~/.ga4gh-cli/config.json`, keeping any other sections, for example:

```json
{"TES": {"base_path": "https://tes-gateway.example.org/ga4gh/tes/v1", "oauth_access_token_env": "TES_TOKEN"}}
```

Send the jobs, wait for them (at most an hour each), and read their
summaries. Save this as a script and run it with `bash`, so that it stops at
the first failed command:

```sh
set -euo pipefail
export TES_TOKEN=<access token for the gateway>
mkdir summaries
for task in tasks/*.json; do
  ga4gh-cli tes create "$task" > "${task%.json}.id"
done
for id_file in tasks/*.id; do
  id=$(cat "$id_file")
  for _ in $(seq 360); do
    state=$(ga4gh-cli tes status "$id")
    case "$state" in COMPLETE|*ERROR|CANCELED|PREEMPTED) break ;; esac
    sleep 10
  done
  echo "$id: $state"
  if [ "$state" = COMPLETE ]; then
    ga4gh-cli tes log "$id" stdout:0:0 > "summaries/$(basename "${id_file%.id}").json"
  fi
done
python3 demos/steers-scatter-gather/scatter_gather.py gather summaries/*.json \
  --sheet shards.csv -o gathered.json
python3 demos/steers-scatter-gather/scatter_gather.py report gathered.json -o report.md
```

`gather --sheet` fails unless there is a summary for exactly the shards of
the sheet, so a job that didn't complete (the script prints each job's last
state) stops it; `ga4gh-cli tes get <id> FULL` shows why. Which TES service
ran each job is the gateway's record of the job, not part of the summary.

The TES services need to:

- download the shards from their URLs (https, no credentials);
- accept inputs with `content` (TES 1.1), for the script;
- report the standard output of executors in the job logs.

## What has been run

- The unit tests of `scatter_gather.py`, and the workflow with Nextflow
  25.10.4 on local shards (3 sites, 3 shards each), with both of Nextflow's
  syntax parsers, in the tests of this repository.
- The workflow with the `docker` profile and the pinned image, on local
  shards.
- **Not run yet:** shards over https, a WES service, TES jobs through a
  gateway, and the routing presets. The `ga4gh-cli` commands above were
  checked against the command line's help and source only.
