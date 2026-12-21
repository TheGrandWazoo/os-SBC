#!/bin/sh
#
# Prepare the OPNsense nano image for upload (DES-SBC-0002 open item 1):
# OPNsense publishes it bzip2-compressed only, and Proxmox will not
# decompress a download for the "import" content type. So download it here,
# check the published SHA-256, and unpack it once into a cache outside the
# repository (a 3+ GiB file has no business in a synced checkout). Then
# convert it to compressed qcow2: 3 GiB raw becomes about 640 MiB, and the
# 3 GiB raw upload broke off ("use of closed network connection",
# 2026-12-08). Needs qemu-img (Debian/Ubuntu: qemu-utils).
#
#   URL     image URL (.img.bz2)
#   SHA256  SHA-256 of the compressed file, from OPNsense's checksum list
#   OUT     path of the .qcow2 to produce

set -eu

: "${URL:?}" "${SHA256:?}" "${OUT:?}"
command -v qemu-img >/dev/null || { echo "qemu-img not found: install qemu-utils" >&2; exit 1; }
RAW="${OUT%.qcow2}.raw"

if [ -s "${OUT}" ]; then
    echo "already prepared: ${OUT}"
    exit 0
fi

mkdir -p "$(dirname "${OUT}")"

if [ ! -s "${RAW}" ]; then
    PART="${RAW}.bz2.part"
    echo "downloading ${URL}"
    curl -fsSL -o "${PART}" "${URL}"
    echo "${SHA256}  ${PART}" | sha256sum -c -

    echo "unpacking to ${RAW}"
    bunzip2 -c "${PART}" > "${RAW}.part"
    mv "${RAW}.part" "${RAW}"
    rm -f "${PART}"
fi

echo "converting to ${OUT}"
qemu-img convert -f raw -O qcow2 -c "${RAW}" "${OUT}.part"
mv "${OUT}.part" "${OUT}"
rm -f "${RAW}"
ls -l "${OUT}"
