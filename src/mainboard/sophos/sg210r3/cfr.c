/* SPDX-License-Identifier: GPL-2.0-only */

#include <boot/coreboot_tables.h>
#include <drivers/option/cfr_frontend.h>
#include <intelblocks/cfr.h>
#include <soc/cfr.h>
#include <stdio.h>

#include "options.h"

/* ------------------------------------------------------------------ CPU -- */

static const struct sm_object eist_enable = SM_DECLARE_BOOL({
	.opt_name	= "eist_enable",
	.ui_name	= "Intel SpeedStep (EIST)",
	.ui_helptext	= "Dynamic frequency/voltage scaling (P-states). Disabling it"
			  " pins the CPU at base clock and also disables Turbo.",
	.default_value	= true,
});

static const struct sm_object turbo_mode = SM_DECLARE_BOOL({
	.opt_name	= "turbo_mode",
	.ui_name	= "Turbo Boost",
	.ui_helptext	= "Allow the CPU to run above base clock (i7-6700T: up to"
			  " 3.6 GHz). No effect on CPUs without Turbo (e.g. G4400).",
	.default_value	= true,
}, WITH_DEP_VALUES(&eist_enable, true));

static const struct sm_object cpu_cstates = SM_DECLARE_BOOL({
	.opt_name	= "cpu_cstates",
	.ui_name	= "CPU C-States",
	.ui_helptext	= "Core idle states (C3/C6/C7). Big idle power saving."
			  " Disable only for lowest latency.",
	.default_value	= true,
});

static const struct sm_object cpu_c1e = SM_DECLARE_BOOL({
	.opt_name	= "cpu_c1e",
	.ui_name	= "Enhanced C1 (C1E)",
	.ui_helptext	= "Lower voltage/frequency while cores are halted.",
	.default_value	= true,
}, WITH_DEP_VALUES(&cpu_cstates, true));

static const struct sm_object pkg_cstate_limit = SM_DECLARE_ENUM({
	.opt_name	= "pkg_cstate_limit",
	.ui_name	= "Package C-State Limit",
	.ui_helptext	= "Deepest package idle state. Deeper = less idle power."
			  " Lower it if a NIC or disk misbehaves with deep idle.",
	.default_value	= PKG_AUTO,
	.values		= (const struct sm_enum_value[]) {
				{ "Auto",		PKG_AUTO	},
				{ "CPU default",	PKG_CPU_DEFAULT	},
				{ "C0/C1",		PKG_C0_C1	},
				{ "C2",			PKG_C2		},
				{ "C3",			PKG_C3		},
				{ "C6",			PKG_C6		},
				{ "C7",			PKG_C7		},
				{ "C7s",		PKG_C7S		},
				{ "C8",			PKG_C8		},
				SM_ENUM_VALUE_END			},
}, WITH_DEP_VALUES(&cpu_cstates, true));

static const struct sm_object tdp_pl1 = SM_DECLARE_NUMBER({
	.opt_name	= "tdp_pl1_override",
	.ui_name	= "Power Limit 1 (W, 0 = TDP)",
	.ui_helptext	= "Long-term package power limit in watts. 0 uses the CPU TDP"
			  " (i7-6700T: 35 W). Clamped to the CPU's allowed range.",
	.default_value	= 0,
	.min		= 0,
	.max		= 100,
	.step		= 1,
});

static const struct sm_object tdp_pl2 = SM_DECLARE_NUMBER({
	.opt_name	= "tdp_pl2_override",
	.ui_name	= "Power Limit 2 (W, 0 = 1.25 x PL1)",
	.ui_helptext	= "Short-term (turbo burst) package power limit in watts."
			  " 0 = 125 % of TDP. Never lower than PL1.",
	.default_value	= 0,
	.min		= 0,
	.max		= 150,
	.step		= 1,
});

static struct sm_obj_form cpu_form = {
	.ui_name = "CPU",
	.obj_list = (const struct sm_object *[]) {
		&hyper_threading,
		&eist_enable,
		&turbo_mode,
		&cpu_cstates,
		&cpu_c1e,
		&pkg_cstate_limit,
		&tdp_pl1,
		&tdp_pl2,
		&pkg_power_limit_lock,
		NULL
	},
};

