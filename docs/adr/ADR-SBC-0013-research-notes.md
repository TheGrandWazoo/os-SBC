---
id: ADR-SBC-0013
title: "Record spike and research findings as research notes"
kind: adr
status: accepted
date: 2026-12-21
decided: 2026-12-21
deciders: [Kevin Adams]
supersedes: []
related: [ADR-SBC-0001, RES-SBC-0001]
---

# ADR-SBC-0013: Record spike and research findings as research notes

> **In short:** What we learn from lab spikes and desk research goes in a
> research note, `docs/research/RES-SBC-NNNN-title.md`. The note records the
> question, the method and each finding with its result. The docs it feeds
> must cite it back. Once a note is concluded it is a dated record: later
> results go in a dated update or a new note.

## Context

Spike #9 settled the open items in DES-SBC-0001 and changed ADR-SBC-0008, but
ADR-SBC-0001 has no doc kind for findings. They ended up in
`deploy/lab/spikes/9/README.md`. That file has no ID or front matter, and
`tools/check_docs.py` does not check it. Nothing ties the design back to the
evidence. Desk research, such as tracing OPNsense's `openssl35` → `openssl`
switch for #34, has nowhere to go either.

Findings also go stale differently from designs. A result holds for the
versions it was tested on (OPNsense, Kamailio, Asterisk), and nothing records
which versions those were.

No KSA project has a research-note format yet. The claude-scaffold templates
cover ADR, design, PRD and runbook docs only.

## Decision

Add a numbered doc kind, **research note**, to the scheme in ADR-SBC-0001.

- **ID and place:** `RES-SBC-NNNN`, in `docs/research/RES-SBC-NNNN-title.md`.
  It covers hands-on spikes and desk research alike. For a spike, the linked
  issue carries the `spike` label.
- **Status:** `in-progress` → `concluded`, or `superseded` (with
  `superseded_by`).
- **Front matter:** the usual fields, plus:
  - `issue`: the GitHub issue number;
  - `informs`: the docs whose content depends on the note;
  - `environment`: the versions the results hold for;
  - `artifacts`: where the configs and scripts to rerun it live, if any.
- **Body:** In short, Question, Method, Findings, What changes.
- **Machine-readable:** `findings`. Each one has a local `F-n` ID (cited
  elsewhere as `RES-SBC-0001 F-9`), a `claim`, a `result` and `affects`. The
  result is one of:
  - `confirmed`: the claim held;
  - `refuted`: it didn't;
  - `partial`: it held with a correction;
  - `new`: found along the way, nobody had claimed it;
  - `untested`: not tested; needs a `reason`.
- **Record, not living doc:** a concluded note is not rewritten. Later results
  go in a dated `## Update YYYY-MM-DD` section, or in a new note that
  supersedes it, for example when the same question is retested on new
  versions.
- **Runnable things stay with the code.** Configs, scenarios and scripts live
  under `deploy/` or `tests/`; the note links to them through `artifacts`.

`tools/check_docs.py` checks:
- the usual front matter, ID and file-name rules;
- that `result` values are valid and every `affects` ID exists;
- that every doc in `informs` mentions the note's ID;
- that a concluded note has no `untested` finding without a `reason`.

## Alternatives considered

- **Keep findings in the spike folder's README.** That's what spike #9 did.
  Nothing checks it, and a design can't cite it by ID.
- **Put findings straight into the design or ADR.** The design has to say
  what it is now, not how we got there. The evidence (captures, counters,
  versions) would bury it, and a later rewrite of the design would lose the
  record.
- **`docs/spikes/`, prefix `SPK`.** Matches the GitHub label, but leaves desk
  research without a home. Rejected in favour of one kind for both.
- **Date in the file name.** Breaks the "file name starts with the ID" rule.
  The date is already in the front matter.

## Consequences

- Every spike or research issue ends with a RES note, and the docs it changed
  cite it.
- Two-way links mean a design or ADR can't quietly depend on evidence it
  doesn't name.
- Recording the environment shows when a result needs retesting after an
  upgrade.
- One more template and kind to maintain. `check_docs.py` and the template
  should go to claude-scaffold so other KSA projects use the same format.

## References

- Issue #38; spike #9
- ADR-SBC-0001 (doc kinds and ID scheme)
- `claude-scaffold/docs/alignment/2026-10-05-cross-project-alignment.md`
  (the `/spike` research pile)
