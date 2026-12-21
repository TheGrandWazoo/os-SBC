---
id: RES-SBC-NNNN
title: "<what was investigated>"
kind: research
status: in-progress      # in-progress | concluded | superseded
date: YYYY-MM-DD         # when the work was done
owners: [Kevin Adams]
issue: 0                 # GitHub issue number
informs: []              # docs whose content depends on this note; each must cite it back
environment: {}          # versions the results hold for, e.g. {opnsense: 26.7.11, kamailio: 6.1.3}
artifacts: ""            # where the configs/scripts to rerun it live, e.g. deploy/lab/spikes/9/
related: []
---

# RES-SBC-NNNN: <title>

> **In short:** Two to four plain sentences: what we wanted to know, what we
> found, and what it changes.

## Question

What we set out to learn, and why it mattered: which decision or design
depended on it.

## Method

Setup, versions and steps, or a link to the artifacts README. Enough that
someone could rerun it.

## Findings

The results in prose, with evidence: captures, counters, log lines, links.
Summarise the register below; don't repeat it item by item.

## What changes

Which documents change and how. Each one listed in `informs` cites this
note.

<!-- Once concluded, don't rewrite this note. Add a dated section:
## Update YYYY-MM-DD
or write a new note that supersedes this one. -->

## Machine-readable

```yaml
findings:
  - id: F-1
    claim: "<the statement tested>"
    result: confirmed    # confirmed | refuted | partial | new | untested
    affects: []          # doc, requirement or threat IDs
  # - id: F-2
  #   claim: "..."
  #   result: untested
  #   reason: "<why it was not tested; required once the note is concluded>"
  #   affects: []
```