/* --------------------------------------------------------------- System -- */

static struct sm_obj_form system_form = {
	.ui_name = "System",
	.obj_list = (const struct sm_object *[]) {
		&vtd,
		&igd_enabled,
		&igd_dvmt,
		&igd_aperture,
		&legacy_8254_timer,
		NULL
	},
};

/* -------------------------------------------------------- PCIe / SATA -- */

static const struct sm_object pcie_rp_aspm = SM_DECLARE_ENUM({
	.opt_name	= "pcie_rp_aspm",
	.ui_name	= "PCIe ASPM (PCH root ports)",
	.ui_helptext	= "Active State Power Management for the NICs / Flexiport."
			  " Disable if a NIC drops link or shows latency spikes.",
	.default_value	= SG_ASPM_FSP_DEFAULT,
	.values		= (const struct sm_enum_value[]) {
				{ "FSP default (Auto)",	SG_ASPM_FSP_DEFAULT	},
				{ "Disabled",		SG_ASPM_DISABLED	},
				{ "L0s",		SG_ASPM_L0S		},
				{ "L1",			SG_ASPM_L1		},
				{ "L0s + L1",		SG_ASPM_L0S_L1		},
				{ "Auto",		SG_ASPM_AUTO		},
				SM_ENUM_VALUE_END				},
});

static const struct sm_object pcie_rp_l1ss = SM_DECLARE_ENUM({
	.opt_name	= "pcie_rp_l1ss",
	.ui_name	= "PCIe L1 Substates",
	.ui_helptext	= "Deeper PCIe link power states (needs ASPM L1).",
	.default_value	= SG_L1SS_FSP_DEFAULT,
	.values		= (const struct sm_enum_value[]) {
				{ "FSP default (L1.1+L1.2)",	SG_L1SS_FSP_DEFAULT	},
				{ "Disabled",			SG_L1SS_DISABLED	},
				{ "L1.1",			SG_L1SS_L1_1		},
				{ "L1.1 + L1.2",		SG_L1SS_L1_2		},
				SM_ENUM_VALUE_END					},
});

static const struct sm_object sata_salp = SM_DECLARE_BOOL({
	.opt_name	= "sata_salp",
	.ui_name	= "SATA Aggressive Link PM",
	.ui_helptext	= "Advertise SATA ALPM so the OS can put the SSD link into"
			  " partial/slumber. Saves ~0.5 W idle with most SSDs.",
	.default_value	= false,
});

static struct sm_obj_form pcie_form = {
	.ui_name = "PCIe / SATA",
	.obj_list = (const struct sm_object *[]) {
		&pcie_rp_aspm,
		&pcie_rp_l1ss,
		&sata_salp,
		NULL
	},
};

/* ------------------------------------------------------------------ Fan -- */

#define FAN_PROFILE_VALUES (const struct sm_enum_value[]) {		\
	{ "OEM (Sophos default)",	FAN_PROFILE_OEM		},	\
	{ "Silent",			FAN_PROFILE_SILENT	},	\
	{ "Balanced",			FAN_PROFILE_BALANCED	},	\
	{ "Performance",		FAN_PROFILE_PERFORMANCE	},	\
	{ "Full speed",			FAN_PROFILE_FULL	},	\
	{ "Fixed duty",			FAN_PROFILE_FIXED	},	\
	{ "Custom curve",		FAN_PROFILE_CUSTOM	},	\
	SM_ENUM_VALUE_END						}

#define FAN_PROFILE_HELP "OEM: Sophos values. Silent 25-85 % @ 50-80 C," \
	" Balanced 30-90 % @ 45-75 C, Performance 45-100 % @ 40-68 C." \
	" Curves follow the CPU temperature (PECI). Full speed above the" \
	" critical temperature."

