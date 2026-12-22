"""Natter's answer to the computer's memory warnings: when memory really is short, Natter gives back
what of its own it can make again; otherwise it lets the warnings be.

Two sources warn. The desktop portal relays low-memory-monitor (what GLib's GMemoryMonitor hears;
Natter hides the system bus GLib's own monitor listens on, system.py, so PortalMonitor hears the
portal on the session bus instead), and the desktop's early memory level (org.ada.MemoryLevel),
where there is one. low-memory-monitor (2.1) warns on stalls, not on what's left: one complete
stall of a tenth of a second is enough for low, medium and critical at once, and its own "half the
memory is free" check never holds (an integer division). On 22 Dec 2026 it warned every few minutes
(half a minute to ten apart), and in a 15-minute watch with about a fifth of the memory available.
The memory level warns as it rises; a fall is no warning.

So a warning only asks Natter to look: it reads /proc/meminfo and acts only below SHORT, a tenth of
the memory available, the line where WebKit's own monitor starts releasing its pages' memory (90 %
used). Then Natter drops the chats' pictures it keeps for notifications (notify.py), collects
Python's garbage and hands malloc's free pages back, at most once in AGAIN. Where /proc/meminfo
can't be read, only a critical warning does that. Warnings that come with memory to spare aren't
logged one by one: the first says so, then they're counted, in a line at the first one after
COUNT_EVERY (and on stopping).

The pages are left to WebKit. Natter used to clear their memory cache (WebsiteDataTypes.MEMORY_CACHE)
at every warning, and it gave back next to nothing: 3,317 of 3,327 clears in Natter's log freed under
10 MB, measured as the clear finished; and in the minute after one, neither the real page nor a
lab's (18 runs) shrank any more than without it. In WebKit 2.52 the clear releases nothing itself:
it takes resources out of the memory cache (and empties the back/forward and CORS preflight caches),
with no collection or trim (WebProcess::deleteWebsiteData). An image still on the page keeps its
decoded pixels, and going by WebKit's source is then out of reach of its own pruning: drawn again, a
lab page held 110 to 120 MB more than without the clear (6 runs of 6). WebKit frees pages itself:
its UI process's monitor tells them when the system is short (90 % used: unused cache entries and
small caches go, and malloc is trimmed; 95 %: decoded images and compiled code too, and a garbage
collection is asked for), and each page checks its own resident size against the limits app.py
sets. The guard (memguard.py) and fresh pages (app.py) take the rest, and the warnings change none
of their rules: never a reload, never a web process's end.
"""

from __future__ import annotations

import ctypes
import gc
import math
import os
import time
from pathlib import Path
from typing import Callable, Optional

from gi.repository import Gio, GObject

from . import NAME
from .memguard import held
from .system import NO_SYSTEM_BUS, SYSTEM_BUS

AGAIN = 30.0  # seconds before Natter gives back its own again
SHORT = 0.10  # memory available, as a share of all of it, below which a warning is acted on
COUNT_EVERY = 3600.0  # seconds between the lines that count warnings with memory to spare
CRITICAL = int(Gio.MemoryMonitorWarningLevel.CRITICAL)
ADA_ORDER = ("normal", "moderate", "low", "critical")  # org.ada.MemoryLevel's levels, rising
ADA_LEVELS = {
    "moderate": int(Gio.MemoryMonitorWarningLevel.LOW),
    "low": int(Gio.MemoryMonitorWarningLevel.MEDIUM),
    "critical": CRITICAL,
}
MEMINFO = Path("/proc/meminfo")
MONITOR = "the system's memory monitor"  # the portal's warnings, or GLib's
ADA = "the desktop's memory level"  # org.ada.MemoryLevel


def level_name(level: int) -> str:
    """The level's name: low, medium, critical, or the number of one GLib doesn't name."""
    try:
        return Gio.MemoryMonitorWarningLevel(level).value_nick
    except (ValueError, AttributeError):
        return str(level)


def sizes_line(before: int, after: int) -> str:
    """What was held before and after, and what came back, for the log."""
    return f" held {before >> 20} → {after >> 20} MB ({max(0, before - after) >> 20} MB back)"


