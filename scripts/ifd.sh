# shellcheck shell=bash
# Helpers to read the Intel Flash Descriptor region layout without ifdtool.
# Source this file: . "$(dirname "$0")/ifd.sh"

die() { echo "ERROR: $*" >&2; exit 1; }

rd32() { od -An -tu4 -j "$2" -N4 "$1" | tr -d ' \n'; }

# region_bounds <image> <region-number>  ->  prints "<base> <limit>" (decimal)
# 0 = descriptor, 1 = BIOS, 2 = ME, 3 = GbE, 4 = PDR
region_bounds() {
	local img=$1 n=$2 flmap0 frba reg
	[ "$(rd32 "$img" 16)" = "$((0x0FF0A55A))" ] || die "$img: no Intel flash descriptor found"
	flmap0=$(rd32 "$img" 20)
	frba=$(( ((flmap0 >> 16) & 0xff) << 4 ))
	reg=$(rd32 "$img" $((frba + 4 * n)))
	echo "$(( (reg & 0x7fff) << 12 )) $(( (((reg >> 16) & 0x7fff) << 12) | 0xfff ))"
}

# The layout this ROM is built for (SG230 Rev 2, 16 MiB W25Q128):
SG230_SIZE=$((16 * 1024 * 1024))
SG230_BIOS_BASE=$((0xA00000))
SG230_BIOS_LIMIT=$((0xFFFFFF))

check_sg230_layout() {
	local img=$1 size base limit
	size=$(stat -c %s "$img")
	[ "$size" -eq "$SG230_SIZE" ] || die "$img: size $size, expected $SG230_SIZE (16 MiB)"
	read -r base limit < <(region_bounds "$img" 1)
	[ "$base" -eq "$SG230_BIOS_BASE" ] && [ "$limit" -eq "$SG230_BIOS_LIMIT" ] ||
		die "$img: BIOS region is $(printf '0x%x-0x%x' "$base" "$limit"), expected 0xa00000-0xffffff"
}

# check_me_present <image>: the ME region must start with an ME partition table ($FPT)
check_me_present() {
	local img=$1 base limit sig
	read -r base limit < <(region_bounds "$img" 2)
	sig=$(dd if="$img" bs=1 skip=$((base + 16)) count=4 status=none)
	[ "$sig" = '$FPT' ] ||
		die "$img: no Intel ME found at $(printf '0x%x' "$base") - is this really a full dump of YOUR chip?"
}

# check_bios_region <file>: 6 MiB and contains a coreboot FMAP
check_bios_region() {
	local f=$1
	[ "$(stat -c %s "$f")" -eq $((SG230_BIOS_LIMIT - SG230_BIOS_BASE + 1)) ] ||
		die "$f must be exactly 6 MiB (BIOS region only)"
	grep -q "__FMAP__" "$f" || die "$f: no coreboot FMAP found - not a coreboot BIOS region"
}
