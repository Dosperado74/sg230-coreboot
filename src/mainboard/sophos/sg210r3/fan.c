/* SPDX-License-Identifier: GPL-2.0-only */

/*
 * Setup-menu driven fan control for the NCT6779D on the Sophos SG230 R2.
 *
 * The bootblock (hwm_init.c) restores the complete OEM register dump. Here in
 * ramstage the user selected profile is applied on top of it, per fan output:
 *   bank 1 = SYSFAN, bank 2 = CPUFAN, bank 3 = AUXFAN0
 * Register layout per fan bank (NCT6779D, same as Linux nct6775 driver):
 *   0x00 temp source     0x02 mode[7:4] / tolerance[3:0]
 *   0x03 step-up time    0x04 step-down time (0.1 s units)
 *   0x05 stop/min output 0x06 start output    0x09 manual PWM
 *   0x21..0x24 SmartFan IV temp points  0x27..0x2a PWM points
 *   0x35 critical temp   0x36 critical enable 0x37 critical PWM 0x38 hyst.
 */

#include <arch/io.h>
#include <console/console.h>
#include <cpu/x86/msr.h>
#include <option.h>
#include <types.h>

#include "options.h"

#define HWM_BASE	0x0A30
#define HWM_INDEX	(HWM_BASE + 0x05)
#define HWM_DATA	(HWM_BASE + 0x06)

#define FAN_MODE_MANUAL		0x0
#define FAN_MODE_SMARTFAN4	0x4
#define TEMP_SRC_PECI0		0x90	/* same source the OEM SYSFAN curve uses */

static void hwm_bank(u8 bank)
{
	outb(0x4e, HWM_INDEX);
	outb(bank, HWM_DATA);
}

static u8 hwm_rd(u8 idx)
{
	outb(idx, HWM_INDEX);
	return inb(HWM_DATA);
}

static void hwm_wr(u8 idx, u8 val)
{
	outb(idx, HWM_INDEX);
	outb(val, HWM_DATA);
}

struct fan_curve {
	u8 temp[4];	/* degC */
	u8 pct[4];	/* percent */
	u8 crit;	/* degC -> 100 % */
};

static const struct fan_curve presets[] = {
	[FAN_PROFILE_SILENT]      = { { 50, 60, 70, 80 }, { 25, 40,  60,  85 }, 85 },
	[FAN_PROFILE_BALANCED]    = { { 45, 55, 65, 75 }, { 30, 45,  65,  90 }, 80 },
	[FAN_PROFILE_PERFORMANCE] = { { 40, 50, 60, 68 }, { 45, 65,  85, 100 }, 72 },
};

static unsigned int clampu(unsigned int v, unsigned int lo, unsigned int hi)
{
	return v < lo ? lo : (v > hi ? hi : v);
}

static u8 pct_to_pwm(unsigned int pct)
{
	if (pct > 100)
		pct = 100;
	return (pct * 255 + 50) / 100;
}

static void read_custom_curve(struct fan_curve *c)
{
	static const char *const tn[4] = { "fan_c_t1", "fan_c_t2", "fan_c_t3", "fan_c_t4" };
	static const char *const pn[4] = { "fan_c_p1", "fan_c_p2", "fan_c_p3", "fan_c_p4" };
	const struct fan_curve *def = &presets[FAN_PROFILE_BALANCED];
	unsigned int i, t, p;

	for (i = 0; i < 4; i++) {
		t = get_uint_option(tn[i], def->temp[i]);
		p = get_uint_option(pn[i], def->pct[i]);
		t = clampu(t, 20, 100);
		p = MIN(p, 100u);
		/* enforce a monotonic curve */
		if (i && t <= c->temp[i - 1])
			t = MIN(c->temp[i - 1] + 1u, 100u);
		if (i && p < c->pct[i - 1])
			p = c->pct[i - 1];
		c->temp[i] = t;
		c->pct[i] = p;
	}
	c->crit = clampu(get_uint_option("fan_c_crit", def->crit), 40, 105);
	if (c->crit <= c->temp[3])
		c->crit = MIN(c->temp[3] + 1u, 105u);
}

