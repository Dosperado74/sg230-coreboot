/* SPDX-License-Identifier: GPL-2.0-only */

#ifndef SG230_OPTIONS_H
#define SG230_OPTIONS_H

#include <types.h>

/* Fan profiles (CFR enum "fan_profile_*") */
enum sg230_fan_profile {
	FAN_PROFILE_OEM = 0,		/* keep Sophos OEM register values */
	FAN_PROFILE_SILENT,
	FAN_PROFILE_BALANCED,
	FAN_PROFILE_PERFORMANCE,
	FAN_PROFILE_FULL,		/* manual, 100 % */
	FAN_PROFILE_FIXED,		/* manual, "fan_fixed_pct" */
	FAN_PROFILE_CUSTOM,		/* SmartFan IV with "fan_cN_*" curve */
};

/* PCIe ASPM (CFR enum "pcie_rp_aspm") - values match chip.h enum (off-by-one) */
enum sg230_aspm {
	SG_ASPM_FSP_DEFAULT = 0,
	SG_ASPM_DISABLED,
	SG_ASPM_L0S,
	SG_ASPM_L1,
	SG_ASPM_L0S_L1,
	SG_ASPM_AUTO,
};

/* PCIe L1 substates (CFR enum "pcie_rp_l1ss") - values match chip.h enum */
enum sg230_l1ss {
	SG_L1SS_FSP_DEFAULT = 0,
	SG_L1SS_DISABLED,
	SG_L1SS_L1_1,
	SG_L1SS_L1_2,
};

/* Package C-state limit (CFR enum "pkg_cstate_limit") - raw FSP UPD values */
enum sg230_pkg_cstate {
	PKG_C0_C1 = 0,
	PKG_C2 = 1,
	PKG_C3 = 2,
	PKG_C6 = 3,
	PKG_C7 = 4,
	PKG_C7S = 5,
	PKG_C8 = 6,
	PKG_CPU_DEFAULT = 254,
	PKG_AUTO = 255,
};

void sg230_fan_apply_options(void);
unsigned int sg230_fan_rpm(unsigned int fan);	/* 0=SYS 1=CPU 2=AUX */
int sg230_cpu_temp(void);				/* degC, <0 if invalid */

#endif
