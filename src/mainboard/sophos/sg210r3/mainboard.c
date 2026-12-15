/* SPDX-License-Identifier: GPL-2.0-only */

#include <console/console.h>
#include <device/device.h>
#include <option.h>
#include <pc80/i8254.h>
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

	sg230_fan_apply_options();
}

/*
 * mainboard_final - Final initialization for the mainboard
 * Emits a short beep through the PC speaker (setup option "boot_beep").
 */
static void mainboard_final(void *unused)
{
	if (get_uint_option("boot_beep", CONFIG(BEEP_ON_BOOT)))
		beep(1000, 100);
}

/* Chip operations structure for the mainboard */
struct chip_operations mainboard_ops = {
	.init = mainboard_init,
	.final = mainboard_final,
};
