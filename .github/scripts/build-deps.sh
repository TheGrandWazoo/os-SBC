#!/bin/sh
#
# Build Kamailio, rtpproxy and the runtime dependencies OPNsense does not
# ship, against OPNsense's own packages and ports tree (#5). Runs as root on
# a throwaway FreeBSD VM (the `deps` workflow), from the repository root.
#
# 1. Point pkg at OPNsense's repository for the series, with FreeBSD's
#    repositories off, and switch preinstalled packages to OPNsense builds.
# 2. Use OPNsense's ports tree and make.conf for the exact release.
# 3. Install every dependency OPNsense ships as an OPNsense binary; build
#    only the rest from source.
# 4. Package the ports plus their runtime dependencies that OPNsense lacks.
# 5. Prove it: on an empty pkg database with only OPNsense and our output as
#    repositories, `pkg install -n` must resolve every package.
#
# 6. Collect the complete source of every package we host (GPL, #61).
#
# Output: work/deps/*.pkg, work/deps/manifest.json and
# work/deps/os-sbc-deps-source.tar.

set -eu

SRC="$(pwd)"
# shellcheck source=../../deps/build.conf
. "${SRC}/deps/build.conf"
OUT="${SRC}/work/deps"
TMP="$(mktemp -d /tmp/deps.XXXXXX)"
REPOS=/usr/local/etc/pkg/repos
FP=/usr/local/etc/pkg/fingerprints/OPNsense
GH=https://raw.githubusercontent.com/opnsense

rm -rf "${SRC}/work"
mkdir -p "${OUT}" "${REPOS}" "${FP}/trusted" "${FP}/revoked"

echo ">>> pkg: OPNsense ${OPNSENSE_SERIES} repository only"
fetch -qo "${FP}/trusted/${OPNSENSE_FINGERPRINT}" \
    "${GH}/core/stable/${OPNSENSE_SERIES}/src/etc/pkg/fingerprints/OPNsense/trusted/${OPNSENSE_FINGERPRINT}"
cat > "${REPOS}/FreeBSD.conf" <<EOF
FreeBSD: { enabled: no }
FreeBSD-ports: { enabled: no }
FreeBSD-ports-kmods: { enabled: no }
FreeBSD-base: { enabled: no }
EOF
cat > "${REPOS}/OPNsense.conf" <<EOF
OPNsense: {
  url: "https://pkg.opnsense.org/\${ABI}/${OPNSENSE_SERIES}/latest",
  signature_type: "fingerprints",
  fingerprints: "${FP}",
  enabled: yes
}
EOF
pkg update -f
# Anything the VM image installed from FreeBSD is replaced by OPNsense's build
# where OPNsense has one, so nothing we compile links against FreeBSD's.
pkg upgrade -f -y || echo "note: some preinstalled packages have no OPNsense build; left as they are"
pkg install -y git
pkg rquery -a '%n' | sort -u > "${TMP}/opnsense-names"
pkg rquery -a '%o' | sort -u > "${TMP}/opnsense-origins"
echo "OPNsense repository: $(wc -l < "${TMP}/opnsense-names" | tr -d ' ') packages"

echo ">>> Ports tree and make.conf: OPNsense ${OPNSENSE_RELEASE}"
rm -rf /usr/ports
git clone -q --depth 1 -b "${OPNSENSE_RELEASE}" https://github.com/opnsense/ports.git /usr/ports
fetch -qo "${TMP}/make.conf" "${GH}/tools/${OPNSENSE_RELEASE}/config/${OPNSENSE_SERIES}/make.conf"
fetch -qo "${TMP}/build.conf" "${GH}/tools/${OPNSENSE_RELEASE}/config/${OPNSENSE_SERIES}/build.conf"
SED="-e s|%%SRCDIR%%|/usr/src|g"
for VAR in APACHE LUA PERL PHP PYTHON RUBY SSL; do
    VAL="$(sed -n "s/^${VAR}?=[[:space:]]*//p" "${TMP}/build.conf")"
    [ -n "${VAL}" ] || { echo "no ${VAR} in OPNsense build.conf"; exit 1; }
    SED="${SED} -e s|%%${VAR}%%|${VAL}|g"