def available(meminfo: Path = MEMINFO) -> Optional[float]:
    """The share of memory available (MemAvailable / MemTotal), or None where it can't be read."""
    try:
        text = meminfo.read_text()
    except OSError:
        return None
    values = {}
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if key in ("MemTotal", "MemAvailable") and value.split() and value.split()[0].isdigit():
            values[key] = int(value.split()[0])
    if values.get("MemTotal", 0) <= 0 or "MemAvailable" not in values:
        return None
    return values["MemAvailable"] / values["MemTotal"]


def percent(share: float) -> str:
    """A share as a percentage for the log, rounded down to a tenth, so it agrees with the line:
    9.9 % below SHORT, 10.0 % at it (rounded, both would read 10 %)."""
    return f"{math.floor(share * 1000 + 1e-6) / 10:.1f}%"


def left(share: Optional[float]) -> str:
    """How much memory is available, for the log."""
    return f"{percent(share)} of memory available" if share is not None else "no measure of the memory available"


def trim() -> None:
    """Python's garbage collected, then malloc's free pages back to the kernel (glibc only)."""
    gc.collect()
    try:
        ctypes.CDLL(None).malloc_trim(0)
    except (OSError, AttributeError):
        pass


class PortalMonitor(GObject.Object):
    """The desktop portal's memory warnings (org.freedesktop.portal.MemoryMonitor, on the session
    bus), as a GObject with Gio.MemoryMonitor's low-memory-warning signal."""

    __gsignals__ = {
        "low-memory-warning": (GObject.SignalFlags.RUN_LAST, None, (int,)),
    }

    def __init__(self, bus: Optional[Gio.DBusConnection] = None) -> None:
        super().__init__()
        self._bus = bus or Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self._subscription = self._bus.signal_subscribe(
            "org.freedesktop.portal.Desktop", "org.freedesktop.portal.MemoryMonitor", "LowMemoryWarning",
            "/org/freedesktop/portal/desktop", None, Gio.DBusSignalFlags.NONE, self._heard)

    def _heard(self, _bus, _sender, _path, _interface, _signal, parameters) -> None:
        self.emit("low-memory-warning", parameters.unpack()[0])

    def close(self) -> None:
        if self._subscription:
            self._bus.signal_unsubscribe(self._subscription)
            self._subscription = 0


def default_monitor() -> GObject.Object:
    """GLib's monitor, or the portal's while Natter has hidden the system bus from itself."""
    if os.environ.get(SYSTEM_BUS) == NO_SYSTEM_BUS:
        return PortalMonitor()
    return Gio.MemoryMonitor.dup_default()


class AdaMemoryMonitor:
    """The desktop's early memory level on the session bus (org.ada.MemoryLevel Changed(s)). It says
    each change, both ways: a rise to moderate, low or critical is a warning (LOW, MEDIUM or
    CRITICAL); a fall, or back to normal, isn't. Unknown levels are let be. It doesn't say the level
    it starts at, so the level counts as normal until it says otherwise, and again whenever the
    service comes and goes (NameOwnerChanged): its first change after Natter starts may be a fall
    taken for a rise, which only has Natter look."""

    def __init__(self, on_level: Callable[[int], None], bus: Optional[Gio.DBusConnection] = None) -> None:
        self._on_level = on_level
        self._rank = 0  # normal, until it says otherwise
        self._bus = bus or Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self._owner = self._bus.signal_subscribe(
            "org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged", "/org/freedesktop/DBus",
            "org.ada.MemoryLevel", Gio.DBusSignalFlags.NONE, self._restarted)
        self._subscription = self._bus.signal_subscribe(
            "org.ada.MemoryLevel", "org.ada.MemoryLevel", "Changed",
            "/org/ada/MemoryLevel", None, Gio.DBusSignalFlags.NONE, self._heard)

    def _restarted(self, *_args) -> None:
        self._rank = 0

    def _heard(self, _bus, _sender, _path, _interface, _signal, parameters) -> None:
        name = str(parameters.unpack()[0]).lower()
        if name not in ADA_ORDER:
            return
        rank, before = ADA_ORDER.index(name), self._rank
        self._rank = rank
        if rank > before:
            self._on_level(ADA_LEVELS[name])

    def close(self) -> None:
        for subscription in (self._subscription, self._owner):
            if subscription:
                self._bus.signal_unsubscribe(subscription)
        self._subscription = self._owner = 0


