/* SPDX-License-Identifier: GPL-2.0-only */

#include <arch/io.h>
#include <console/console.h>
#include <device/device.h>
#include <option.h>
#include <pc80/i8254.h>
#include <soc/iomap.h>
#include <soc/pm.h>
#include <soc/soc_chip.h>
#include <static.h>

#include "options.h"

/*
 * mainboard_init - runs before the SoC chip init (FSP-S, MP init), because the
 * mainboard chip_ops belong to the root device which is walked first.
 * Setup options that map onto devicetree registers are patched into the SoC
 * config here, so the unmodified SoC code picks them up.
 */
static void mainboard_init(void *unused)
{
	config_t *cfg = config_of_soc();
	unsigned int aspm, l1ss, i;

	cfg->eist_enable = get_uint_option("eist_enable", cfg->eist_enable);
	cfg->SataSalpSupport = get_uint_option("sata_salp", cfg->SataSalpSupport);

	aspm = get_uint_option("pcie_rp_aspm", SG_ASPM_FSP_DEFAULT);
	l1ss = get_uint_option("pcie_rp_l1ss", SG_L1SS_FSP_DEFAULT);
	if (aspm > SG_ASPM_AUTO)
		aspm = SG_ASPM_FSP_DEFAULT;
	if (l1ss > SG_L1SS_L1_2)
		l1ss = SG_L1SS_FSP_DEFAULT;
	for (i = 0; i < ARRAY_SIZE(cfg->pcie_rp_aspm); i++) {
		cfg->pcie_rp_aspm[i] = aspm;
		cfg->pcie_rp_l1substates[i] = l1ss;
	}

	printk(BIOS_INFO, "SG230 options: EIST=%u SALP=%u ASPM=%u L1SS=%u\n",
	       cfg->eist_enable, cfg->SataSalpSupport, aspm, l1ss);

	/*
	 * Wake on LAN from S3/S4/S5. The I211 NICs wake via PCIe WAKE#
	 * (PM1_EN.PCIEXP_WAKE_DIS, handled in mainboard_final/smihandler.c).
	 * WOL_EN_OVRD only matters for the (disabled) integrated GbE. PCH Deep
	 * Sx and the SIO Deep S5 must both stay off, otherwise the NICs lose
	 * their standby power.
	 */
	const bool wol = get_uint_option("wake_on_lan", 1);
	cfg->WakeConfigWolEnableOverride = wol;
	cfg->WakeConfigPcieWakeFromDeepSx = wol;
	if (wol) {
		cfg->PmConfigDeepSxPol = 0;
		cfg->deep_s5_enable_ac = false;
		cfg->deep_s5_enable_dc = false;
	}

	sg230_fan_apply_options();
}

/*
 * NCT6779D LDN 16h (Deep Sleep / ASSC), CR30 bit 0 "Deep S5 Enable".
 * With it set, the SIO asserts DEEP_S5 a few seconds after SLP_S5# and cuts
 * the system 3VSB: PCH, RTC wake and the I211 NICs lose standby power and only
 * an SIO wake event (PSIN#, KB/MS, CIR, GPIO) or an AC cycle brings the box
 * back. The register lives in the VRTC well, so it survives AC loss and must be
 * written every boot. Bit 0 also serves as the WoL flag for the SMI handler.
 */
#define SIO_PORT		0x2e
#define SIO_LDN_DEEP_SLEEP	0x16
#define SIO_DSLP_CR30		0x30
#define  SIO_DSLP_DEEP_S5_EN	(1 << 0)

static void sg230_set_deep_s5(bool enable)
{
	u8 cr30;

	outb(0x87, SIO_PORT);			/* enter extended function mode */
	outb(0x87, SIO_PORT);
	outb(0x07, SIO_PORT);			/* select logical device */
	outb(SIO_LDN_DEEP_SLEEP, SIO_PORT + 1);
	outb(SIO_DSLP_CR30, SIO_PORT);
	cr30 = inb(SIO_PORT + 1);
	if (enable)
		cr30 |= SIO_DSLP_DEEP_S5_EN;
	else
		cr30 &= ~SIO_DSLP_DEEP_S5_EN;
	outb(SIO_DSLP_CR30, SIO_PORT);
	outb(cr30, SIO_PORT + 1);
	outb(0xaa, SIO_PORT);			/* exit extended function mode */

	printk(BIOS_INFO, "SG230 options: SIO Deep S5 %s (LD16 CR30=0x%02x)\n",
	       enable ? "enabled" : "disabled", cr30);
}

/*
 * mainboard_final - Final initialization for the mainboard
 * Applies the WoL power path and emits the boot beep (setup option "boot_beep").
 */
static void mainboard_final(void *unused)
{
	const bool wol = get_uint_option("wake_on_lan", 1);
	u16 pm1_en = inw(ACPI_BASE_ADDRESS + PM1_EN);

	/* WoL needs 3VSB in S5, i.e. the SIO Deep S5 function must be off. */
	sg230_set_deep_s5(!wol);

	/*
	 * PCIe WAKE# (PM1_EN.PCIEXP_WAKE_DIS). Note: Linux/ACPICA sets this bit
	 * again while booting (fixed event init), so smihandler.c clears it once
	 * more right before S3/S5. Setting it here covers payload/other OSes.
	 */
	if (wol)
		pm1_en &= ~PCIEXPWAK_DIS;
	else
		pm1_en |= PCIEXPWAK_DIS;
	outw(pm1_en, ACPI_BASE_ADDRESS + PM1_EN);
	printk(BIOS_INFO, "SG230 options: WoL=%u (PM1_EN=0x%04x)\n", wol, pm1_en);

	if (get_uint_option("boot_beep", CONFIG(BEEP_ON_BOOT)))
		beep(1000, 100);
}

/* Chip operations structure for the mainboard */
struct chip_operations mainboard_ops = {
	.init = mainboard_init,
	.final = mainboard_final,
};
