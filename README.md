# sg230-coreboot

coreboot 26.09 + edk2 (UEFI) firmware for the **Sophos SG230 Rev 2**, built for
running Proxmox VE or any other Linux on this network appliance.

> **Not affiliated with Sophos.** Flashing firmware can brick your device.
> Keep a dump of your original flash chip. You use this at your own risk.

## Features

- **HDMI output works** (iGPU BAR kept below 4 GiB, so libgfxinit can reach it)
- **Full-screen UEFI setup** with many options, stored in SMMSTORE:

| Menu | Options |
|---|---|
| System | VT-d, iGPU on/off, DVMT, aperture, legacy 8254 timer |
| CPU | Hyper-Threading, SpeedStep, Turbo Boost, C-states, C1E, package C-state limit, power limits PL1/PL2, PL lock |
| PCIe / SATA | ASPM, L1 substates, SATA aggressive link power management |
| Fan Control | per header (SYS/CPU/AUX): OEM, silent, balanced, performance, full speed, fixed duty, custom 4-point curve |
| Hardware Monitor | CPU temperature and fan speeds (read at boot) |
| Power | state after power loss, Wake-on-LAN, boot beep |
| Console | debug level, serial console on/off |

- **Wake-on-LAN** from S5 (the OS must arm the port, e.g. `ethtool -s <if> wol g`)
- **Serial console** on the front micro-USB port (FTDI, 115200 8N1): coreboot log, edk2 setup, GRUB, Linux
- **Front LCD dashboard** for Proxmox/Linux ([lcd/](lcd/)): CPU, RAM, network, fans, storage, Proxmox VE version; buttons and a power menu
- Intel ME disabled via the HAP bit (if your descriptor has it set)

## Hardware status

| | |
|---|---|
| Board | Sophos SG230 Rev 2 (also covers SG210 Rev 3 / XG210 Rev 3 / XG230 Rev 2 via Kconfig, untested) |
| Tested CPU | Pentium G4400 (i7-6700T expected to work) |
| RAM | 2× DDR4 SO-DIMM |
| Working | HDMI, SATA, USB, serial console, front LCD, internal reflashing, setup menu |
| Detected | 6× I211, 2× I210 SFP, Flexiport 4× 10G (X710, link at PCIe Gen3 x8) |
| Not yet verified on hardware | fan profiles, Wake-on-LAN, ASPM/C-state options |

## Download

See [Releases](../../releases). A release contains:

| File | What it is |
|---|---|
| `sg230r2-coreboot-v4-BIOS-REGION-ONLY.bin` | **Only the BIOS region**, 6 MiB: coreboot + edk2 |
| `…bin.sha256` | checksum |

> [!CAUTION]
> **This file is NOT a chip image. Never write it directly to the chip with a programmer
> (TL866, CH341A, …).** The flash chip has 16 MiB; the file is only the last 6 MiB of it.
> Written to address 0, it destroys the flash descriptor and the Intel ME, and the box
> will not start any more. Always use one of the methods below.

The flash chip is laid out like this:

| Region | Address | Size | In the release? |
|---|---|---|---|
| Flash descriptor | `0x000000`–`0x000FFF` | 4 KiB | no, stays on your chip |
| Intel ME | `0x001000`–`0x9FFFFF` | 10 MiB | no, may not be redistributed |
| **BIOS** | **`0xA00000`–`0xFFFFFF`** | **6 MiB** | **yes** |

## Installing

Which method do you need?

