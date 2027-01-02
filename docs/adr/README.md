# Architecture Decision Records

ADRs record the significant decisions about os-SBC: what was decided, why,
and what it costs. Copy [`template.md`](template.md) to start a new one.

## Lifecycle

| Status | Meaning |
|---|---|
| **Draft** | Being written. Not binding. Edit freely. |
| **Proposed** | Written down and ready for a decision. Still open for argument. |
| **Accepted** | Decided and in effect. Guides implementation. |
| **Rejected** | Decided against. Kept so we remember why. |
| **Withdrawn** | Dropped before a decision was made. |
| **Superseded by ADR-SBC-NNNN** | Replaced by a newer ADR. Kept as history. |
| **Deprecated** | Was accepted, no longer applies, and nothing replaces it. |

## Rules

- IDs are `ADR-SBC-NNNN`: project slug plus four digits, sequential, never
  reused. The file name starts with the ID. Full scheme: ADR-SBC-0001.
- Never edit the **Decision** section of an Accepted ADR. Write a new ADR and
  mark the old one `Superseded by ADR-SBC-NNNN`.
- Context and Consequences of an Accepted ADR may get light fixes (typos,
  links). A note pointing forward is fine; rewriting history is not.
- An ADR that changes the shape of the system also updates `ROADMAP.md` and
  any affected PRD in the same PR.

## Index

| ADR | Title | Status |
|---|---|---|
| [ADR-SBC-0001](ADR-SBC-0001-record-architecture-decisions.md) | Record architecture and product decisions | Accepted |
| [ADR-SBC-0002](ADR-SBC-0002-kamailio-and-rtpproxy-replace-asterisk.md) | Kamailio and rtpproxy replace Asterisk as the SBC engine | Accepted |
| [ADR-SBC-0003](ADR-SBC-0003-media-anchoring-not-dynamic-pinholes.md) | Anchor media on the firewall instead of opening dynamic pf pinholes | Proposed |
| [ADR-SBC-0004](ADR-SBC-0004-branching-and-release-model.md) | Branching and release model: `next` plus `release/N.x` | Accepted |
| [ADR-SBC-0005](ADR-SBC-0005-versioning-and-package-channels.md) | Versioning and package channels | Accepted (`next` channel superseded by ADR-SBC-0011; alpha and beta added by ADR-SBC-0015) |
| [ADR-SBC-0006](ADR-SBC-0006-package-repository-and-opnsense-integration.md) | Signed package repository that OPNsense lists as plugins | Accepted (layout and publishing superseded by ADR-SBC-0009) |
| [ADR-SBC-0007](ADR-SBC-0007-ci-pipeline.md) | CI pipeline: lint, test, build, integrate, publish | Accepted (`deps` row superseded by ADR-SBC-0010) |
| [ADR-SBC-0008](ADR-SBC-0008-registration-pass-through-with-path.md) | Registration pass-through: the PBX stays the registrar | Accepted |
| [ADR-SBC-0009](ADR-SBC-0009-package-repo-layout-and-pull-publishing.md) | Package repository: OPNsense series in the path, and pull-based publishing | Accepted |
| [ADR-SBC-0010](ADR-SBC-0010-build-dependencies-on-hosted-freebsd-vms.md) | Build Kamailio and rtpproxy on hosted FreeBSD VMs, against OPNsense's own packages | Accepted |
| [ADR-SBC-0011](ADR-SBC-0011-plain-os-sbc-on-an-opt-in-devel-track.md) | Development builds ship as plain os-sbc on an opt-in devel track | Accepted |
| [ADR-SBC-0012](ADR-SBC-0012-lab-on-proxmox-with-terraform-and-ansible.md) | Build the test lab on Proxmox with Terraform and Ansible, on isolated bridges | Accepted |
| [ADR-SBC-0013](ADR-SBC-0013-research-notes.md) | Record spike and research findings as research notes | Accepted |
| [ADR-SBC-0014](ADR-SBC-0014-free-and-paid-editions.md) | Free and paid editions | Draft |
| [ADR-SBC-0015](ADR-SBC-0015-alpha-and-beta-milestones-as-pre-release-tags.md) | Alpha and beta milestones are signed pre-release tags on next | Accepted |
| [ADR-SBC-0016](ADR-SBC-0016-restart-after-an-upgrade-once-no-calls-are-up.md) | Restart the SBC after an upgrade once no calls are up | Accepted |
| [ADR-SBC-0017](ADR-SBC-0017-offer-os-sbc-and-its-dependencies-to-opnsense.md) | Offer os-sbc, Kamailio and rtpproxy to OPNsense's own repository | Draft (on hold) |
| [ADR-SBC-0018](ADR-SBC-0018-hide-the-lan-from-the-wan-with-topos.md) | Hide the LAN from the WAN with topos, uac and a fixed product header | Accepted (amended by 0019) |
| [ADR-SBC-0019](ADR-SBC-0019-deliberate-rfc-deviations-and-identity-headers.md) | Record the SBC's deliberate RFC deviations and its identity-header policy | Accepted |
| [ADR-SBC-0020](ADR-SBC-0020-second-relay-range-for-carrier-media-networks.md) | Give trunks with media networks a second, pf-restricted relay range with symmetric latching | Accepted |
| [ADR-SBC-0021](ADR-SBC-0021-sip-over-tls-on-the-wan.md) | Offer SIP over TLS on the WAN, with checked carrier certificates and SRTP-only offers refused | Accepted |
| [ADR-SBC-0022](ADR-SBC-0022-carrier-lan-address.md) | Tell carrier calls from phone calls by a second LAN address, not a source port | Accepted |
| [ADR-SBC-0023](ADR-SBC-0023-ha-run-on-the-carp-master-only.md) | On an HA pair, run the SBC on the CARP master only, on addresses the admin chooses | Accepted |
| [ADR-SBC-0024](ADR-SBC-0024-trunk-health-with-dispatcher-pings.md) | Ping each carrier trunk with dispatcher, alert on a state change, and gate the PBX's qualify only when asked | Accepted |
