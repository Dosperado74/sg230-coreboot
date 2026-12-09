# Front LCD dashboard

Status display for the 16×2 EZIO LCD (COM2, 2400 baud) of the SG230 under Proxmox VE / Linux.
Python 3 standard library only.

Pages: CPU/RAM bars, swap and free memory, per-thread load, CPU history, network
up/down with history, SYS fan with PWM and CPU temperature, running VMs/CTs, storage
and disk I/O, Proxmox VE version and kernel, hostname and IP.

Buttons: Up/Down change the page, Enter pins it, Enter held for more than 1 s opens a menu
(display off, reboot, shutdown), Esc returns to the first page.

```
sh install.sh                     # as root on the host
systemctl stop sg230-lcd; sg230-lcd --keytest   # find the button bits
```

Configuration: `/etc/sg230-lcd.conf` (pages, interface, alarms, night mode, button mapping).
Use `glyphs = no` if the custom bar characters look wrong on your module.