| Your box runs … | Method |
|---|---|
| coreboot from this project or from ulyssedu45/sg230 | [A: update from Linux](#a-update-from-linux-coreboot-already-installed) – no programmer |
| the stock Sophos/AMI BIOS | [B](#b-first-install-with-linux-and-a-programmer) or [C](#c-first-install-with-xgpro-tl866-on-windows) – external programmer required |

### A: Update from Linux (coreboot already installed)

Boot a Linux live system on the box (e.g. SystemRescue, see "Serial console"), then as root:

```
./scripts/flash.sh sg230r2-coreboot-v4-BIOS-REGION-ONLY.bin
```

The script checks the file, backs up the whole chip to `sg230-backup-<date>.bin`, keeps
descriptor and ME untouched and writes only the BIOS region
(`flashrom -p internal --ifd -i bios`). Setup settings are reset to defaults.

### First install: why a programmer, and how to connect it

The stock AMI BIOS write-protects the BIOS region. `flashrom -p internal` fails there
and **can leave the box unbootable**. The chip is a Winbond **W25Q128FV**
(16 MiB, SOIC-8, 3.3 V).

What worked here:

- **Desoldering the chip and programming it in the SOIC-8 socket of a TL866II Plus.**

What did **not** work in-circuit with a SOIC clip:

- **TL866II Plus** with clip: overcurrent / ID errors, the board pulls too much through VCC.
- **Raspberry Pi 4** via GPIO/SPI with clip, even with a separate 3.3 V supply from a lab
  power supply: the chip answered at most once, then only `0x00`/`0xFF`. Applying 3.3 V
  also powers parts of the board, and the box tends to switch itself on.

A CH341A with clip is reported to work by the original port; not verified here yet.
Desoldering is the reliable way.

**Before anything else:** read the original chip **at least twice**, compare both dumps
(they must be identical) and keep this file safe. It is your only way back.

### B: First install with Linux and a programmer

Build a full 16 MiB image from **your own dump** plus the release file:

```
./scripts/flash.sh sg230r2-coreboot-v4-BIOS-REGION-ONLY.bin --from my_chip_dump.bin --out full.rom
```

The script refuses dumps without a valid descriptor or without an Intel ME. Write
`full.rom` (16 MiB) with the programmer, verify, solder the chip back in.

### C: First install with Xgpro (TL866) on Windows

Same idea, done in the Xgpro buffer:

1. Read the chip twice, compare, save the dump.
2. **Load your full dump** (16 MiB) into the buffer.
3. Load `sg230r2-coreboot-v4-BIOS-REGION-ONLY.bin` **a second time on top**, with these
   settings in the load dialog:
   - start address in the **buffer**: `A00000`
   - **do not** clear the buffer before loading
4. Check the buffer before writing:
   - address `000010` shows `5A A5 F0 0F` (flash descriptor still there)
   - address `A00000` is not all `FF`
   - address `FFFFF0` starts with `E9`
5. Write, verify, solder the chip back in.

If any check in step 4 fails, **do not write**. Start again with step 2.

### Serial console

Connect the front micro-USB port (FTDI), 115200 8N1. In GRUB press `e` and add
`console=tty0 console=ttyS0,115200` to the kernel line to get Linux on the serial
console as well. Proxmox VE has an installer entry for a serial console install.

## Building

Requirements: a Linux build host with the usual coreboot build dependencies, about
20 GB free space, and **your own** descriptor and ME:

```
git clone https://github.com/Dosperado74/sg230-coreboot
cd sg230-coreboot
./scripts/extract-blobs.sh my_chip_dump.bin   # -> blobs/
./scripts/build.sh                            # coreboot 26.09 + crossgcc
```

`USE_HOST_GCC=1 ./scripts/build.sh` uses the system compiler instead of crossgcc
(needs gcc and gnat 14 or newer). The result is in `out/`: a full image with your ME
and the BIOS region on its own.

Repository layout:

| Path | Content |
|---|---|
| `src/mainboard/sophos/` | board code, copied into the coreboot tree |
| `patches/` | small patches to coreboot itself (Turbo as a setup option) |
| `configs/sg230r2_defconfig` | coreboot configuration |
| `scripts/` | build, blob extraction and flashing |
| `lcd/` | front LCD dashboard service |

## Notes

- **Above-4G MMIO / Resizable BAR stay off.** With above-4G allocation the iGPU BAR
  ends up above 4 GiB, which libgfxinit (32-bit) cannot reach: no picture on HDMI.
- The fan curves follow the CPU temperature (PECI). On this passively cooled box
  only SYS_FAN is connected.
- **Wake-on-LAN / RTC wake and the Super-I/O "Deep S5":** up to v4 the devicetree enabled
  the NCT6779D Deep S5 mode (LDN 16h CR30 bit 0). It cuts the standby power in S5, so
  neither WOL nor an RTC alarm could wake the box, only an AC power cycle. Since v5 Deep S5
  follows the "Wake-on-LAN" setup option (WOL on = Deep S5 off), and the SMI handler
  clears `PCIEXP_WAKE_DIS` right before S3/S5, because Linux sets it at boot.
  With WOL off the box uses the least standby power, but then only an AC power cycle
  starts it again.
- Leave "Restore AC power after loss" off unless you want the box to start whenever
  power returns.

## Credits

- Board port by [ulyssedu45/sg230](https://github.com/ulyssedu45/sg230), which this work is based on
- [coreboot](https://coreboot.org) and the [MrChromebox edk2](https://github.com/MrChromebox/edk2) UEFI payload

## License

GPL-2.0-only (see [LICENSE](LICENSE)), like coreboot. The LCD dashboard in `lcd/`
is MIT licensed.

---

## Deutsch (Kurzfassung)

coreboot 26.09 + edk2 für die Sophos SG230 Rev 2: HDMI funktioniert, großes Setup-Menü
mit Lüftersteuerung und Stromsparoptionen, Wake-on-LAN, LCD-Dashboard für Proxmox.

**Erstinstallation:** Das Original-AMI-BIOS sperrt den Flash, also wird ein externer
Programmer gebraucht. Mit SOIC-Klemme am Board hat es hier weder mit dem TL866II Plus
noch mit einem Raspberry Pi 4 (auch nicht mit externer 3,3-V-Versorgung) funktioniert.
Zuverlässig ging es nur, den Chip **auszulöten** und im TL866II Plus zu programmieren.
Ob ein CH341A per Klemme geht, ist hier noch nicht getestet.

**Achtung:** Die Release-Datei `…BIOS-REGION-ONLY.bin` ist **kein Chip-Image**
(6 statt 16 MB) und darf **nie direkt** mit einem Programmer geschrieben werden, sonst
startet die Box nicht mehr. Für die Erstinstallation entweder
`./scripts/flash.sh <datei> --from <eigener-dump> --out full.rom` (Linux) oder in Xgpro
erst den eigenen Dump laden und die Datei dann an Pufferadresse `A00000` darüberladen
(siehe Methode C oben).

**Updates** danach intern per `./scripts/flash.sh <datei>`. Releases enthalten nur
die BIOS-Region, kein Intel-ME.