class LowMemory:
    """Answers the warnings: `available()` says how much memory is left, `own()` drops Natter's own
    caches and says what went, and `natter_held()` (Natter itself) is read before and after, for
    the log."""

    def __init__(self, own: Optional[Callable[[], str]] = None,
                 natter_held: Callable[[], Optional[int]] = lambda: held(os.getpid()),
                 trim: Callable[[], None] = trim, clock: Callable[[], float] = time.monotonic,
                 available: Callable[[], Optional[float]] = available) -> None:
        self.own = own
        self.natter_held = natter_held
        self.trim = trim
        self.clock = clock
        self.available = available
        self._answered: Optional[float] = None  # when Natter last gave back its own
        self._unheeded: dict[tuple[str, str], int] = {}  # (source, level) -> warnings with memory to spare
        self._lowest: Optional[float] = None  # the least memory available at one of them
        self._counted: Optional[float] = None  # when they were last counted (None: not yet)
        self._monitor: Optional[GObject.Object] = None
        self._handler = 0
        self._ada_monitor: Optional[AdaMemoryMonitor] = None

    def start(self, monitor: Optional[GObject.Object] = None) -> None:
        self._monitor = monitor or default_monitor()
        self._handler = self._monitor.connect("low-memory-warning", lambda _monitor, level: self.warned(level))
        if monitor is None:
            try:
                self._ada_monitor = AdaMemoryMonitor(lambda level: self.warned(level, ADA))
            except Exception:
                self._ada_monitor = None

    def stop(self) -> None:
        if self._unheeded and self._counted is not None:
            self._count(self.clock())
        if self._monitor is not None and self._handler:
            self._monitor.disconnect(self._handler)
        if isinstance(self._monitor, PortalMonitor):
            self._monitor.close()
        if self._ada_monitor is not None:
            self._ada_monitor.close()
        self._monitor, self._handler, self._ada_monitor = None, 0, None

    def warned(self, level, source: str = MONITOR) -> bool:
        """A warning at `level` from `source`: if memory really is short (below SHORT; unmeasured,
        a critical warning), Natter's own caches go, unless they went within AGAIN. Whether they
        went now."""
        level, now = int(level), self.clock()
        name, share = level_name(level), self.available()
        short = level >= CRITICAL if share is None else share < SHORT
        if not short:
            self._unheeded_one(source, name, share, now)
            return False
        if self._answered is not None and now - self._answered < AGAIN:
            return False
        self._answered = now
        self._give_back(source, name, share)
        return True

    def _unheeded_one(self, source: str, name: str, share: Optional[float], now: float) -> None:
        """A warning with memory to spare: the first is said, then they're counted, in a line at the
        first one after COUNT_EVERY (and on stopping)."""
        if self._counted is None:
            print(f"natter: memory: {source} warns ({name}) with {left(share)}; {NAME} gives memory back "
                  f"below {SHORT:.0%}, and counts warnings with memory to spare in a line an hour", flush=True)
            self._counted = now
            return
        self._unheeded[source, name] = self._unheeded.get((source, name), 0) + 1
        if share is not None:
            self._lowest = share if self._lowest is None else min(self._lowest, share)
        if now - self._counted >= COUNT_EVERY:
            self._count(now)

    def _count(self, now: float) -> None:
        """The line that counts the warnings with memory to spare since the last."""
        count = sum(self._unheeded.values())
        sources = []
        for each in (MONITOR, ADA):
            levels = [f"{level} {n}" for (said, level), n in self._unheeded.items() if said == each]
            if levels:
                sources.append(f"{each}: {', '.join(levels)}")
        least = f", {percent(self._lowest)} of it available or more" if self._lowest is not None else ""
        print(f"natter: memory: {count} warning{'s' if count != 1 else ''} in the last "
              f"{round((now - self._counted) / 60)} min came with memory to spare ({'; '.join(sources)}){least}",
              flush=True)
        self._unheeded, self._lowest, self._counted = {}, None, now

    def _give_back(self, source: str, name: str, share: Optional[float]) -> None:
        before = self.natter_held()
        words = self.own() if self.own else ""
        self.trim()
        after = self.natter_held()
        dropped = f"dropped {words} and " if words else ""
        sizes = f"; {NAME}{sizes_line(before, after)}" if before is not None and after is not None else ""
        print(f"natter: memory: {source} warns ({name}) with {left(share)}: {dropped}gave Python's and "
              f"malloc's free memory back{sizes}", flush=True)
