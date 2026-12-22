---
id: ADR-SBC-0015
title: "Alpha and beta milestones are signed pre-release tags on next"
kind: adr
status: accepted
date: 2026-12-22
decided: 2026-12-22
deciders: [Kevin Adams]
supersedes: []
related: [ADR-SBC-0004, ADR-SBC-0005, ADR-SBC-0009, ADR-SBC-0011, RB-SBC-0001]
---

# ADR-SBC-0015: Alpha and beta milestones are signed pre-release tags on next

> **In short:** When an alpha or beta milestone is finished, we tag `next`
> with a signed `v1.0.0-alpha.N` or `v1.0.0-beta.N` tag. GitHub shows it as
> a pre-release with notes. Its packages are devel builds and reach
> firewalls only through the devel track. Release branches and the
> `v1/testing` and `v1/stable` tracks start at the first release candidate,
> as before.

This adds alpha and beta rows to the **Channels** table of ADR-SBC-0005.
The rest of ADR-SBC-0005, and ADR-SBC-0011, stand.

## Context

The ROADMAP splits 1.0.0 into milestones `1.0.0-alpha.1`, `alpha.2` and
`beta.1`. When alpha.1 was finished on 2026-12-22, nothing said how to
release it:

- RB-SBC-0001 covers only release candidates and finals.
- ADR-SBC-0004 cuts `release/1.x` at the first release candidate.
- `ci.yml` marks a tag as a pre-release only if its name contains `-rc.`,
  so an alpha tag would become the "latest" release.
- A tag build drops the revision, so the package would be named
  `os-sbc-1.0.0.pkg`, the same as the final.
- opnsense-repo maps only `devel`, `-rc.` and final tags to tracks. It
  ignores anything else.

## Decision

- An alpha or beta milestone ends with a **signed tag on `next`**:
  `vN.M.P-alpha.K` or `vN.M.P-beta.K`. No release branch is cut.
- CI publishes it as a **GitHub pre-release**. Its notes list what the
  milestone delivered, what was tested in the lab, and the known limits.
- Its packages **keep the run-number revision** (`1.0.0_N`), the same as
  the devel build of that commit. They never use the bare final version.
- They reach firewalls **only through the devel track**. opnsense-repo
  doesn't map alpha or beta tags to a track, and that stays so.

| Source | Package | Repo track | Version example |
|---|---|---|---|
| `vN.M.P-alpha.K` or `-beta.K` tag on `next` | `os-sbc` | none: the same build is on `devel` | `1.0.0_142` |

## Alternatives considered

- **Publish alphas to `v1/testing`.** This needs a pkg version that sorts
  below `1.0.0`, and an opnsense-repo change. Testers who want release
  candidates would also get alphas. Rejected: too much for a milestone
  marker.
- **Milestone only, no tag.** Simpler, but nothing marks the commit, and
  there are no release notes to link to. Rejected.

## Consequences

- A milestone has a fixed, signed commit and a page of notes to point
  testers and issues at.
- Testers on the devel track already have the alpha. A later merge to
  `next` moves them past it. Nobody can pin an alpha through `pkg`.
- RB-SBC-0001 gains a section for these tags.
