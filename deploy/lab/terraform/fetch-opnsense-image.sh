#!/bin/sh
#
# Prepare the OPNsense nano image for upload (DES-SBC-0002 open item 1):
# OPNsense publishes it bzip2-compressed only, and Proxmox will not
# decompress a download for the "import" content type. So download it here,
# check the published SHA-256, and unpack it once into a cache outside the
# repository (a 3+ GiB file has no business in a synced checkout).
#
#   URL     image URL (.img.bz2)
#   SHA256  SHA-256 of the compressed file, from OPNsense's checksum list
#   OUT     path of the unpacked .raw to produce

set -eu

: "${URL:?}" "${SHA256:?}" "${OUT:?}"

if [ -s "${OUT}" ]; then
    echo "already prepared: ${OUT}"
    exit 0
fi

mkdir -p "$(dirname "${OUT}")"
PART="${OUT}.bz2.part"

echo "downloading ${URL}"
curl -fsSL -o "${PART}" "${URL}"
echo "${SHA256}  ${PART}" | sha256sum -c -

echo "unpacking to ${OUT}"
bunzip2 -c "${PART}" > "${OUT}.part"
mv "${OUT}.part" "${OUT}"
rm -f "${PART}"
ls -l "${OUT}"
