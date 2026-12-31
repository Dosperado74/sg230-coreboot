#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""
sg230-lcd - status dashboard for the Portwell EZIO 16x2 front LCD of the
Sophos SG 230 (and similar appliances) running Proxmox VE / Linux.

No dependencies besides the Python 3 standard library.

LCD protocol (EZIO-100/300, 2400 8N1):
  0xFE <cmd>   HD44780 instruction (0x01 clear, 0x0C display on/no cursor,
               0x08 display off, 0x80|addr DDRAM, 0x40|addr CGRAM)
  0xFE 0x28    init, 0xFE 0x37 end
  0xFE 0x06    read keypad -> 0xFD 0x4n, low nibble active low (1 bit/key)
  any other byte >= 0x20 is a character; 0x01..0x07 = custom glyphs.

Usage:
  sg230-lcd                 run (as a service)
  sg230-lcd --sim           render to the terminal instead of the LCD
  sg230-lcd --keytest       show raw keypad codes
  sg230-lcd --message TEXT  show a message and exit (e.g. on shutdown)
"""

import argparse
import configparser
import glob
import json
import os
import re
import select
import signal
import socket
import subprocess
import sys
import termios
import time
from collections import deque

VERSION = "1.1"
COLS, ROWS = 16, 2
DEG = "\xdf"          # degree sign in the HD44780 A00 character ROM
BLOCK = "\xff"        # full block in the HD44780 ROM

DEFAULT_CONF = {
    "device": "/dev/ttyS1",
    "baud": "2400",
    "pages": "overview,memory,cores,history,network,nethistory,fans,proxmox,storage,system,ip",
    "page_seconds": "5",
    "interface": "auto",
    "storage_path": "/",
    "temp_alarm": "85",
    "fan_alarm_rpm": "0",
    "fans": "SYS",               # shown fans: SYS, CPU, AUX (SG230: passive CPU)
    "night": "",                 # e.g. 23-7 -> display off, any key wakes it
    "key_enter": "0",
    "key_up": "1",
    "key_down": "2",
    "key_esc": "3",
    "allow_power_menu": "yes",
    "glyphs": "yes",             # no -> plain ASCII if custom chars misbehave
    "sync_peers": "",            # IPs of all nodes, same list everywhere; empty = off
    "sync_mode": "mirror",       # mirror = same content, page = same page, own values
    "sync_port": "5230",         # UDP
}

# ---------------------------------------------------------------- glyphs --
# 5x8 bitmaps, row 0 = top. Slots 1..7 only (0x00 resets some EZIO firmwares).


def _hbar(cols):
    v = (0x1F << (5 - cols)) & 0x1F
    return [0, v, v, v, v, v, v, 0]


def _vbar(level):        # level 1..7 rows filled from the bottom
    return [0x1F if r >= 8 - level else 0 for r in range(8)]


ARROW_DN = [0x04, 0x04, 0x04, 0x04, 0x15, 0x0E, 0x04, 0x00]
ARROW_UP = [0x04, 0x0E, 0x15, 0x04, 0x04, 0x04, 0x04, 0x00]
FAN_FRAMES = [
    [0x00, 0x19, 0x0B, 0x04, 0x1A, 0x13, 0x00, 0x00],
    [0x00, 0x0C, 0x05, 0x1F, 0x14, 0x06, 0x00, 0x00],
    [0x00, 0x13, 0x1A, 0x04, 0x0B, 0x19, 0x00, 0x00],
    [0x00, 0x06, 0x14, 0x1F, 0x05, 0x0C, 0x00, 0x00],
]
THERMO = [0x04, 0x0A, 0x0A, 0x0A, 0x0E, 0x1F, 0x1F, 0x0E]
PIN = [0x0E, 0x0E, 0x0E, 0x04, 0x04, 0x04, 0x00, 0x00]

GLYPHS_BARS = {1: _hbar(1), 2: _hbar(2), 3: _hbar(3), 4: _hbar(4), 5: _hbar(5),
               6: ARROW_DN, 7: ARROW_UP}
GLYPHS_SPARK = {i: _vbar(i) for i in range(1, 8)}
GLYPHS_FAN = {1: FAN_FRAMES[0], 2: THERMO, 3: PIN, 6: ARROW_DN, 7: ARROW_UP}

G_DN, G_UP = "\x06", "\x07"

ASCII_FALLBACK = {
    "bars":  {1: "-", 2: "-", 3: "=", 4: "=", 5: "#", 6: "v", 7: "^"},
    "spark": {1: "_", 2: "_", 3: ".", 4: "-", 5: "-", 6: "=", 7: "#"},
    "fan":   {1: "*", 2: "T", 3: "P", 6: "v", 7: "^"},
}


def fan_glyphs(frame):
    return {**GLYPHS_FAN, 1: FAN_FRAMES[frame % 4]}


def glyph_kind(glyphs):
    if glyphs is GLYPHS_SPARK:
        return "spark"
    if glyphs.get(2) == THERMO:
        return "fan"
    return "bars"

# ------------------------------------------------------------ formatting --


def hbar(frac, width):
    """Smooth horizontal bar with 5 sub-steps per cell (glyph set BARS)."""
    steps = int(round(max(0.0, min(1.0, frac)) * width * 5))
    full, part = divmod(steps, 5)
    s = "\x05" * full + (chr(part) if part else "")
    return s.ljust(width)


def vlevel(frac):
    """One cell vertical level, 9 levels (glyph set SPARK)."""
    lv = int(round(max(0.0, min(1.0, frac)) * 8))
    return " " if lv == 0 else (BLOCK if lv == 8 else chr(lv))


def spark(values, width, vmax=None):
    vals = list(values)[-width:]
    top = vmax if vmax else max(vals + [1e-9])
    return "".join(vlevel(v / top if top else 0) for v in vals).rjust(width)


def si_rate(bps):
    """bits/s -> compact string, max 6 chars, e.g. '941.2M'."""
    for unit, div in (("G", 1e9), ("M", 1e6), ("k", 1e3)):
        if bps >= div:
            v = bps / div
            return (f"{v:.1f}" if v < 100 else f"{v:.0f}") + unit
    return f"{bps:.0f}"


def si_bytes(n):
    for unit, div in (("T", 1 << 40), ("G", 1 << 30), ("M", 1 << 20), ("k", 1 << 10)):
        if n >= div:
            v = n / div
            return (f"{v:.1f}" if v < 100 else f"{v:.0f}") + unit
    return f"{n:.0f}"


def gb(n):
    v = n / (1 << 30)
    return f"{v:.1f}" if v < 10 else f"{v:.0f}"


def fmt_uptime(sec):
    d, rem = divmod(int(sec), 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    return f"{d}d {h:02d}:{m:02d}" if d else f"{h:02d}:{m:02d}"


def fit(s):
    return s[:COLS].ljust(COLS)


def center(s):
    return s[:COLS].center(COLS)

# ----------------------------------------------------------------- data --


def read(path, default=None):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return default


class Metrics:
    """Collects all values once per second; keeps short histories."""

    def __init__(self, conf):
        self.conf = conf
        self.prev_cpu = None
        self.prev_net = None
        self.prev_disk = None
        self.prev_t = None
        self.cpu = 0.0
        self.threads = []
        self.mem = (0, 1)
        self.swap = (0, 0)
        self.rx = self.tx = 0.0
        self.iface = None
        self.link_speed = None
        self.dr = self.dw = 0.0
        self.cpu_hist = deque([0.0] * 64, maxlen=64)
        self.rx_hist = deque([0.0] * 16, maxlen=16)
        self.tx_hist = deque([0.0] * 16, maxlen=16)
        self.hwmon_pwm = {}
        self.hwmon_fans = self._find_fans()
        self.hwmon_temp = self._find_cpu_temp()
        self.pve_version = self._pve_version()
        self.kernel = os.uname().release
        self.hostname = socket.gethostname().split(".")[0]
        self._slow_t = 0
        self.vm = self.ct = (0, 0)
        self.ip = "-"
        self.update()

    # -- discovery
    @staticmethod
    def _hwmon_by_name(names):
        for d in glob.glob("/sys/class/hwmon/hwmon*"):
            n = (read(d + "/name", "") or "").strip()
            if n in names:
                return d
        return None

    def _find_fans(self):
        d = self._hwmon_by_name(("nct6779", "nct6775", "nct6776", "nct6791"))
        if not d:
            return {}
        # nct6775 driver: fan1 = SYSFAN, fan2 = CPUFAN, fan3 = AUXFAN0
        want = [f.strip().upper() for f in self.conf["fans"].split(",") if f.strip()]
        self.hwmon_pwm = {name: f"{d}/pwm{i}"
                          for i, name in ((1, "SYS"), (2, "CPU"), (3, "AUX"))
                          if name in want and os.path.exists(f"{d}/pwm{i}")}
        return {name: f"{d}/fan{i}_input"
                for i, name in ((1, "SYS"), (2, "CPU"), (3, "AUX"))
                if name in want and os.path.exists(f"{d}/fan{i}_input")}

    def _find_cpu_temp(self):
        d = self._hwmon_by_name(("coretemp",))
        if d:
            for lbl in glob.glob(d + "/temp*_label"):
                if (read(lbl, "") or "").startswith("Package"):
                    return lbl.replace("_label", "_input")
            p = d + "/temp1_input"
            if os.path.exists(p):
                return p
        for z in glob.glob("/sys/class/thermal/thermal_zone*"):
            if (read(z + "/type", "") or "").strip() == "x86_pkg_temp":
                return z + "/temp"
        return None

    @staticmethod
    def _pve_version():
        """'Proxmox VE 9.3.1' from dpkg, falls back to pveversion / os-release."""
        st = read("/var/lib/dpkg/status", "") or ""
        m = re.search(r"^Package: pve-manager\n(?:.+\n)*?Version: ([^\s]+)", st, re.M)
        if m:
            return "Proxmox VE " + m.group(1).split("-")[0]
        try:
            out = subprocess.run(["pveversion"], capture_output=True, text=True,
                                 timeout=5).stdout
            m = re.search(r"pve-manager/([\d.]+)", out)
            if m:
                return "Proxmox VE " + m.group(1)
        except (OSError, subprocess.SubprocessError):
            pass
        osr = read("/etc/os-release", "") or ""
        m = re.search(r'^PRETTY_NAME="?([^"\n]+)', osr, re.M)
        return m.group(1) if m else "Linux"

    # -- sampling
    def update(self):
        now = time.monotonic()
        dt = (now - self.prev_t) if self.prev_t else None
        self.prev_t = now
        self._cpu()
        self._mem()
        self._net(dt)
        self._disk(dt)
        if now - self._slow_t > 15:
            self._slow_t = now
            self._slow()

    def _cpu(self):
        cur = {}
        for line in (read("/proc/stat", "") or "").splitlines():
            if line.startswith("cpu"):
                p = line.split()
                v = list(map(int, p[1:9]))
                idle = v[3] + v[4]
                cur[p[0]] = (sum(v), idle)
        if self.prev_cpu:
            def usage(k):
                t0, i0 = self.prev_cpu.get(k, (0, 0))
                t1, i1 = cur[k]
                dt = t1 - t0
                return 0.0 if dt <= 0 else 1.0 - (i1 - i0) / dt
            self.cpu = usage("cpu")
            self.threads = [usage(k) for k in sorted(
                (k for k in cur if k != "cpu"), key=lambda k: int(k[3:]))]
            self.cpu_hist.append(self.cpu)
        self.prev_cpu = cur

    def _mem(self):
        mi = {}
        for line in (read("/proc/meminfo", "") or "").splitlines():
            k, _, v = line.partition(":")
            mi[k] = int(v.split()[0]) * 1024 if v.strip() else 0
        total = mi.get("MemTotal", 1)
        self.mem = (total - mi.get("MemAvailable", total), total)
        st = mi.get("SwapTotal", 0)
        self.swap = (st - mi.get("SwapFree", st), st)
        self.avail = mi.get("MemAvailable", 0)
        self.cached = mi.get("Cached", 0) + mi.get("Buffers", 0)
        # ZFS ARC counts as "used" for Linux but is freed on demand
        arc = re.search(r"^size\s+\d+\s+(\d+)",
                        read("/proc/spl/kstat/zfs/arcstats", "") or "", re.M)
        self.arc = int(arc.group(1)) if arc else None

    def _ifaces(self):
        res = {}
        for line in (read("/proc/net/dev", "") or "").splitlines()[2:]:
            name, _, rest = line.partition(":")
            v = rest.split()
            res[name.strip()] = (int(v[0]), int(v[8]))
        return res

    def _pick_iface(self, cur):
        want = self.conf["interface"]
        if want != "auto" and want in cur:
            return want
        for cand in ("vmbr0",):
            if cand in cur:
                return cand
        phys = [n for n in cur if os.path.exists(f"/sys/class/net/{n}/device")]
        return max(phys or [n for n in cur if n != "lo"] or ["lo"],
                   key=lambda n: sum(cur[n]))

    def _net(self, dt):
        cur = self._ifaces()
        self.iface = self._pick_iface(cur)
        if self.prev_net and dt and self.iface in self.prev_net:
            r0, t0 = self.prev_net[self.iface]
            r1, t1 = cur[self.iface]
            self.rx = max(0, r1 - r0) * 8 / dt
            self.tx = max(0, t1 - t0) * 8 / dt
            self.rx_hist.append(self.rx)
            self.tx_hist.append(self.tx)
        self.prev_net = cur

    def _disk(self, dt):
        tot_r = tot_w = 0
        for line in (read("/proc/diskstats", "") or "").splitlines():
            p = line.split()
            if len(p) < 10:
                continue
            name = p[2]
            if re.fullmatch(r"(sd[a-z]+|nvme\d+n\d+|vd[a-z]+)", name):
                tot_r += int(p[5]) * 512
                tot_w += int(p[9]) * 512
        if self.prev_disk and dt:
            self.dr = max(0, tot_r - self.prev_disk[0]) / dt
            self.dw = max(0, tot_w - self.prev_disk[1]) / dt
        self.prev_disk = (tot_r, tot_w)

    def _slow(self):
        # link speed of the shown interface (bridge -> first member port)
        spd = None
        ifc = self.iface or ""
        ports = glob.glob(f"/sys/class/net/{ifc}/brif/*")
        for cand in [ifc] + [os.path.basename(p) for p in ports]:
            v = (read(f"/sys/class/net/{cand}/speed", "") or "").strip()
            if v.lstrip("-").isdigit() and int(v) > 0:
                spd = int(v)
                break
        self.link_speed = spd
        # Proxmox guests: running = pid file / cgroup present
        vms = glob.glob("/etc/pve/qemu-server/*.conf")
        run_vm = 0
        for c in vms:
            vmid = os.path.basename(c)[:-5]
            pid = (read(f"/var/run/qemu-server/{vmid}.pid", "") or "").strip()
            if pid.isdigit() and os.path.exists(f"/proc/{pid}"):
                run_vm += 1
        cts = glob.glob("/etc/pve/lxc/*.conf")
        run_ct = sum(1 for c in cts
                     if os.path.isdir("/sys/fs/cgroup/lxc/" + os.path.basename(c)[:-5]))
        self.vm, self.ct = (run_vm, len(vms)), (run_ct, len(cts))
        self.ip = self._ip()

    def _ip(self):
        try:
            out = subprocess.run(["ip", "-4", "-o", "addr", "show", "scope", "global"],
                                 capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            return "-"
        addrs = re.findall(r"^\d+:\s+(\S+)\s+inet\s+([\d.]+)", out, re.M)
        for ifc, a in addrs:
            if ifc == self.iface:
                return a
        return addrs[0][1] if addrs else "no IP"

    # -- on demand
    def cpu_temp(self):
        v = read(self.hwmon_temp, None) if self.hwmon_temp else None
        return int(v) // 1000 if v and v.strip().lstrip("-").isdigit() else None

    def fans(self):
        res = {}
        for name, path in self.hwmon_fans.items():
            v = (read(path, "") or "").strip()
            if v.isdigit():
                res[name] = int(v)
        return res

    def fan_pwm(self):
        res = {}
        for name, path in self.hwmon_pwm.items():
            v = (read(path, "") or "").strip()
            if v.isdigit():
                res[name] = round(int(v) * 100 / 255)
        return res

    def cpu_mhz(self):
        f = glob.glob("/sys/devices/system/cpu/cpu*/cpufreq/scaling_cur_freq")
        vals = [int(read(p, "0") or 0) for p in f]
        vals = [v for v in vals if v]
        if vals:
            return max(vals) / 1000
        mhz = re.findall(r"cpu MHz\s*:\s*([\d.]+)", read("/proc/cpuinfo", "") or "")
        return max(map(float, mhz)) if mhz else None

    def storage(self):
        try:
            s = os.statvfs(self.conf["storage_path"])
        except OSError:
            return None
        total = s.f_blocks * s.f_frsize
        free = s.f_bavail * s.f_frsize
        return (total - free, total)

    @staticmethod
    def load():
        return (read("/proc/loadavg", "0 0 0") or "0 0 0").split()[:3]

    @staticmethod
    def uptime():
        return float((read("/proc/uptime", "0") or "0").split()[0])

# ------------------------------------------------------------- displays --


class EzioLCD:
    def __init__(self, dev, baud, use_glyphs=True):
        self.use_glyphs = use_glyphs
        self.kind = "bars"
        self.fd = os.open(dev, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        attrs = termios.tcgetattr(self.fd)
        speed = getattr(termios, f"B{baud}")
        attrs[0] = 0                                   # iflag
        attrs[1] = 0                                   # oflag
        attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        attrs[3] = 0                                   # lflag
        attrs[4] = attrs[5] = speed
        attrs[6][termios.VMIN] = 0
        attrs[6][termios.VTIME] = 0
        termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
        termios.tcflush(self.fd, termios.TCIOFLUSH)
        self.shadow = [" " * COLS for _ in range(ROWS)]
        self.glyphs = {}
        self.on = True
        self._cmd(0x28)              # init
        time.sleep(0.05)
        self.clear()
        self._cmd(0x0C)              # display on, cursor off

    def _w(self, data):
        os.write(self.fd, bytes(data))
        termios.tcdrain(self.fd)

    def _cmd(self, c, wait=0.005):
        self._w([0xFE, c])
        time.sleep(wait)

    def clear(self):
        self._cmd(0x01, 0.05)
        self.shadow = [" " * COLS for _ in range(ROWS)]

    def power(self, on):
        if on != self.on:
            self._cmd(0x0C if on else 0x08)
            self.on = on

    def load_glyphs(self, glyphs):
        kind = glyph_kind(glyphs)
        if kind != self.kind and not self.use_glyphs:
            self.shadow = [" " * COLS for _ in range(ROWS)]   # force redraw
        self.kind = kind
        if not self.use_glyphs:
            return
        changed = False
        for slot, rows in glyphs.items():
            if self.glyphs.get(slot) == rows:
                continue
            self._cmd(0x40 | (slot << 3))
            # CGRAM only uses bits 4..0; set bit 6 so no byte is 0x00/0x10/0xFE,
            # which the EZIO firmware treats as control codes.
            self._w([0x40 | (r & 0x1F) for r in rows])
            self.glyphs[slot] = rows
            changed = True
        if changed:
            self._cmd(0x80)          # back to DDRAM

    def show(self, lines):
        for r, line in enumerate(lines[:ROWS]):
            line = fit(line)
            if not self.use_glyphs:
                tab = ASCII_FALLBACK[self.kind]
                line = "".join(tab.get(ord(c), c) if ord(c) < 8 else c for c in line)
            old = self.shadow[r]
            if line == old:
                continue
            first = next(i for i in range(COLS) if line[i] != old[i])
            last = max(i for i in range(COLS) if line[i] != old[i])
            self._cmd((0x80 | (0x40 * r)) + first)
            self._w(line[first:last + 1].encode("latin-1", "replace"))
            self.shadow[r] = line

    def read_keys(self):
        """Returns the raw low nibble (active low) or None."""
        try:
            os.read(self.fd, 64)                       # drop stale bytes
        except BlockingIOError:
            pass
        self._w([0xFE, 0x06])
        buf = b""
        end = time.monotonic() + 0.12
        while time.monotonic() < end:
            r, _, _ = select.select([self.fd], [], [], 0.02)
            if r:
                try:
                    buf += os.read(self.fd, 16)
                except BlockingIOError:
                    pass
                i = buf.find(b"\xfd")
                if i >= 0 and len(buf) > i + 1:
                    return buf[i + 1] & 0x0F
        return None

    def close(self):
        os.close(self.fd)


class SimLCD:
    """Terminal preview: glyphs rendered as Unicode."""
    HB = {1: "▏", 2: "▎", 3: "▍", 4: "▋", 5: "█"}
    VB = {1: "▁", 2: "▂", 3: "▃", 4: "▄", 5: "▅", 6: "▆", 7: "▇"}

    def __init__(self, *_):
        self.glyphs = {}
        self.kind = "bars"
        self.on = True
        self.frames = []

    def load_glyphs(self, glyphs):
        self.kind = glyph_kind(glyphs)

    def _render(self, ch):
        o = ord(ch)
        if ch == BLOCK:
            return "█"
        if ch == DEG:
            return "°"
        if 1 <= o <= 7:
            if self.kind == "spark":
                return self.VB[o]
            if self.kind == "fan":
                return {1: "✻", 2: "θ", 3: "¶", 6: "↓", 7: "↑"}.get(o, "?")
            return {6: "↓", 7: "↑"}.get(o, self.HB.get(o, "?"))
        return ch

    def show(self, lines):
        out = ["".join(self._render(c) for c in fit(l)) for l in lines[:ROWS]]
        self.frames.append(out)
        if sys.stdout.isatty():
            sys.stdout.write("\x1b[2J\x1b[H")
        sys.stdout.write("┌" + "─" * COLS + "┐\n")
        for l in out:
            sys.stdout.write("│" + l + "│\n")
        sys.stdout.write("└" + "─" * COLS + "┘\n")
        sys.stdout.flush()

    def power(self, on):
        self.on = on

    def clear(self):
        pass

    def read_keys(self):
        return None

    def close(self):
        pass

# ------------------------------------------------------------------ sync --


class Sync:
    """Keeps the displays of several nodes in step (UDP, one datagram per second).

    The shared state (page, pinned, off) carries a version (counter, writer) and
    the highest version wins, so a key press on any node takes effect on all of
    them. Only the leader, the first reachable node of sync_peers, turns the
    pages; it also sends its rendered page for sync_mode = mirror. When it goes
    away the next node takes over. Menu, alarms and power actions are never
    transmitted: they always concern the node they appear on.
    """
    PROTO = 1
    BEAT = 0.9
    TIMEOUT = 3.5

    def __init__(self, conf):
        self.peers = [p.strip() for p in conf["sync_peers"].split(",") if p.strip()]
        self.port = int(conf["sync_port"])
        mode = conf["sync_mode"].strip().lower()
        if mode not in ("mirror", "page"):
            raise SystemExit(f"sync_mode = {mode}: use mirror or page")
        self.mirror = mode == "mirror"
        self.sock = None
        self.me = None               # index of this node in peers
        self.seen = {}               # peer index -> time of its last packet
        self.ver = (0, -1)
        self.frame = None            # (version, glyphs, lines) from the leader
        self.last_tx = 0.0
        self.retry_t = 0.0
        self.warned = False

    def open(self):
        """Bind to the address of the list that is ours; retried until it is up."""
        now = time.monotonic()
        if self.sock or now < self.retry_t:
            return
        self.retry_t = now + 5
        for i, ip in enumerate(self.peers):
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.bind((ip, self.port))
            except OSError:
                s.close()
                continue
            s.setblocking(False)
            self.sock, self.me = s, i
            print(f"sync: {ip}:{self.port}, node {i + 1} of {len(self.peers)}", flush=True)
            return
        if not self.warned:
            self.warned = True
            print("sync: no address of sync_peers is available on this node (yet), "
                  "running unsynchronised", file=sys.stderr, flush=True)

    def leader(self):
        now = time.monotonic()
        alive = [i for i, t in self.seen.items() if now - t < self.TIMEOUT]
        return min(alive + [self.me]) if self.me is not None else None

    def is_leader(self):
        return self.leader() == self.me

    def commit(self):
        """This node changed the shared state; it is sent with the next frame."""
        self.ver = (self.ver[0] + 1, -1 if self.me is None else self.me)
        self.last_tx = 0.0

    def send(self, msg):
        if not self.sock:
            return
        self.last_tx = time.monotonic()
        data = json.dumps({"v": self.PROTO, **msg}).encode()
        for i, ip in enumerate(self.peers):
            if i != self.me:
                try:
                    self.sock.sendto(data, (ip, self.port))
                except OSError:
                    pass             # peer or link down, the next beat retries

    def recv(self, timeout):
        """Wait up to timeout for packets, return [(peer index, message)]."""
        self.open()
        if not self.sock:
            time.sleep(timeout)
            return []
        res = []
        if select.select([self.sock], [], [], timeout)[0]:
            for _ in range(64):
                try:
                    data, addr = self.sock.recvfrom(2048)
                except OSError:
                    break
                if addr[0] not in self.peers or addr[0] == self.peers[self.me]:
                    continue
                msg = self.parse(data)
                if msg:
                    res.append((self.peers.index(addr[0]), msg))
        return res

    @classmethod
    def parse(cls, data):
        """Decode and validate a datagram, None if it is not usable."""
        try:
            d = json.loads(data)
            if d["v"] != cls.PROTO:
                return None
            if d.get("bye"):
                return {"bye": True}
            msg = {"ver": (int(d["ver"][0]), int(d["ver"][1])), "page": str(d["page"]),
                   "pin": bool(d["pin"]), "off": bool(d["off"]), "wake": bool(d["wake"]),
                   "frame": None}
            if d.get("frame"):
                kind, anim, lines = d["frame"]
                glyphs = {"bars": GLYPHS_BARS, "spark": GLYPHS_SPARK,
                          "fan": fan_glyphs(int(anim))}[kind]
                msg["frame"] = (glyphs, [str(lines[0]), str(lines[1])])
            return msg
        except (ValueError, KeyError, TypeError, IndexError, AttributeError):
            return None

    def close(self):
        if self.sock:
            self.send({"bye": True})
            self.sock.close()
            self.sock = None

# ----------------------------------------------------------------- pages --


class Dashboard:
    def __init__(self, lcd, m, conf, sync=None):
        self.lcd, self.m, self.conf, self.sync = lcd, m, conf, sync
        self.pages = [p.strip() for p in conf["pages"].split(",") if p.strip()]
        self.idx = 0
        self.page_t = time.monotonic()
        self.pinned = False
        self.fan_frame = 0
        self.menu = None
        self.menu_sel = 0
        self.confirm = None
        self.wake_until = 0
        self.key_wake = False        # last shared change came from a key
        self.alarm_blink = False
        self.force_off = False

    # ---- page renderers: return (glyphset, [line1, line2])
    def p_overview(self):
        m = self.m
        used, tot = m.mem
        ram = f"{gb(used)}/{gb(tot)}G"
        return GLYPHS_BARS, [
            "CPU" + hbar(m.cpu, 9) + f"{m.cpu * 100:3.0f}%",
            "RAM" + hbar(used / tot, COLS - 4 - len(ram)) + " " + ram,
        ]

    def p_memory(self):
        """Complements the overview (which already shows used/total GB)."""
        m = self.m
        su, st = m.swap
        if st:
            txt = f"{gb(su)}/{gb(st)}G"
            l1 = "Swap" + hbar(su / st, COLS - 5 - len(txt)) + " " + txt
        else:
            l1 = "Swap: keiner"
        lbl, val = ("ARC", m.arc) if m.arc else ("Cache", m.cached)
        a, b = gb(m.avail), gb(val)
        bi = f"{val / (1 << 30):.0f}"
        for left, right in ((f"frei {a}G", f"{lbl} {b}G"), (f"frei {a}G", f"{lbl}{b}G"),
                            (f"frei{a}G", f"{lbl}{b}G"), (f"frei{a}G", f"{lbl}{bi}G")):
            if len(left) + 1 + len(right) <= COLS:
                break
        return GLYPHS_BARS, [l1, left.ljust(COLS - len(right)) + right]

    def p_cores(self):
        m = self.m
        mhz = m.cpu_mhz()
        t = m.cpu_temp()
        l1 = f"CPU{m.cpu * 100:4.0f}%" + (f" {mhz / 1000:4.2f}GHz" if mhz else "")
        bars = "".join(vlevel(u) for u in m.threads[:10])
        tstr = f"{t}{DEG}C" if t is not None else ""
        return GLYPHS_SPARK, [l1, bars.ljust(COLS - len(tstr)) + tstr]

    def p_history(self):
        m = self.m
        h = list(m.cpu_hist)
        # 16 cells x 4 s = last 64 s
        cells = [sum(h[i:i + 4]) / 4 for i in range(0, 64, 4)]
        return GLYPHS_SPARK, [f"CPU{m.cpu * 100:4.0f}% max{max(h) * 100:3.0f}%",
                              spark(cells, 16, 1.0)]

    def p_network(self):
        m = self.m
        ifc = (m.iface or "-")[:7]
        spd = m.link_speed
        sp = ("" if not spd else (f"{spd // 1000}G" if spd >= 1000 else f"{spd}M"))
        return GLYPHS_BARS, [
            f"{G_DN}{si_rate(m.rx):>6}b/s {ifc[:5]:>5}",
            f"{G_UP}{si_rate(m.tx):>6}b/s {sp:>5}",
        ]

    def p_nethistory(self):
        m = self.m
        top = max(list(m.rx_hist) + list(m.tx_hist) + [1.0])
        graph = "v" + spark(m.rx_hist, 7, top) + "^" + spark(m.tx_hist, 7, top)
        return GLYPHS_SPARK, [f"NET 16s max{si_rate(top):>5}"[:COLS], graph]

    def p_fans(self):
        m = self.m
        fans = m.fans()
        t = m.cpu_temp()
        g = fan_glyphs(self.fan_frame if any(v > 0 for v in fans.values()) else 0)
        if not fans:
            return g, ["\x01 Fans: n/a", "modprobe nct6775"]
        pwm = m.fan_pwm()
        names = list(fans)
        # one fan per line: "<fan>SYS  1450 rpm"; temperature + PWM below
        line1 = f"\x01{names[0]}{fans[names[0]]:6d} rpm"
        if len(names) > 1:
            line2 = f"\x01{names[1]}{fans[names[1]]:6d} rpm"
        else:
            temp = f"\x02{t}{DEG}C" if t is not None else ""
            duty = f"PWM{pwm[names[0]]:4d}%" if names[0] in pwm else ""
            line2 = temp.ljust(COLS - len(duty)) + duty
        return g, [line1, line2]

    def p_proxmox(self):
        m = self.m
        la = m.load()
        return GLYPHS_BARS, [
            f"VM {m.vm[0]}/{m.vm[1]}  CT {m.ct[0]}/{m.ct[1]}",
            f"up {fmt_uptime(m.uptime())} L{la[0]}"[:COLS],
        ]

    def p_storage(self):
        m = self.m
        st = m.storage()
        io = f"R{si_bytes(m.dr):>5} W{si_bytes(m.dw):>5}/s"
        if not st:
            return GLYPHS_BARS, ["Storage n/a", io]
        used, tot = st
        l1 = "SSD " + hbar(used / tot, 7) + f"{used / tot * 100:4.0f}%"
        free = f"{si_bytes(tot - used)}B frei von {si_bytes(tot)}B"
        if len(free) > COLS:
            free = f"{si_bytes(tot - used)} frei/{si_bytes(tot)}"[:COLS]
        # wall clock, so that synchronised nodes alternate together
        return GLYPHS_BARS, [l1, io if int(time.time() / 3) % 2 else free]

    def p_system(self):
        m = self.m
        return GLYPHS_BARS, [center(m.pve_version), center(m.kernel)]

    def p_ip(self):
        m = self.m
        return GLYPHS_BARS, [center(m.hostname), center(m.ip)]

    @property
    def animating(self):
        return self.pages[self.idx] == "fans"

    # ---- alarms
    def alarm(self):
        m = self.m
        t = m.cpu_temp()
        lim = int(self.conf["temp_alarm"])
        if t is not None and t >= lim:
            return [center("!! CPU HOT !!"), center(f"{t}{DEG}C >= {lim}{DEG}C")]
        fmin = int(self.conf["fan_alarm_rpm"])
        if fmin > 0:
            for k, v in m.fans().items():
                if v < fmin:
                    return [center(f"!! {k}_FAN !!"), center(f"{v} rpm < {fmin}")]
        return None

    # ---- menu
    MENU = ["Seite fixieren", "Display aus", "Neustart", "Herunterfahren", "Zurueck"]

    def menu_lines(self):
        if self.confirm:
            return [center(self.confirm + "?"), center("ENTER=ja ESC=nein")]
        sel = self.MENU[self.menu_sel]
        nxt = self.MENU[(self.menu_sel + 1) % len(self.MENU)]
        return [(">" + sel)[:COLS], (" " + nxt)[:COLS]]

    def key(self, name, long_press=False):
        before = self._shared()
        self._key(name, long_press)
        if self.sync and (not self.menu or self._shared() != before):
            self.key_wake = not self.force_off
            self.sync.commit()

    def _key(self, name, long_press):
        self.wake_until = time.monotonic() + 30
        if self.menu:
            if self.confirm:
                if name == "enter":
                    self._power(self.confirm)
                self.confirm = None
                return
            if name in ("up", "down"):
                d = -1 if name == "up" else 1
                self.menu_sel = (self.menu_sel + d) % len(self.MENU)
            elif name == "esc":
                self.menu = None
            elif name == "enter":
                item = self.MENU[self.menu_sel]
                if item == "Seite fixieren":
                    self.pinned = not self.pinned
                    self.menu = None
                elif item == "Display aus":
                    self.menu = None
                    self.wake_until = 0
                    self.lcd.power(False)
                    self.force_off = True
                elif item in ("Neustart", "Herunterfahren"):
                    if self.conf.getboolean("allow_power_menu"):
                        self.confirm = item
                else:
                    self.menu = None
            return
        if self.force_off:
            self.force_off = False
            self.lcd.power(True)
            return
        if name == "enter" and long_press:
            self.menu, self.menu_sel = True, 0
        elif name == "enter":
            self.pinned = not self.pinned
        elif name in ("up", "down"):
            d = -1 if name == "up" else 1
            self.idx = (self.idx + d) % len(self.pages)
            self.page_t = time.monotonic()
        elif name == "esc":
            self.idx, self.pinned = 0, False
            self.page_t = time.monotonic()

    def _power(self, what):
        self.lcd.show([center(what), center("...")])
        cmd = ["systemctl", "reboot" if what == "Neustart" else "poweroff"]
        subprocess.Popen(cmd)

    def night(self):
        rng = self.conf["night"].strip()
        if not rng:
            return False
        a, b = (int(x) for x in rng.split("-"))
        h = time.localtime().tm_hour
        return (a <= h < b) if a < b else (h >= a or h < b)

    # ---- synchronisation with the other nodes
    def _shared(self):
        return self.pages[self.idx], self.pinned, self.force_off

    def _sync_frame(self, now):
        """Do this node's part and return what to show (None = keep the display)."""
        s = self.sync
        leader = s.is_leader()
        if leader and self._advance(now):
            self.key_wake = False
            s.commit()
        if leader or not s.mirror:
            out = self._content()
        else:
            out = s.frame[1:] if s.frame and s.frame[0] == s.ver else None
        if leader or now - s.last_tx >= s.BEAT:
            page, pin, off = self._shared()
            msg = {"ver": s.ver, "page": page, "pin": pin, "off": off,
                   "wake": self.key_wake}
            if leader:
                glyphs, lines = out
                kind = glyph_kind(glyphs)
                anim = FAN_FRAMES.index(glyphs[1]) if kind == "fan" else 0
                msg["frame"] = [kind, anim, lines]
            s.send(msg)              # before the slow LCD write
        return out

    def sync_wait(self, timeout):
        """Sleep, but wake up early (True) when a peer requires a new frame."""
        s = self.sync
        redraw = False
        for peer, msg in s.recv(timeout):
            now = time.monotonic()
            if msg.get("bye"):
                s.seen.pop(peer, None)
                continue
            s.seen[peer] = now
            if msg["ver"] > s.ver:
                s.ver = msg["ver"]
                self.pinned, self.force_off = msg["pin"], msg["off"]
                self.key_wake = msg["wake"]
                if self.key_wake:
                    self.wake_until = now + 30
                elif self.force_off:
                    self.wake_until = 0
                if msg["page"] in self.pages and msg["page"] != self.pages[self.idx]:
                    self.idx = self.pages.index(msg["page"])
                    self.page_t = now
                redraw = True
            elif msg["ver"] < s.ver:
                s.last_tx = 0.0      # peer is behind (e.g. just started): tell it
                redraw = True
            if msg["frame"] and peer == s.leader():
                s.frame = (msg["ver"],) + msg["frame"]
                redraw = redraw or s.mirror
        return redraw

    # ---- frame
    def _advance(self, now):
        if self.pinned or now - self.page_t < float(self.conf["page_seconds"]):
            return False
        self.idx = (self.idx + 1) % len(self.pages)
        self.page_t = now
        return True

    def _content(self):
        name = self.pages[self.idx]
        fn = getattr(self, "p_" + name, None)
        glyphs, lines = fn() if fn else (GLYPHS_BARS, [f"? page {name}", ""])
        if self.pinned:
            lines = [fit(lines[0])[:COLS - 1] + "*", lines[1]]
        return glyphs, lines

    def frame(self):
        now = time.monotonic()
        out = self._sync_frame(now) if self.sync else None
        if self.force_off:
            self.lcd.power(False)
            return
        if self.night() and now > self.wake_until:
            self.lcd.power(False)
            return
        self.lcd.power(True)

        if self.menu and now > self.wake_until:
            self.menu = self.confirm = None        # forgotten menu, 30 s without a key
        if self.menu:
            self.lcd.load_glyphs(GLYPHS_BARS)
            self.lcd.show(self.menu_lines())
            return

        al = self.alarm()
        if al:
            self.alarm_blink = not self.alarm_blink
            self.lcd.load_glyphs(GLYPHS_BARS)
            self.lcd.show(al if self.alarm_blink else ["", ""])
            return

        if not self.sync:
            self._advance(now)
            out = self._content()
        if out:
            self.lcd.load_glyphs(out[0])
            self.lcd.show(out[1])

