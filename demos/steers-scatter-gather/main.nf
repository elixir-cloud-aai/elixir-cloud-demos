#!/usr/bin/env nextflow
/*
 * Scatter/gather demo: one task per input shard (scatter), one task that
 * combines their summaries (gather) and one that writes a report. The steps
 * are in `scatter_gather.py`; see `README.md` for how to run the workflow.
 */

params.shards = null
params.outdir = 'results'

// Labels end up in file names and command lines: keep them plain (the same
// patterns as in `scatter_gather.py`; tests check it). Sites have no dots, so
// "<site>.<name>" names a shard without ambiguity
def checkLabel(value, pattern, what) {
    if( !(value ==~ pattern) ) {
        error("Invalid ${what} '${value}' in ${params.shards}")
    }
    return value
}

def shardOf(row) {
    def site = checkLabel(row.site?.trim() ?: '', /[A-Za-z0-9][A-Za-z0-9_-]{0,62}/, 'site')
    def url = row.url?.trim() ?: ''
    if( !url ) {
        error("Row without url in ${params.shards}")
    }
    def shard = file(url)
    def name = checkLabel(shard.name, /[A-Za-z0-9][A-Za-z0-9._-]{0,127}/, 'shard name')
    def sha256 = checkLabel(row.sha256?.trim()?.toLowerCase() ?: '', /([0-9a-f]{64})?/, 'SHA-256 checksum')
    return tuple(site, name, sha256, shard)
}

process SUMMARISE {
    tag "${site}/${name}"

    input:
    tuple val(site), val(name), val(sha256), path(shard)
    path tool

    output:
    path "${site}.${name}.summary.json"

    script:
    def check = sha256 ? "--expected-sha256 ${sha256}" : ''
    """
    python3 ${tool} summarise ${shard} --site ${site} --name ${name} ${check} > ${site}.${name}.summary.json
    """
}

process GATHER {
    publishDir params.outdir, mode: 'copy'

    input:
    path summaries
    val expect
    path tool

    output:
    path 'gathered.json'

    script:
    """
    python3 ${tool} gather ${summaries} --expect ${expect} -o gathered.json
    """
}

process REPORT {
    publishDir params.outdir, mode: 'copy'

    input:
    path gathered
    path tool

    output:
    path 'report.md'

    script:
    """
    python3 ${tool} report ${gathered} -o report.md
    """
}

workflow {
    if( !params.shards ) {
        error('Give the shard sheet with --shards <CSV file or URL>')
    }
    def tool = file("${projectDir}/scatter_gather.py", checkIfExists: true)
    def shards = channel.fromPath(params.shards, checkIfExists: true)
        .splitCsv(header: true)
        .map { row -> shardOf(row) }
    // The same file name twice would make two shards one; no rows would end
    // the run without a result, so both are errors
    def duplicates = shards
        .map { row -> row[1] }
        .toList()
        .map { names -> names.countBy { name -> name }.findAll { name, n -> n > 1 }.keySet() }
        .map { names ->
            if( names ) {
                error("File name(s) ${names.join(', ')} more than once in ${params.shards}")
            }
            return names
        }
    def summaries = SUMMARISE(shards, tool)
        .collect()
        .ifEmpty { error("No shards in ${params.shards}") }
    def gathered = GATHER(summaries, shards.count(), tool)
    REPORT(gathered, tool)
}
