/* SPDX-License-Identifier: GPL-2.0-only */

#include <acpi/acpi.h>
#include <arch/io.h>
#include <cpu/x86/smm.h>
#include <soc/iomap.h>
#include <soc/pm.h>
#include <types.h>

#define SIO_PORT		0x2e
#define SIO_LDN_DEEP_SLEEP	0x16
#define SIO_DSLP_CR30		0x30
#define  SIO_DSLP_DEEP_S5_EN	(1 << 0)

/*
 * The setup option "wake_on_lan" is not readable in SMM. mainboard_final()
 * programs the SIO Deep S5 bit from it (Deep S5 off <=> WoL on) and that bit
 * sits in the battery backed VRTC well, so it doubles as the WoL flag here.
 */
static bool sg230_wol_enabled(void)
{
	u8 cr30;

	outb(0x87, SIO_PORT);
	outb(0x87, SIO_PORT);
	outb(0x07, SIO_PORT);
	outb(SIO_LDN_DEEP_SLEEP, SIO_PORT + 1);
	outb(SIO_DSLP_CR30, SIO_PORT);
	cr30 = inb(SIO_PORT + 1);
	outb(0xaa, SIO_PORT);

	return !(cr30 & SIO_DSLP_DEEP_S5_EN);
}

/*
 * Runs after the common S5 handler disabled all GPEs, right before SLP_EN.
 * Linux (ACPICA fixed event init) sets PM1_EN.PCIEXP_WAKE_DIS while booting,
 * which blocks the I211 PCIe WAKE#. Clear it again so an armed NIC can wake
 * the system from S3/S5.
 */
void mainboard_smi_sleep_finalize(u8 slp_typ)
{
	u16 pm1_en;

	if (slp_typ != ACPI_S3 && slp_typ != ACPI_S5)
		return;
	if (!sg230_wol_enabled())
		return;

	pm1_en = inw(ACPI_BASE_ADDRESS + PM1_EN);
	outw(pm1_en & ~PCIEXPWAK_DIS, ACPI_BASE_ADDRESS + PM1_EN);
}
