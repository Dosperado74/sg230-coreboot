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
	 * Wake on LAN from S3/S4/S5. The SMI S5 handler disables all GPEs, so
	 * a NIC wake routed via LAN_WAKE#/PME_B0 needs WOL_EN_OVRD; Deep Sx
	 * must stay off, otherwise the NIC loses its standby power path.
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
 * mainboard_final - Final initialization for the mainboard
 * Emits a short beep through the PC speaker (setup option "boot_beep").
 */
static void mainboard_final(void *unused)
{
	/*
	 * PCIe WAKE# (PM1_EN.PCIEXP_WAKE_DIS) lives in the resume well and is
	 * not touched by coreboot's S5 SMI handler or by the OS, so setting it
	 * once per boot decides whether an armed NIC may power the box on.
	 */
	const bool wol = get_uint_option("wake_on_lan", 1);
	u16 pm1_en = inw(ACPI_BASE_ADDRESS + PM1_EN);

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
