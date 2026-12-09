#!/usr/bin/env bash
# Flash a released SG230 BIOS region (no Intel ME inside) onto the box.
#
# Internal flashing (coreboot already installed, run as root, e.g. SystemRescue):
#   ./flash.sh sg230r2-coreboot-bios.bin
#     -> reads the chip, keeps descriptor + ME as they are, replaces only the
#        BIOS region and writes it with flashrom --ifd -i bios.
#
# External programmer / first install (stock AMI BIOS locks the chip):
#   NEVER write the 6 MiB BIOS-region file directly with a programmer - it is not
#   a chip image and the box will not boot. Build a full image first:
#   ./flash.sh sg230r2-coreboot-bios.bin --from my_chip_dump.bin --out full.rom
#     -> builds a full 16 MiB image from YOUR dump, write full.rom with the programmer.
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/ifd.sh"

[ $# -ge 1 ] || { sed -n '2,13p' "$0"; exit 1; }
BIOS=$1; shift
FROM=""; OUT=""
while [ $# -gt 0 ]; do
	case $1 in
	--from) FROM=$2; shift 2 ;;
	--out) OUT=$2; shift 2 ;;
	*) die "unknown option $1" ;;
	esac
done

[ -f "$BIOS" ] || die "$BIOS not found"
check_bios_region "$BIOS"
[ -f "$BIOS.sha256" ] && { (cd "$(dirname "$BIOS")" && sha256sum -c "$(basename "$BIOS").sha256") || die "checksum mismatch"; }

splice() { # <base image> <output>
	cp "$1" "$2"
	dd if="$BIOS" of="$2" bs=4096 seek=$((SG230_BIOS_BASE / 4096)) conv=notrunc status=none
	check_sg230_layout "$2"
}

if [ -n "$FROM" ]; then
	[ -n "$OUT" ] || die "--from needs --out"
	check_sg230_layout "$FROM"
	check_me_present "$FROM"
	splice "$FROM" "$OUT"
	sha256sum "$OUT"
	echo "OK: $OUT = descriptor + ME from $FROM, BIOS region from $BIOS"
	echo "Write $OUT (16 MiB, full chip) with your external programmer (W25Q128)."
	echo "Never write the 6 MiB BIOS-region file directly to the chip."
	exit 0
fi

[ "$(id -u)" -eq 0 ] || die "run as root"
command -v flashrom >/dev/null || die "flashrom not installed"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
STAMP=$(date +%Y%m%d-%H%M%S)

echo ">> Reading current flash (backup) ..."
flashrom -p internal -r "$TMP/current.bin"
cp "$TMP/current.bin" "./sg230-backup-$STAMP.bin"
echo "   backup saved: ./sg230-backup-$STAMP.bin"
check_sg230_layout "$TMP/current.bin"
check_me_present "$TMP/current.bin"

splice "$TMP/current.bin" "$TMP/new.bin"
echo ">> Writing BIOS region ..."
flashrom -p internal --ifd -i bios -w "$TMP/new.bin"
echo ">> Done. Reboot to start the new firmware (setup settings are reset to defaults)."
