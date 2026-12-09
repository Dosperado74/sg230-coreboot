#!/usr/bin/env bash
# Extract the flash descriptor and Intel ME from YOUR OWN full 16 MiB flash dump
# into blobs/, which the build needs. These blobs are not part of this repository.
#
#   ./scripts/extract-blobs.sh my_chip_dump.bin
#
# Recommended: a dump of a box that already runs coreboot from this project
# (descriptor with HAP bit set, ME cleaned with me_cleaner). A stock AMI dump
# also works, but its ME is the full, unmodified firmware.
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/ifd.sh"

[ $# -eq 1 ] || { sed -n '2,10p' "$0"; exit 1; }
IMG=$1
OUTDIR="$(dirname "$(readlink -f "$0")")/../blobs"
mkdir -p "$OUTDIR"
check_sg230_layout "$IMG"

extract() { # <region> <file>
	local base limit
	read -r base limit < <(region_bounds "$IMG" "$1")
	dd if="$IMG" of="$OUTDIR/$2" bs=4096 skip=$((base / 4096)) \
		count=$(((limit - base + 1) / 4096)) status=none
	printf '%-40s 0x%06x-0x%06x\n' "$2" "$base" "$limit"
}
extract 0 flashregion_0_flashdescriptor.bin
extract 2 flashregion_2_intel_me.bin
echo "OK: blobs written to $OUTDIR"
