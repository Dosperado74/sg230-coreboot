# Front LCD dashboard

Status display for the 16×2 EZIO LCD (COM2, 2400 baud) of the SG230 under Proxmox VE / Linux.
Python 3 standard library only.

Pages: CPU/RAM bars, swap and free memory, per-thread load, CPU history, network
up/down with history, SYS fan with PWM and CPU temperature, running VMs/CTs, storage
and disk I/O, Proxmox VE version and kernel, hostname and IP.

Buttons: Up/Down change the page, Enter pins it, Enter held for more than 1 s opens a menu
(display off, reboot, shutdown; closes after 30 s without a key), Esc returns to the first
page.

```
sh install.sh                     # as root on the host
systemctl stop sg230-lcd; sg230-lcd --keytest   # find the button bits
```

Configuration: `/etc/sg230-lcd.conf` (pages, interface, alarms, night mode, button mapping).
Use `glyphs = no` if the custom bar characters look wrong on your module.

## Several nodes in sync

The displays of a cluster can be kept in step. Every node needs the same list of
addresses; the management network is fine, any network they share works:

```
sh install.sh 10.10.10.45,10.10.10.46,10.10.10.47
```

or set `sync_peers` in `/etc/sg230-lcd.conf` and restart the service.

- `sync_mode = mirror`: identical content everywhere, with the values of the first
  reachable node in the list.
- `sync_mode = page`: the same page everywhere, each node with its own values.

Page keys, pin and "display off" work on any node and apply to all. The menu, alarms,
reboot and shutdown stay local to the node they appear on. If the leading node fails, the
next one takes over after about 3.5 s; a node without contact simply runs on its own.

`pages` and `night` should be the same on all nodes. The nodes talk over UDP port 5230
(`sync_port`), bound to the listed address only. The packets are not authenticated, so use a
trusted network. If the Proxmox VE firewall is active, allow the port in
`/etc/pve/firewall/cluster.fw`, section `[RULES]`:

```
IN ACCEPT -source 10.10.10.0/24 -p udp -dport 5230
```