static const struct sm_object fan_profile_sys = SM_DECLARE_ENUM({
	.opt_name	= "fan_profile_sys",
	.ui_name	= "SYS_FAN profile",
	.ui_helptext	= FAN_PROFILE_HELP,
	.default_value	= FAN_PROFILE_OEM,
	.values		= FAN_PROFILE_VALUES,
});

static const struct sm_object fan_profile_cpu = SM_DECLARE_ENUM({
	.opt_name	= "fan_profile_cpu",
	.ui_name	= "CPU_FAN profile",
	.ui_helptext	= FAN_PROFILE_HELP,
	.default_value	= FAN_PROFILE_OEM,
	.values		= FAN_PROFILE_VALUES,
});

static const struct sm_object fan_profile_aux = SM_DECLARE_ENUM({
	.opt_name	= "fan_profile_aux",
	.ui_name	= "AUX_FAN profile",
	.ui_helptext	= FAN_PROFILE_HELP,
	.default_value	= FAN_PROFILE_OEM,
	.values		= FAN_PROFILE_VALUES,
});

static const struct sm_object fan_min_pct = SM_DECLARE_NUMBER({
	.opt_name	= "fan_min_pct",
	.ui_name	= "Minimum duty (%)",
	.ui_helptext	= "Lowest PWM for curve profiles, fans never stop."
			  " Raise it if a fan stalls at low speed.",
	.default_value	= 20,
	.min		= 10,
	.max		= 100,
	.step		= 5,
});

static const struct sm_object fan_fixed_pct = SM_DECLARE_NUMBER({
	.opt_name	= "fan_fixed_pct",
	.ui_name	= "Fixed duty (%)",
	.ui_helptext	= "PWM for the profile 'Fixed duty'.",
	.default_value	= 50,
	.min		= 20,
	.max		= 100,
	.step		= 5,
});

static const struct sm_object fan_custom_hdr = SM_DECLARE_COMMENT({
	.ui_name	= "Custom curve (profile 'Custom curve')",
	.ui_helptext	= "4 points: temperature -> duty. Values are sorted to a"
			  " rising curve automatically.",
});

#define FAN_T(n, def) static const struct sm_object fan_c_t##n = SM_DECLARE_NUMBER({ \
	.opt_name = "fan_c_t" #n, .ui_name = "  Point " #n " temperature (C)",		\
	.ui_helptext = "CPU temperature of curve point " #n ".",			\
	.default_value = def, .min = 20, .max = 100, .step = 1, })
#define FAN_P(n, def) static const struct sm_object fan_c_p##n = SM_DECLARE_NUMBER({ \
	.opt_name = "fan_c_p" #n, .ui_name = "  Point " #n " duty (%)",			\
	.ui_helptext = "Fan duty at curve point " #n ".",				\
	.default_value = def, .min = 0, .max = 100, .step = 5, })

FAN_T(1, 45); FAN_P(1, 30);
FAN_T(2, 55); FAN_P(2, 45);
FAN_T(3, 65); FAN_P(3, 65);
FAN_T(4, 75); FAN_P(4, 90);

static const struct sm_object fan_c_crit = SM_DECLARE_NUMBER({
	.opt_name	= "fan_c_crit",
	.ui_name	= "  Critical temperature (C)",
	.ui_helptext	= "Above this CPU temperature the fan runs at 100 %.",
	.default_value	= 80,
	.min		= 40,
	.max		= 105,
	.step		= 1,
});

static struct sm_obj_form fan_form = {
	.ui_name = "Fan Control",
	.obj_list = (const struct sm_object *[]) {
		&fan_profile_sys,
		&fan_profile_cpu,
		&fan_profile_aux,
		&fan_min_pct,
		&fan_fixed_pct,
		&fan_custom_hdr,
		&fan_c_t1, &fan_c_p1,
		&fan_c_t2, &fan_c_p2,
		&fan_c_t3, &fan_c_p3,
		&fan_c_t4, &fan_c_p4,
		&fan_c_crit,
		NULL
	},
};

/* ---------------------------------------------------- Hardware monitor -- */

static char hw_cpu_str[48];
static char hw_fan_str[3][40];