done
# shellcheck disable=SC2086 # SED holds several -e arguments on purpose
sed ${SED} "${TMP}/make.conf" > /etc/make.conf
cat "${SRC}/deps/make.conf.local" >> /etc/make.conf
grep -E '^(DEFAULT_VERSIONS|net_kamailio|audio_libsndfile)' /etc/make.conf

# Patches we carry (deps/patches/<origin>/patch-*): only fixes upstream has
# already merged, until a release has them (#63; ADR-SBC-0021 D-8 for
# Kamailio's verify_server_name). They go in the port's files/, so the ports
# framework applies them and the build fails if one no longer applies, and
# the published source has them. PORTREVISION gets 100 added, so a patched
# build always upgrades the one before it, and still does after the port
# bumps its own revision.
echo ">>> os-sbc patches"
for DIR in "${SRC}"/deps/patches/*/*; do
    [ -d "${DIR}" ] || continue
    ORIGIN="${DIR#"${SRC}"/deps/patches/}"
    PORTDIR="/usr/ports/${ORIGIN}"
    [ -d "${PORTDIR}" ] || { echo "FAILED: patches for ${ORIGIN}, which is not in the ports tree"; exit 1; }
    cp "${DIR}"/patch-* "${PORTDIR}/files/"
    REV="$(make -C "${PORTDIR}" -V PORTREVISION)"
    if grep -q '^PORTREVISION=' "${PORTDIR}/Makefile"; then
        sed -i '' "s/^PORTREVISION=.*/PORTREVISION=	$((REV + 100))/" "${PORTDIR}/Makefile"
    else
        sed -i '' "/^DISTVERSION=/a\\
PORTREVISION=	$((REV + 100))
" "${PORTDIR}/Makefile"
    fi
    echo "${ORIGIN}: $(for P in "${DIR}"/patch-*; do printf "%s " "${P##*/}"; done)revision $((REV + 100))"
done

echo ">>> Dependencies: OPNsense binaries where available"
for PORT in ${PORTS}; do
    make -C "/usr/ports/${PORT}" all-depends-list
done | sed 's|^/usr/ports/||' | sort -u > "${TMP}/all-deps"
grep -xF -f "${TMP}/opnsense-origins" "${TMP}/all-deps" > "${TMP}/from-opnsense" || true
grep -vxF -f "${TMP}/opnsense-origins" "${TMP}/all-deps" > "${TMP}/from-source" || true
echo "from OPNsense: $(tr '\n' ' ' < "${TMP}/from-opnsense")"
echo "from source:   $(tr '\n' ' ' < "${TMP}/from-source")"
if [ -s "${TMP}/from-opnsense" ]; then
    # shellcheck disable=SC2046 # one origin per word
    pkg install -y $(cat "${TMP}/from-opnsense")
fi

echo ">>> Building ${PORTS}"
for PORT in ${PORTS}; do
    make -C "/usr/ports/${PORT}" install clean
done

echo ">>> Checking the build has what os-sbc needs (DES-SBC-0001)"
kamailio -v | head -n 2
rtpproxy -v || true
MODS=/usr/local/lib/kamailio/modules
for MOD in ${KAMAILIO_MODULES}; do
    [ -f "${MODS}/${MOD}.so" ] || { echo "FAILED: Kamailio module ${MOD} was not built"; exit 1; }
done
echo "Kamailio modules present: ${KAMAILIO_MODULES}"
for MOD in db_mysql db_sqlite auth_radius presence; do
    [ ! -f "${MODS}/${MOD}.so" ] || { echo "FAILED: ${MOD} was built although its option is off"; exit 1; }
done
# The carrier certificate name check (ADR-SBC-0021 D-8): os-sbc refuses TLS
# trunks with the check on when Kamailio lacks it, so a build without it is
# a failure, not a silent downgrade.
grep -q verify_server_name "${MODS}/tls.so" ||
    { echo "FAILED: the tls module has no verify_server_name (deps/patches/net/kamailio)"; exit 1; }
echo "tls module has verify_server_name"

echo ">>> Packaging the ports and their runtime dependencies OPNsense lacks"
: > "${TMP}/host"
QUEUE=""
for PORT in ${PORTS}; do
    QUEUE="${QUEUE} $(make -C "/usr/ports/${PORT}" -V PKGBASE)"
done
SEEN=" "
while [ -n "${QUEUE# }" ]; do
    # shellcheck disable=SC2086 # split the queue into words
    set -- ${QUEUE}
    NAME="$1"; shift; QUEUE=" $*"
    case "${SEEN}" in *" ${NAME} "*) continue ;; esac
    SEEN="${SEEN}${NAME} "
    if grep -qxF "${NAME}" "${TMP}/opnsense-names"; then
        continue    # OPNsense ships it; the firewall gets it from there
    fi
    echo "${NAME}" >> "${TMP}/host"
    for DEP in $(pkg query '%dn' "${NAME}"); do
        QUEUE="${QUEUE} ${DEP}"
    done
