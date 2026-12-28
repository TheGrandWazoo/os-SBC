# Source code for the packages we distribute

> **In short:** The KSA package repository serves os-sbc and the packages it
> needs that OPNsense does not ship, such as Kamailio and rtpproxy. Their
> complete source is published next to them, built from the same inputs:
> the `os-sbc-deps-source.tar` asset of the
> [`deps` release](https://github.com/TheGrandWazoo/os-SBC/releases/tag/deps).
> The plugin's own source is this repository.

## What we distribute, and under which licence

| Package | Licence | Where its source is |
|---|---|---|
| `os-sbc` (the plugin) | BSD-2-Clause ([LICENSE](LICENSE)) | This repository, at the tag or commit in the package version |
| `kamailio` | GPLv2 | `os-sbc-deps-source.tar` on the `deps` release |
| `rtpproxy` and the other hosted libraries | Their own (BSD, MIT, LGPL and others) | `os-sbc-deps-source.tar` on the `deps` release |

Everything else a firewall installs comes from OPNsense's own repository and
is not ours to publish. The list of hosted packages is in the release's
`manifest.json` and in `SOURCE.txt` inside the tarball.

## What is in `os-sbc-deps-source.tar`

The `deps` workflow builds the packages and the tarball in the same run,
from the same ports tree and settings, and publishes them together. A newer
build replaces both at once, so the source on the release always matches
the binaries the repository serves.

| Path | Contents |
|---|---|
| `SOURCE.txt` | OPNsense release, ports tree commit, and for each hosted package: name, version, port origin and distfiles |
| `distfiles/` | The upstream source archives, checked against each port's `distinfo` |
| `ports/<origin>/` | Each port's directory: `Makefile`, `distinfo` and the patches under `files/`: FreeBSD's and OPNsense's, plus ours (named `patch-sbc-*`) |
| `ports/Mk/`, `ports/Keywords/` | The ports framework that drives the build |
| `make.conf` | The exact `/etc/make.conf` used: OPNsense's for the release, plus `deps/make.conf.local` |
| `build.conf`, `make.conf.local`, `build-deps.sh` | Our build settings and the script that runs the build |

## Patches we add

We patch a port only for a fix upstream has already merged, and drop the
patch when a release has it (#63). Each one lives in this repository under
`deps/patches/<origin>/`. The build copies it into the port's `files/` and
adds 100 to the port's `PORTREVISION`, so a patched package is always newer
than the unpatched one. `SOURCE.txt` says where they are.

| Port | Patch | Why |
|---|---|---|
| `net/kamailio` | `patch-sbc-tls-verify-server-name` | The tls module's `verify_server_name`, so a TLS trunk's certificate is checked against its host name (kamailio/kamailio@f9ef0dd, adapted to 6.1.3; ADR-SBC-0021 D-8) |

## Rebuilding from it

On FreeBSD of the release named in `SOURCE.txt`: put the `ports/` contents in
`/usr/ports` (or clone `opnsense/ports` at the commit named there), the
`distfiles/` contents in `/usr/ports/distfiles`, and `make.conf` in
`/etc/make.conf`. Then run `make install` in each port directory.
`build-deps.sh` shows the full sequence we use, including installing the
dependencies OPNsense ships as OPNsense binaries.

## Older builds

The `deps` release keeps only the current build, because the repository
serves only the current build. Each build's inputs are in git: the
release notes name the os-SBC commit, `deps/build.conf` at that commit
names the OPNsense release, and `opnsense/ports` keeps that release as a
tag. If you need the source of a build you got before it was replaced,
open an issue.

This follows the plain reading of GPLv2 section 3 and normal practice for
binary package repositories. It is not legal advice.