static void hw_cpu_ctor(struct sm_object *new)
{
	const int t = sg230_cpu_temp();

	if (t < 0)
		snprintf(hw_cpu_str, sizeof(hw_cpu_str), "CPU temperature: n/a");
	else
		snprintf(hw_cpu_str, sizeof(hw_cpu_str), "CPU temperature: %d C (at boot)", t);
	new->sm_comment.ui_name = hw_cpu_str;
}

#define HW_FAN_CTOR(i, label)							\
static void hw_fan##i##_ctor(struct sm_object *new)				\
{										\
	snprintf(hw_fan_str[i], sizeof(hw_fan_str[i]), label ": %u RPM",	\
		 sg230_fan_rpm(i));						\
	new->sm_comment.ui_name = hw_fan_str[i];				\
}
HW_FAN_CTOR(0, "SYS_FAN")
HW_FAN_CTOR(1, "CPU_FAN")
HW_FAN_CTOR(2, "AUX_FAN")

static const struct sm_object hw_cpu = SM_DECLARE_COMMENT({
	.ui_name = "CPU temperature", .ui_helptext = "Read once during boot.",
}, WITH_CALLBACK(hw_cpu_ctor));
static const struct sm_object hw_fan0 = SM_DECLARE_COMMENT({
	.ui_name = "SYS_FAN", .ui_helptext = "Read once during boot.",
}, WITH_CALLBACK(hw_fan0_ctor));
static const struct sm_object hw_fan1 = SM_DECLARE_COMMENT({
	.ui_name = "CPU_FAN", .ui_helptext = "Read once during boot.",
}, WITH_CALLBACK(hw_fan1_ctor));
static const struct sm_object hw_fan2 = SM_DECLARE_COMMENT({
	.ui_name = "AUX_FAN", .ui_helptext = "Read once during boot.",
}, WITH_CALLBACK(hw_fan2_ctor));

static struct sm_obj_form hwmon_form = {
	.ui_name = "Hardware Monitor",
	.obj_list = (const struct sm_object *[]) {
		&hw_cpu,
		&hw_fan0,
		&hw_fan1,
		&hw_fan2,
		NULL
	},
};

/* ---------------------------------------------------------------- Power -- */

static const struct sm_object boot_beep = SM_DECLARE_BOOL({
	.opt_name	= "boot_beep",
	.ui_name	= "Beep on boot",
	.ui_helptext	= "Short PC speaker beep when coreboot hands over to the payload.",
	.default_value	= CONFIG(BEEP_ON_BOOT),
});

static const struct sm_object wake_on_lan = SM_DECLARE_BOOL({
	.opt_name	= "wake_on_lan",
	.ui_name	= "Wake on LAN",
	.ui_helptext	= "Allow the network ports to power the box on (from off/S5,"
			  " S3, S4). The OS must arm the port too, e.g. Linux:"
			  " ethtool -s <if> wol g. Disabling blocks PCIe wake and"
			  " enables the SIO Deep S5 (lowest standby power): then"
			  " only an AC power cycle turns the box back on.",
	.default_value	= true,
});

static struct sm_obj_form power_form = {
	.ui_name = "Power",
	.obj_list = (const struct sm_object *[]) {
		&power_on_after_fail,
		&wake_on_lan,
		&boot_beep,
		NULL
	},
};

/* ----------------------------------------------------------------- Root -- */

static struct sm_obj_form *sm_root[] = {
	&system_form,
	&cpu_form,
	&pcie_form,
	&fan_form,
	&hwmon_form,
	&power_form,
	NULL
};

static const struct cfr_default_override mb_cfr_overrides[] = {
	CFR_OVERRIDE_BOOL("legacy_8254_timer", CONFIG(USE_LEGACY_8254_TIMER)),
	CFR_OVERRIDE_END
};

void mb_cfr_setup_menu(struct lb_cfr *cfr_root)
{
	cfr_register_overrides(mb_cfr_overrides);
	cfr_write_setup_menu(cfr_root, sm_root);
}
