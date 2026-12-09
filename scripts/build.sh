#!/usr/bin/env bash
# Build the SG230 Rev 2 ROM from upstream coreboot + this repository.
#
#   ./scripts/build.sh                 # coreboot 26.09, crossgcc toolchain
#   USE_HOST_GCC=1 ./scripts/build.sh  # use the system gcc/gnat (needs >= 14)
#   CB_TAG=26.12 ./scripts/build.sh    # other coreboot release (patch may need work)
#
# Needs blobs/flashregion_0_flashdescriptor.bin and blobs/flashregion_2_intel_me.bin
# (see scripts/extract-blobs.sh). Output in out/.
set -euo pipefail
REPO=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
. "$REPO/scripts/ifd.sh"

CB_TAG=${CB_TAG:-26.09}
CB_URL=${CB_URL:-https://review.coreboot.org/coreboot.git}
WORK=${WORK:-$REPO/work}
JOBS=${JOBS:-$(nproc)}
CB=$WORK/coreboot

for b in flashregion_0_flashdescriptor.bin flashregion_2_intel_me.bin; do
	[ -f "$REPO/blobs/$b" ] || die "blobs/$b missing - run scripts/extract-blobs.sh first"
done

if [ ! -d "$CB/.git" ]; then
	echo ">> Cloning coreboot $CB_TAG ..."
	git clone --branch "$CB_TAG" --depth 1 "$CB_URL" "$CB"
fi
cd "$CB"
echo ">> Submodules ..."
git submodule update --init --depth 1 3rdparty/vboot 3rdparty/libhwbase 3rdparty/libgfxinit
git submodule update --init --depth 1 --checkout 3rdparty/fsp 3rdparty/intel-microcode 3rdparty/blobs

echo ">> Mainboard + patches ..."
rm -rf src/mainboard/sophos
cp -r "$REPO/src/mainboard/sophos" src/mainboard/
for p in "$REPO"/patches/*.patch; do
	if git apply --check "$p" 2>/dev/null; then
		git apply "$p"
	elif git apply --check -R "$p" 2>/dev/null; then
		echo "   already applied: $(basename "$p")"
	else
		die "patch does not apply: $(basename "$p")"
	fi
done
mkdir -p blobs
cp "$REPO"/blobs/flashregion_*.bin blobs/

echo ">> Config ..."
cp "$REPO/configs/sg230r2_defconfig" defconfig.sg230
if [ "${USE_HOST_GCC:-0}" != 1 ]; then
	sed -i '/^CONFIG_ANY_TOOLCHAIN=y/d' defconfig.sg230
	[ -x util/crossgcc/xgcc/bin/i386-elf-gcc ] || make crossgcc-i386 CPUS="$JOBS"
fi
make defconfig KBUILD_DEFCONFIG=defconfig.sg230 >/dev/null

echo ">> Building (takes a while, edk2 included) ..."
make -j"$JOBS" CPUS="$JOBS"

mkdir -p "$REPO/out"
NAME=sg230r2-coreboot-$CB_TAG
cp build/coreboot.rom "$REPO/out/$NAME.rom"
check_sg230_layout "$REPO/out/$NAME.rom"
dd if=build/coreboot.rom of="$REPO/out/$NAME-bios.bin" bs=4096 \
	skip=$((SG230_BIOS_BASE / 4096)) status=none
(cd "$REPO/out" && sha256sum "$NAME.rom" "$NAME-bios.bin" | tee SHA256SUMS)
echo "OK: out/$NAME.rom (full, with your ME) and out/$NAME-bios.bin (BIOS region only)"
