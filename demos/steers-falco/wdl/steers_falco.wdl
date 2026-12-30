version 1.0

# WDL port of the ELIXIR-STEERS benchmark workflow steers_falco
# (https://github.com/scorreard/steers_test, folder steers_falco, commit
# 254b8c4be39072657e8bda884a3867d6770f0fdd): Falco and cutadapt on one file
# of HiFi reads, hifiasm on the trimmed reads, and the software versions.
#
# Same steps, commands, container images and output names as the Nextflow
# workflow, whose processes come from nf-core/modules (MIT License); see
# ../README.md for the inputs, how to run it and how it differs.

workflow steers_falco {
  input {
    # The Nextflow workflow's "input" ("input" is a keyword in WDL); a URL
    # (https) works with engines that download File inputs, such as miniwdl
    File reads
    String id = "test-steers-falco"
    Int max_cpus = 16
    Int max_memory_gb = 128
    String hifiasm_args = ""
  }

  # Resources of the Nextflow workflow's process labels, capped by max_cpus
  # and max_memory_gb as its check_max() does: process_medium asks for 6 CPUs
  # and 36 GB, process_single for 1 CPU and 6 GB
  Int medium_cpus = if max_cpus < 6 then max_cpus else 6
  Int medium_memory_gb = if max_memory_gb < 36 then max_memory_gb else 36
  Int single_cpus = 1
  Int single_memory_gb = if max_memory_gb < 6 then max_memory_gb else 6

  # id and hifiasm_args end up in command lines and file names. WDL 1.0 can't
  # stop a workflow on a bad value, so the tasks get the values with every
  # character outside the allowed ones removed, and inputs_ok, which makes
  # each task fail first thing if anything was removed (the raw values never
  # reach a command). id: letters, digits, "_" and "-" (the same rule as in the
  # port of steers_fastqc); hifiasm_args: letters, digits, spaces and . _ = , -
  String safe_id = sub(id, "[^A-Za-z0-9_-]", "")
  String safe_hifiasm_args = sub(hifiasm_args, "[^A-Za-z0-9 ._=,-]", "")
  Boolean inputs_ok = safe_id == id && safe_hifiasm_args == hifiasm_args
    && safe_id != "" && sub(id, "^[A-Za-z0-9].*", "") == "" && max_cpus >= 1
    && max_memory_gb >= 1

  call falco {
    input:
      reads = reads,
      id = safe_id,
      inputs_ok = inputs_ok,
      cpus = single_cpus,
      memory_gb = single_memory_gb
  }

  call cutadapt {
    input:
      reads = reads,
      id = safe_id,
      inputs_ok = inputs_ok,
      cpus = medium_cpus,
      memory_gb = medium_memory_gb
  }

  call hifiasm {
    input:
      reads = cutadapt.trimmed_reads,
      id = safe_id,
      args = safe_hifiasm_args,
      inputs_ok = inputs_ok,
      cpus = medium_cpus,
      memory_gb = medium_memory_gb
  }

  call software_versions {
    input:
      versions = [falco.versions, cutadapt.versions, hifiasm.versions],
      memory_gb = single_memory_gb
  }

  output {
    File falco_report = falco.report
    File falco_data = falco.data
    File falco_summary = falco.summary
    File trimmed_reads = cutadapt.trimmed_reads
    File cutadapt_log = cutadapt.log
    File raw_unitigs = hifiasm.raw_unitigs
    File processed_unitigs = hifiasm.processed_unitigs
    File primary_contigs = hifiasm.primary_contigs
    File hap1_contigs = hifiasm.hap1_contigs
    File hap2_contigs = hifiasm.hap2_contigs
    Array[File] hifiasm_bins = hifiasm.bins
    File hifiasm_log = hifiasm.log
    File software_versions_yml = software_versions.yml
  }

  meta {
    description: "Falco, cutadapt and hifiasm on one file of HiFi reads (port of steers_falco of scorreard/steers_test at 254b8c4)"
    version: "1.0.0"
  }
}

task falco {
  input {
    File reads
    String id
    Boolean inputs_ok
    Int cpus
    Int memory_gb
  }

  # Falco writes the file name of its input into every output. Engines keep
  # the name of a File input, as Nextflow does. Falco also finds out the format
  # from the name: the reads are linked as <id>.fastq.gz if it doesn't tell
  command <<<
    set -euo pipefail
    if [ "~{inputs_ok}" != true ]; then
      echo "id, hifiasm_args, max_cpus or max_memory_gb has a value that isn't allowed (see the README)" >&2
      exit 1
    fi
    # The engine chooses the path of the reads (from the URL's file name):
    # read it from a file instead of putting it into the command
    reads="$(head -n 1 '~{write_lines([reads])}')"
    case "$reads" in
      *.fastq.gz | *.fq.gz) ;;
      *) ln -s "$reads" "~{id}.fastq.gz"; reads="~{id}.fastq.gz" ;;
    esac
    falco --threads ~{cpus} "$reads" -D "~{id}_fastqc_data.txt" -S "~{id}_summary.txt" -R "~{id}_report.html"
    printf '"FALCO":\n    falco: %s\n' "$(falco --version | sed 's/falco *//')" > versions.yml
  >>>

  output {
    File report = "~{id}_report.html"
    File data = "~{id}_fastqc_data.txt"
    File summary = "~{id}_summary.txt"
    File versions = "versions.yml"
  }

  runtime {
    # quay.io/biocontainers/falco:1.2.1--h867801b_3
    docker: "quay.io/biocontainers/falco@sha256:6e83a10b0f59f7c8c9ef377006583374635f48a2cecf553f7123f25090917da2"
    cpu: cpus
    memory: "~{memory_gb} GiB"
  }
}

