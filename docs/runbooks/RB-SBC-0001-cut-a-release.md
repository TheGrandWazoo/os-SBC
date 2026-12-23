---
id: RB-SBC-0001
title: "Cut a release"
kind: runbook
status: active
date: 2026-11-26
owners: [Kevin Adams]
related: [ADR-SBC-0004, ADR-SBC-0005, ADR-SBC-0009, ADR-SBC-0011, ADR-SBC-0015, ADR-SBC-0016]
---

# RB-SBC-0001: Cut a release

> **In short:** Step by step: tag an alpha or beta milestone, cut a release branch, ship release candidates and final releases, patch an existing line, and rebuild for a new OPNsense series.

Applies ADR-SBC-0004 (branches) and ADR-SBC-0005 (versions and channels). Docs and
issue closures happen **before** the tag, as in freenas-proxmox RUNBOOK-002.

## 0. Alpha or beta milestone (ADR-SBC-0015)

1. Every issue in the milestone (for example `1.0.0-alpha.1`) is closed or
   moved, and `next` is green.
2. The ROADMAP marks the milestone's items as done, and the docs are current.
3. Tag `next` with a signed tag and push it:
   ```bash
   git fetch origin
   git tag -s v1.0.0-alpha.1 origin/next -m "os-sbc 1.0.0-alpha.1"
   git push origin v1.0.0-alpha.1
   ```
4. CI builds the tag and creates a GitHub **pre-release** whose package keeps
   its revision (`os-sbc-1.0.0_N.pkg`). No track picks it up: firewalls on
   the devel track already have the same build.
5. Replace the generated notes: what the milestone delivered, what was
   tested in the lab and on which OPNsense, Kamailio and rtpproxy versions,
   the known limits, and how to install it from the devel track. If it
   fixes a security issue, say so at the top, and tell admins to press
   **Restart now** on Services > SBC instead of waiting for an idle moment
   (ADR-SBC-0016).
   `gh release edit v1.0.0-alpha.1 --notes-file notes.md`
6. Close the milestone and move its line in `ROADMAP.md` to **Resolved**.

## A. New major: cut `release/N.x` (first time for N.0.0)

1. Every issue in the `N.0.0` milestone is closed or moved.
2. On `next`: `CHANGELOG.md`, README support matrix and docs are current.
3. Create the branch from `next`:
   ```bash
   git fetch origin
   git push origin origin/next:refs/heads/release/N.x
   ```
4. Apply branch protection to `release/N.x` (same rules as `next`).
5. PR into `release/N.x`: set `PLUGIN_VERSION=N.0.0` in `Makefile`. (No
   `PLUGIN_DEVEL` to remove: every build is named `os-sbc`, ADR-SBC-0011.)
6. PR into `next`: bump `PLUGIN_VERSION` to the next planned version
   (e.g. `N.1.0`).
7. Add `vN/testing` and `vN/stable` to `tracks` in opnsense-repo's `sources.toml`, and a
   `KSA` entry for `vN/stable` to its bootstrap `KSA.conf` (ADR-SBC-0009).

## B. Release candidate

1. Integration suite green on the OPNsense lab VM.
2. Tag on `release/N.x`: `git tag -s vN.M.P-rc.K -m "os-sbc vN.M.P-rc.K"` and push.
3. CI creates the GitHub release; opnsense-repo picks it up into `vN/testing`
   within 30 minutes (or run its publish workflow by hand). Install on a lab box from that track and smoke test.

## C. Final release

1. Same commit as the last good RC, or a later fix-only commit.
2. Tag `vN.M.P` on `release/N.x` and push. CI publishes to `vN/stable`.
3. Write the GitHub release: supported OPNsense series, bundled Kamailio and
   rtpproxy versions, changes, upgrade notes. A security fix goes at the
   top, with the advice to press **Restart now** (ADR-SBC-0016).
4. Close the milestone. Close issues with version, SHA and doc pointers.
5. Move items to **Resolved** in `ROADMAP.md`.

## D. Patch release on an existing line

1. Fix merged to `next`, backported to `release/N.x` (CONTRIBUTING.md).
2. PR into `release/N.x`: bump `PLUGIN_VERSION` to `N.M.(P+1)`, update CHANGELOG.
3. Continue at step B or C.

## E. New OPNsense series (e.g. 27.1)

1. Rebuild Kamailio, rtpproxy and libraries with the `deps` job for the new series.
2. Run the integration suite on the new OPNsense version.
3. Publish under the new `${ABI}` if it changed, update the README support matrix.
