/* SPDX-License-Identifier: GPL-2.0-only */

#include <soc/ramstage.h>
#include <console/console.h>
#include <arch/io.h>
#include <delay.h>
#include <device/pci_ops.h>
#include <soc/pci_devs.h>
#include <commonlib/helpers.h>
#include <option.h>
#include "gpio.h"
#include "options.h"

/*
 * mainboard_silicon_init_params - Configure mainboard-specific FSP parameters
 * @params: Pointer to FSP Silicon Init UPD (Update Product Data) structure
 *
 * This function is called before FSP SiliconInit() to configure mainboard-
 * specific parameters. It initializes GPIO pads and sets display controller
 * clock configuration for the Sophos SG210 R3 / SG230 R2 mainboard.
 */
void mainboard_silicon_init_params(FSP_SIL_UPD *params)
{
	/*
	 * Configure pads prior to SiliconInit() in case there are any
	 * dependencies during hardware initialization.
	 */
	gpio_configure_pads(gpio_table, ARRAY_SIZE(gpio_table));

	/* Set CD (Core Display) Clock to 675 MHz (option 3) */
	params->CdClock = 3;

	/*
	 * CPU power management from the setup menu. These UPDs are not touched
	 * by the SoC code after this hook, so they can be set here. The test
	 * config lives in the same FSPS_UPD, reach it via container_of().
	 */
	FSPS_UPD *supd = container_of(params, FSPS_UPD, FspsConfig);
	FSP_S_TEST_CONFIG *tconfig = &supd->FspsTestConfig;
	unsigned int pkgc;

	params->TurboMode = get_uint_option("turbo_mode", 1);
	tconfig->Cx = get_uint_option("cpu_cstates", 1);
	tconfig->C1e = get_uint_option("cpu_c1e", 1);
	pkgc = get_uint_option("pkg_cstate_limit", PKG_AUTO);
	if (pkgc > PKG_C8 && pkgc != PKG_CPU_DEFAULT)
		pkgc = PKG_AUTO;
	tconfig->PkgCStateLimit = pkgc;

	printk(BIOS_INFO, "SG230 options: Turbo=%u Cx=%u C1E=%u PkgC=%u\n",
	       params->TurboMode, tconfig->Cx, tconfig->C1e, tconfig->PkgCStateLimit);
}