task cutadapt {
  input {
    File reads
    String id
    Boolean inputs_ok
    Int cpus
    Int memory_gb
  }

  command <<<
    set -euo pipefail
    if [ "~{inputs_ok}" != true ]; then
      echo "id, hifiasm_args, max_cpus or max_memory_gb has a value that isn't allowed (see the README)" >&2
      exit 1
    fi
    reads="$(head -n 1 '~{write_lines([reads])}')"
    cutadapt -Z --cores ~{cpus} -o "~{id}.trim.fastq.gz" "$reads" > "~{id}.cutadapt.log"
    printf '"CUTADAPT":\n    cutadapt: %s\n' "$(cutadapt --version)" > versions.yml
  >>>

  output {
    File trimmed_reads = "~{id}.trim.fastq.gz"
    File log = "~{id}.cutadapt.log"
    File versions = "versions.yml"
  }

  runtime {
    # community.wave.seqera.io/library/cutadapt:5.0--991bbd2e184b7014
    docker: "community.wave.seqera.io/library/cutadapt@sha256:a24056df8beedf9242030606c0f05ca081aef344b2af56c550d3fca4f52c29b7"
    cpu: cpus
    memory: "~{memory_gb} GiB"
  }
}

task hifiasm {
  input {
    File reads
    String id
    String args
    Boolean inputs_ok
    Int cpus
    Int memory_gb
  }

  # What hifiasm writes for HiFi reads alone (no Hi-C, no trio data); the
  # Nextflow module publishes the same files. Its log goes to a file and to
  # stderr, as in the module.
  command <<<
    set -euo pipefail
    if [ "~{inputs_ok}" != true ]; then
      echo "id, hifiasm_args, max_cpus or max_memory_gb has a value that isn't allowed (see the README)" >&2
      exit 1
    fi
    reads="$(head -n 1 '~{write_lines([reads])}')"
    hifiasm ~{args} -t ~{cpus} -o "~{id}" "$reads" 2> >(tee "~{id}.stderr.log" >&2)
    printf '"HIFIASM":\n    hifiasm: %s\n' "$(hifiasm --version 2>&1)" > versions.yml
  >>>

  output {
    File raw_unitigs = "~{id}.bp.r_utg.gfa"
    File processed_unitigs = "~{id}.bp.p_utg.gfa"
    File primary_contigs = "~{id}.bp.p_ctg.gfa"
    File hap1_contigs = "~{id}.bp.hap1.p_ctg.gfa"
    File hap2_contigs = "~{id}.bp.hap2.p_ctg.gfa"
    Array[File] bins = ["~{id}.ec.bin", "~{id}.ovlp.source.bin", "~{id}.ovlp.reverse.bin"]
    File log = "~{id}.stderr.log"
    File versions = "versions.yml"
  }

  runtime {
    # quay.io/biocontainers/hifiasm:0.25.0--h5ca1c30_0
    docker: "quay.io/biocontainers/hifiasm@sha256:5dc4c88cabceb56445f44e785dae252e13fb8131e9bde54028bfb4102a3f424d"
    cpu: cpus
    memory: "~{memory_gb} GiB"
  }
}

task software_versions {
  input {
    Array[File] versions
    Int memory_gb
  }

  # As the nf-core module custom/dumpsoftwareversions: the tools' versions by
  # process, its own Python and PyYAML, and the workflow
  command <<<
    set -euo pipefail
    cat ~{sep=" " versions} > versions.collated.yml
    python3 - versions.collated.yml software_versions.yml <<'EOF'
    import platform, sys
    import yaml
    collated, out = sys.argv[1:3]
    with open(collated) as f:
        versions = yaml.load(f, Loader=yaml.BaseLoader) or {}
    versions["CUSTOM_DUMPSOFTWAREVERSIONS"] = {"python": platform.python_version(), "yaml": yaml.__version__}
    versions["Workflow"] = {"WDL": "1.0", "steers_falco (WDL port)": "1.0.0"}
    with open(out, "w") as f:
        yaml.dump(versions, f, default_flow_style=False)
    EOF
    rm -f versions.collated.yml
  >>>

  output {
    File yml = "software_versions.yml"
  }

  runtime {
    # quay.io/biocontainers/multiqc:1.17--pyhdfd78af_0
    docker: "quay.io/biocontainers/multiqc@sha256:78598f0c32b33da8221441677e5301089c28a67eeadd554d9c4a03f7b7ff1312"
    cpu: 1
    memory: "~{memory_gb} GiB"
  }
}