# ------------------------------------------------------------------ main --


def splash(lcd, m):
    lcd.load_glyphs(GLYPHS_BARS)
    title = m.pve_version if m.pve_version.startswith("Proxmox") else "Sophos SG 230"
    for i in range(0, 17, 2):
        lcd.show([center(title), "\x05" * i])
        time.sleep(0.12)
    lcd.show([center(title), center(m.hostname)])
    time.sleep(1.5)


def load_conf(path):
    cp = configparser.ConfigParser()
    cp.read_dict({"lcd": DEFAULT_CONF})
    if path and os.path.exists(path):
        cp.read(path)
    return cp["lcd"]


def keytest(lcd):
    print("Druecke die Tasten (Strg+C beendet). Ruhewert ist normalerweise 0xF.")
    last = None
    while True:
        v = lcd.read_keys()
        if v != last:
            bits = "" if v is None else " ".join(
                f"bit{b}" for b in range(4) if not v & (1 << b))
            print(f"raw={'-' if v is None else hex(v)}  gedrueckt: {bits or '-'}")
            last = v
        time.sleep(0.1)


def main():
    ap = argparse.ArgumentParser(description="SG230 EZIO LCD dashboard")
    ap.add_argument("-c", "--config", default="/etc/sg230-lcd.conf")
    ap.add_argument("--sim", action="store_true", help="render to terminal")
    ap.add_argument("--keytest", action="store_true")
    ap.add_argument("--message", nargs="+", help="show up to 2 lines and exit")
    ap.add_argument("--frames", type=int, default=0, help="sim: stop after N frames")
    args = ap.parse_args()
    conf = load_conf(args.config)

    lcd = SimLCD() if args.sim else EzioLCD(conf["device"], int(conf["baud"]),
                                            conf.getboolean("glyphs"))

    if args.keytest:
        keytest(lcd)
        return
    if args.message:
        lcd.load_glyphs(GLYPHS_BARS)
        lines = (args.message + ["", ""])[:2]
        lcd.show([center(lines[0]), center(lines[1])])
        lcd.close()
        return

    stop = {"flag": False}

    def _sig(*_):
        stop["flag"] = True
    signal.signal(signal.SIGTERM, _sig)
    signal.signal(signal.SIGINT, _sig)

    sync = Sync(conf) if conf["sync_peers"].strip() else None
    m = Metrics(conf)
    splash(lcd, m)
    dash = Dashboard(lcd, m, conf, sync)
    keymap = {int(conf[f"key_{n}"]): n for n in ("enter", "up", "down", "esc")}

    last_sample = 0.0
    prev_keys = 0xF
    press_t = {}
    frames = 0
    while not stop["flag"]:
        now = time.monotonic()
        if now - last_sample >= 1.0:
            last_sample = now
            m.update()
            dash.fan_frame += 1
            dash.frame()
            frames += 1
            if args.frames and frames >= args.frames:
                break
        elif dash.animating and not dash.menu:
            dash.fan_frame += 1            # animations between samples
            dash.frame()

        k = lcd.read_keys()
        if k is not None:
            for bit, name in keymap.items():
                was = not prev_keys & (1 << bit)
                isp = not k & (1 << bit)
                if isp and not was:
                    press_t[bit] = now
                elif was and not isp:
                    held = now - press_t.pop(bit, now)
                    dash.key(name, long_press=held >= 1.2)
                    dash.frame()
            prev_keys = k
        pause = 0.15 if not args.sim else 0.25
        if not sync:
            time.sleep(pause)
        elif dash.sync_wait(pause):
            dash.frame()

    if sync:
        sync.close()
    try:
        state = ""
        try:
            state = subprocess.run(["systemctl", "is-system-running"], capture_output=True,
                                   text=True, timeout=2).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
        lcd.power(True)
        lcd.load_glyphs(GLYPHS_BARS)
        msg = "faehrt herunter" if state == "stopping" else "LCD-Dienst aus"
        lcd.show([center(m.hostname), center(msg)])
    finally:
        lcd.close()


if __name__ == "__main__":
    main()