done
for NAME in $(sort -u "${TMP}/host"); do
    pkg create -o "${OUT}" "${NAME}"
done
ls -l "${OUT}"

echo ">>> Verifying: only OPNsense plus our packages, on an empty database"
pkg repo -q "${OUT}"
mkdir -p "${TMP}/verify/repos" "${TMP}/verify/db"
cp "${REPOS}/FreeBSD.conf" "${REPOS}/OPNsense.conf" "${TMP}/verify/repos/"
cat > "${TMP}/verify/repos/KSA-deps.conf" <<EOF
KSA-deps: { url: "file://${OUT}", signature_type: "none", priority: 5, enabled: yes }
EOF
VPKG="pkg -o REPOS_DIR=${TMP}/verify/repos -o PKG_DBDIR=${TMP}/verify/db"
${VPKG} update -f -q
# shellcheck disable=SC2046
${VPKG} install -n -y $(for PORT in ${PORTS}; do make -C "/usr/ports/${PORT}" -V PKGBASE; done)
for NAME in $(sort -u "${TMP}/host"); do
    if grep -qxF "${NAME}" "${TMP}/opnsense-names"; then
        echo "FAILED: ${NAME} would shadow an OPNsense package"; exit 1
    fi
done

# Our packages must use the same OpenSSL package as OPNsense itself. The two
# flavours (openssl, openssl35) conflict, and on a firewall pkg resolved that
# by removing OPNsense's openssl with OpenSSH and opnsense-update (#34).
OPN_SSL="$(pkg rquery -r OPNsense '%dn' opnsense-update | grep -E '^openssl[0-9]*$' || true)"
[ -n "${OPN_SSL}" ] || { echo "FAILED: cannot tell which OpenSSL OPNsense uses"; exit 1; }
echo "OPNsense uses ${OPN_SSL}"
for PKGFILE in "${OUT}"/*.pkg; do
    for DEP in $(pkg query -F "${PKGFILE}" '%dn' | grep -E '^openssl[0-9]*$' || true); do
        if [ "${DEP}" != "${OPN_SSL}" ]; then
            echo "FAILED: $(basename "${PKGFILE}") needs ${DEP}, OPNsense uses ${OPN_SSL}"; exit 1
        fi
    done
done

# And they must install next to OPNsense's own core, not only on their own.
# shellcheck disable=SC2046
${VPKG} install -n -y opnsense $(for PORT in ${PORTS}; do make -C "/usr/ports/${PORT}" -V PKGBASE; done)
rm -f "${OUT}/meta" "${OUT}/meta.conf" "${OUT}/packagesite.pkg" "${OUT}/data.pkg" "${OUT}/filesite.pkg"

# Kamailio is GPLv2: whoever distributes the binaries must offer the source
# from the same place (#61, NFR-SBC-0010, SOURCE.md). Collect it from this
# build's own ports tree and settings, so it cannot drift from the packages.
echo ">>> Source for every package we host"
SRCNAME=os-sbc-deps-source
SRCTREE="${TMP}/${SRCNAME}"
DISTDIR="$(make -C /usr/ports/net/kamailio -V DISTDIR)"
mkdir -p "${SRCTREE}/distfiles" "${SRCTREE}/ports"
{
    echo "Source for the packages os-SBC hosts in the KSA package repository."
    echo "See https://github.com/TheGrandWazoo/os-SBC/blob/next/SOURCE.md"
    echo
    echo "OPNsense release: ${OPNSENSE_RELEASE}"
    echo "Ports tree: https://github.com/opnsense/ports tag ${OPNSENSE_RELEASE}, commit $(git -C /usr/ports rev-parse HEAD)"
    echo "Built on: $(uname -sr)"
    echo "os-sbc patches: deps/patches in os-SBC; each is also in its port's files/ under ports/"
    echo
    echo "package version | port origin | distfiles"
} > "${SRCTREE}/SOURCE.txt"
# make in the current package's port, with its flavour if it has one.
pmake() { make -C "/usr/ports/${ORIGIN}" ${FLAVOR:+"FLAVOR=${FLAVOR}"} "$@"; }
for NAME in $(sort -u "${TMP}/host"); do
    ORIGIN="$(pkg query '%o' "${NAME}")"
    FLAVOR="$(pkg annotate --show --quiet "${NAME}" flavor 2> /dev/null || true)"
    # Fetches anything missing and checks every file against distinfo.
    pmake checksum
    SUB="$(pmake -V DIST_SUBDIR)"
    FILES="$(pmake -V ALLFILES)"
    [ -n "${FILES}" ] || { echo "FAILED: ${NAME} (${ORIGIN}) has no distfiles to publish"; exit 1; }
    mkdir -p "${SRCTREE}/distfiles/${SUB}"
    for F in ${FILES}; do
        mkdir -p "$(dirname "${SRCTREE}/distfiles/${SUB}/${F}")"
        cp "${DISTDIR}/${SUB}/${F}" "${SRCTREE}/distfiles/${SUB}/${F}"
    done
    tar -C /usr/ports --exclude work --exclude 'work-*' -cf - "${ORIGIN}" | tar -C "${SRCTREE}/ports" -xf -
    echo "${NAME} $(pkg query '%v' "${NAME}") | ${ORIGIN}${FLAVOR:+@${FLAVOR}} | ${FILES}" >> "${SRCTREE}/SOURCE.txt"
done
tar -C /usr/ports -cf - Mk Keywords | tar -C "${SRCTREE}/ports" -xf -
cp /etc/make.conf "${SRCTREE}/make.conf"
cp "${SRC}/deps/build.conf" "${SRC}/deps/make.conf.local" "${SRC}/.github/scripts/build-deps.sh" "${SRCTREE}/"
tar -C "${TMP}" -cf "${OUT}/${SRCNAME}.tar" "${SRCNAME}"
cat "${SRCTREE}/SOURCE.txt"
ls -l "${OUT}/${SRCNAME}.tar"

ABI="$(pkg query -F "$(find "${OUT}" -name '*.pkg' | head -n 1)" '%q')"
{
    printf '{"series": "%s", "abi": "%s", "opnsense_release": "%s", "packages": [' \
        "${OPNSENSE_SERIES}" "${ABI}" "${OPNSENSE_RELEASE}"
    SEP=""
    for P in $(cd "${OUT}" && find . -name '*.pkg' | sed 's|^\./||' | sort); do
        printf '%s"%s"' "${SEP}" "${P}"
        SEP=", "
    done
    printf '], "source": "%s.tar"}\n' "${SRCNAME}"
} > "${OUT}/manifest.json"
cat "${OUT}/manifest.json"
rm -rf "${TMP}"