static void fan_set_manual(u8 bank, unsigned int pct)
{
	hwm_bank(bank);
	hwm_wr(0x09, pct_to_pwm(pct));
	hwm_wr(0x02, (FAN_MODE_MANUAL << 4) | (hwm_rd(0x02) & 0x0f));
}

static void fan_set_curve(u8 bank, const struct fan_curve *c, unsigned int min_pct)
{
	unsigned int i;
	u8 min_pwm = pct_to_pwm(MAX(min_pct, c->pct[0]));

	hwm_bank(bank);
	/* switch to manual while reprogramming the curve */
	hwm_wr(0x09, 0xff);
	hwm_wr(0x02, (FAN_MODE_MANUAL << 4) | (hwm_rd(0x02) & 0x0f));

	hwm_wr(0x00, TEMP_SRC_PECI0);
	hwm_wr(0x03, 0x02);			/* step up   0.2 s */
	hwm_wr(0x04, 0x05);			/* step down 0.5 s */
	hwm_wr(0x05, min_pwm);			/* never below this (no fan stop) */
	hwm_wr(0x06, MAX(min_pwm, (u8)0x60));	/* spin-up kick */
	for (i = 0; i < 4; i++) {
		hwm_wr(0x21 + i, c->temp[i]);
		hwm_wr(0x27 + i, pct_to_pwm(c->pct[i]));
	}
	hwm_wr(0x35, c->crit);
	hwm_wr(0x36, 0x01);			/* critical -> 0x37 */
	hwm_wr(0x37, 0xff);
	hwm_wr(0x38, 0x03);			/* 3 degC hysteresis */

	hwm_wr(0x02, (FAN_MODE_SMARTFAN4 << 4) | 0x02);
}

static void fan_apply_one(u8 bank, const char *opt, const char *name)
{
	const unsigned int profile = get_uint_option(opt, FAN_PROFILE_OEM);
	const unsigned int min_pct = get_uint_option("fan_min_pct", 20);
	struct fan_curve custom;

	switch (profile) {
	case FAN_PROFILE_OEM:
		printk(BIOS_INFO, "FAN %s: OEM defaults\n", name);
		return;
	case FAN_PROFILE_FULL:
		fan_set_manual(bank, 100);
		break;
	case FAN_PROFILE_FIXED:
		fan_set_manual(bank, clampu(get_uint_option("fan_fixed_pct", 50), 20, 100));
		break;
	case FAN_PROFILE_SILENT:
	case FAN_PROFILE_BALANCED:
	case FAN_PROFILE_PERFORMANCE:
		fan_set_curve(bank, &presets[profile], min_pct);
		break;
	case FAN_PROFILE_CUSTOM:
		read_custom_curve(&custom);
		fan_set_curve(bank, &custom, min_pct);
		break;
	default:
		printk(BIOS_WARNING, "FAN %s: unknown profile %u, keeping OEM\n", name, profile);
		return;
	}
	printk(BIOS_INFO, "FAN %s: profile %u applied\n", name, profile);
}

void sg230_fan_apply_options(void)
{
	fan_apply_one(0x01, "fan_profile_sys", "SYS");
	fan_apply_one(0x02, "fan_profile_cpu", "CPU");
	fan_apply_one(0x03, "fan_profile_aux", "AUX");
	hwm_bank(0x00);
}

unsigned int sg230_fan_rpm(unsigned int fan)
{
	unsigned int rpm;

	if (fan > 2)
		return 0;
	hwm_bank(0x04);
	rpm = hwm_rd(0xc0 + 2 * fan) << 8;
	rpm |= hwm_rd(0xc1 + 2 * fan);
	hwm_bank(0x00);
	return rpm;
}

int sg230_cpu_temp(void)
{
	const msr_t status = rdmsr(0x19c);	/* IA32_THERM_STATUS */
	const msr_t target = rdmsr(0x1a2);	/* MSR_TEMPERATURE_TARGET */
	const int tjmax = (target.lo >> 16) & 0xff;

	if (!(status.lo & (1u << 31)) || !tjmax)
		return -1;
	return tjmax - (int)((status.lo >> 16) & 0x7f);
}
