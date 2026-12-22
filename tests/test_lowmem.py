"""Memory warnings (lowmem.py, wired in app.py): they're acted on only when memory really is short,
then Natter's own caches go, once in 30 s, and never the pages' memory cache; the rest are said once
and counted hourly; the desktop's memory level warns as it rises, not as it falls."""

import ast
import contextlib
import os
import inspect
import io
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from types import SimpleNamespace

import gi

gi.require_version("WebKit", "6.0")
from gi.repository import Gio, GLib, GObject

from natter import NAME, lowmem
from natter import app as app_module
from natter.app import Natter
from natter.lowmem import ADA, AGAIN, COUNT_EVERY, SHORT, LowMemory, level_name
from natter.memguard import MiB
from natter.notify import Notifier

Level = Gio.MemoryMonitorWarningLevel


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Monitor(GObject.Object):
    """The system's memory monitor, as far as Natter listens to it."""

    __gsignals__ = {"low-memory-warning": (GObject.SignalFlags.RUN_LAST, None, (Level,))}


class LowMemoryTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.share = 0.06  # short of memory, unless a test says otherwise
        self.natter_sizes = [200 * MiB, 180 * MiB]
        self.own, self.trims = [], []
        self.low = LowMemory(own=lambda: self.own.append(True) or "3 chat pictures",
                             natter_held=lambda: self.natter_sizes.pop(0) if self.natter_sizes else None,
                             trim=lambda: self.trims.append(True), clock=self.clock, available=lambda: self.share)
        self.out = io.StringIO()
        redirect = contextlib.redirect_stdout(self.out)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)

    def lines(self):
        return self.out.getvalue().splitlines()

    def test_short_of_memory_natter_gives_its_own_back(self):
        self.assertTrue(self.low.warned(Level.LOW))
        self.assertEqual(self.own, [True])
        self.assertEqual(self.trims, [True])
        self.assertEqual(self.lines(), [
            "natter: memory: the system's memory monitor warns (low) with 6.0% of memory available: dropped 3 chat "
            f"pictures and gave Python's and malloc's free memory back; {NAME} held 200 → 180 MB (20 MB back)"])

    def test_with_memory_to_spare_a_warning_is_let_be(self):
        self.share = 0.22  # 22 Dec 2026: critical warnings with a fifth of the memory available
        for level in (Level.LOW, Level.MEDIUM, Level.CRITICAL):
            self.assertFalse(self.low.warned(level))
        self.assertEqual((self.own, self.trims), ([], []))
        self.assertEqual(self.lines(), [
            f"natter: memory: the system's memory monitor warns (low) with 22.0% of memory available; {NAME} gives "
            "memory back below 10%, and counts warnings with memory to spare in a line an hour"])

    def test_the_line_is_a_tenth_of_the_memory(self):
        self.assertEqual(SHORT, 0.10)  # where WebKit's own monitor starts releasing its pages' memory
        self.share = SHORT
        self.assertFalse(self.low.warned(Level.CRITICAL))
        self.share = SHORT - 0.001
        self.assertTrue(self.low.warned(Level.CRITICAL))

    def test_warnings_with_memory_to_spare_are_counted_once_an_hour(self):
        self.share = 0.24
        self.low.warned(Level.LOW)  # said at once
        for level, share in ((Level.LOW, 0.22), (Level.CRITICAL, 0.19), (Level.CRITICAL, 0.23)):
            self.clock.now += 600
            self.share = share
            self.low.warned(level)
        self.low.warned(Level.MEDIUM, ADA)
        self.assertEqual(len(self.lines()), 1)
        self.clock.now = 1000.0 + COUNT_EVERY
        self.share = 0.21
        self.low.warned(Level.CRITICAL)
        self.assertEqual(self.lines()[1],
                         "natter: memory: 5 warnings in the last 60 min came with memory to spare (the system's memory "
                         "monitor: low 1, critical 3; the desktop's memory level: medium 1), 19.0% of it available or more")
        self.clock.now += 60
        self.low.warned(Level.LOW)
        self.assertEqual(len(self.lines()), 2)  # counted from then on

    def test_one_warning_in_the_count(self):
        self.share = 0.3
        self.low.warned(Level.LOW)
        self.clock.now += COUNT_EVERY + 90
        self.low.warned(Level.MEDIUM)
        self.assertEqual(self.lines()[1], "natter: memory: 1 warning in the last 62 min came with memory to "
                                          "spare (the system's memory monitor: medium 1), 30.0% of it available or more")

    def test_the_figures_agree_with_the_line(self):
        # rounded, 9.96 % and 10.04 % would both read 10 %, one acted on and one not
        self.share = 0.1004
        self.low.warned(Level.LOW)
        self.share = 0.0996
        self.low.warned(Level.CRITICAL)
        self.assertIn("with 10.0% of memory available; ", self.lines()[0])
        self.assertIn("with 9.9% of memory available: ", self.lines()[1])
        self.assertEqual([lowmem.percent(share) for share in (0.29, 0.57, 0.1, 0.0)], ["29.0%", "57.0%", "10.0%", "0.0%"])

    def test_the_count_is_said_on_stopping(self):
        self.share = 0.3
        self.low.start(Monitor())
        self.low.warned(Level.LOW)  # said at once
        self.clock.now += 600
        self.low.warned(Level.MEDIUM)
        self.low.stop()
        self.assertEqual(self.lines()[1], "natter: memory: 1 warning in the last 10 min came with memory to spare "
                                          "(the system's memory monitor: medium 1), 30.0% of it available or more")
        self.low.stop()  # again: nothing more
        self.assertEqual(len(self.lines()), 2)

    def test_a_short_warning_within_thirty_seconds_is_not_counted_as_spare(self):
        self.assertTrue(self.low.warned(Level.LOW))
        self.assertFalse(self.low.warned(Level.CRITICAL))  # low-memory-monitor's burst: the same stall
        self.assertEqual(len(self.lines()), 1)
        self.assertEqual(self.low._unheeded, {})

    def test_start_hears_both_sources(self):
        heard = []

        class Desktop:
            def __init__(self, on_level):
                heard.append(on_level)

            def close(self):
                pass

        monitor = Monitor()
        with mock.patch.object(lowmem, "default_monitor", lambda: monitor), \
                mock.patch.object(lowmem, "AdaMemoryMonitor", Desktop):
            self.low.start()
        heard[0](Level.MEDIUM)
        self.clock.now += AGAIN
        monitor.emit("low-memory-warning", Level.LOW)
        self.low.stop()
        self.assertTrue(self.lines()[0].startswith("natter: memory: the desktop's memory level warns (medium) with"))
        self.assertTrue(self.lines()[1].startswith("natter: memory: the system's memory monitor warns (low) with"))

    def test_once_in_thirty_seconds(self):
        self.assertTrue(self.low.warned(Level.LOW))
        self.clock.now += AGAIN - 1
        self.assertFalse(self.low.warned(Level.CRITICAL))
        self.assertEqual(self.own, [True])
        self.clock.now += 1
        self.assertTrue(self.low.warned(Level.MEDIUM))
        self.assertEqual(self.own, [True, True])

    def test_the_same_from_the_desktops_memory_level(self):
        self.assertTrue(self.low.warned(Level.MEDIUM, ADA))
        self.assertIn("natter: memory: the desktop's memory level warns (medium) with 6.0% of memory available: dropped",
                      self.out.getvalue())

    def test_unmeasured_only_a_critical_warning_counts(self):
        self.share = None
        self.assertFalse(self.low.warned(Level.MEDIUM))
        self.assertIn("warns (medium) with no measure of the memory available;", self.out.getvalue())
        self.assertTrue(self.low.warned(Level.CRITICAL))
        self.assertIn("warns (critical) with no measure of the memory available: dropped 3 chat pictures",
                      self.out.getvalue())

    def test_nothing_of_its_own_to_drop(self):
        self.low.own = lambda: ""
        self.natter_sizes = []
        self.low.warned(Level.CRITICAL)
        self.assertEqual(self.lines(), ["natter: memory: the system's memory monitor warns (critical) with 6.0% of memory "
                                        "available: gave Python's and malloc's free memory back"])

    def test_never_the_pages_memory_cache(self):
        # WebKit 2.52's MEMORY_CACHE clear gave nothing back, and a page drawn again after one held
        # 110-120 MB more (lowmem.py): no part of Natter asks for it.
        self.assertNotIn("managers", inspect.signature(LowMemory).parameters)
        for path in sorted((Path(lowmem.__file__).parent).glob("*.py")):
            used = [node.lineno for node in ast.walk(ast.parse(path.read_text()))
                    if isinstance(node, ast.Attribute) and node.attr == "MEMORY_CACHE"]
            self.assertEqual(used, [], path.name)

    def test_it_listens_to_the_monitor_until_stopped(self):
        monitor = Monitor()
        self.low.start(monitor)
        monitor.emit("low-memory-warning", Level.LOW)
        self.assertEqual(self.own, [True])
        self.low.stop()
        self.clock.now += AGAIN
        monitor.emit("low-memory-warning", Level.LOW)
        self.assertEqual(self.own, [True])
        self.low.stop()  # again: nothing

    def test_level_names(self):
        self.assertEqual([level_name(level) for level in (50, 100, 255, 7)], ["low", "medium", "critical", "7"])

    def test_the_real_monitor_has_the_signal(self):
        monitor = Gio.MemoryMonitor.dup_default()
        self.assertTrue(GObject.signal_lookup("low-memory-warning", type(monitor)))

    def test_trim_runs_here(self):
        lowmem.trim()  # glibc's malloc_trim, or nothing where there's none


class AvailableTest(unittest.TestCase):
    def meminfo(self, text):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "meminfo"
        path.write_text(text)
        return path

    def test_memavailable_over_memtotal(self):
        path = self.meminfo("MemTotal:       16000000 kB\nMemFree:  900000 kB\nMemAvailable:    3200000 kB\n")
        self.assertAlmostEqual(lowmem.available(path), 0.2)

    def test_none_where_it_cant_be_read(self):
        self.assertIsNone(lowmem.available(Path("/nonexistent/meminfo")))
        self.assertIsNone(lowmem.available(self.meminfo("MemTotal: 16000000 kB\n")))
        self.assertIsNone(lowmem.available(self.meminfo("MemTotal: 0 kB\nMemAvailable: 0 kB\n")))

    def test_this_computers(self):
        share = lowmem.available()
        if share is None:
            self.skipTest("no /proc/meminfo here")
        self.assertTrue(0 <= share <= 1, share)


class AdaMemoryMonitorTest(unittest.TestCase):
    """The desktop's memory level says each change, both ways; only a rise is a warning."""

    def heard_for(self, *levels):
        """What's heard for these levels in turn; None is the service starting again."""
        bus, heard = Bus(), []
        lowmem.AdaMemoryMonitor(heard.append, bus=bus)
        for level in levels:
            if level is None:
                bus.callbacks["NameOwnerChanged"](None, "org.freedesktop.DBus", "/org/freedesktop/DBus",
                                                  "org.freedesktop.DBus", "NameOwnerChanged",
                                                  GLib.Variant("(sss)", ("org.ada.MemoryLevel", ":1.9", ":1.12")))
            else:
                bus.callbacks["Changed"](None, ":1.9", "/org/ada/MemoryLevel", "org.ada.MemoryLevel", "Changed",
                                         GLib.Variant("(s)", (level,)))
        return [level_name(level) for level in heard]

    def test_rises_warn(self):
        self.assertEqual(self.heard_for("moderate", "low", "critical"), ["low", "medium", "critical"])
        self.assertEqual(self.heard_for("critical"), ["critical"])

    def test_falls_dont(self):
        # 22 Dec 2026, 11:51:30: critical -> moderate was answered as a warning
        self.assertEqual(self.heard_for("critical", "low", "moderate", "normal"), ["critical"])

    def test_a_rise_after_a_fall_warns_again(self):
        self.assertEqual(self.heard_for("low", "moderate", "low", "normal", "moderate"), ["medium", "medium", "low"])

    def test_unknown_levels_are_let_be(self):
        self.assertEqual(self.heard_for("moderate", "dire", "LOW", ""), ["low", "medium"])

    def test_a_service_that_starts_again_starts_at_normal(self):
        # it doesn't say the level it starts at: a rise to critical after it comes back still warns
        self.assertEqual(self.heard_for("critical", None, "critical"), ["critical", "critical"])
        self.assertEqual(self.heard_for("critical", "critical"), ["critical"])

    def test_it_watches_only_its_own_service_and_lets_go_of_both(self):
        bus = Bus()
        monitor = lowmem.AdaMemoryMonitor(lambda level: None, bus=bus)
        self.assertEqual(bus.arg0["NameOwnerChanged"], "org.ada.MemoryLevel")
        monitor.close()
        self.assertEqual(sorted(bus.unsubscribed), [7, 8])
        monitor.close()
        self.assertEqual(len(bus.unsubscribed), 2)


class Bus:
    """A session bus stand-in: remembers the subscription and lets the test say the signal."""

    def __init__(self):
        self.subscribed = []
        self.unsubscribed = []
        self.callbacks, self.arg0 = {}, {}

    def signal_subscribe(self, sender, interface, member, path, arg0, flags, callback):
        self.subscribed.append((sender, interface, member, path))
        self.callback = self.callbacks[member] = callback
        self.arg0[member] = arg0
        return 6 + len(self.subscribed)

    def signal_unsubscribe(self, subscription):
        self.unsubscribed.append(subscription)


class PortalMonitorTest(unittest.TestCase):
    """Natter hides the system bus GLib's own monitor listens on, so it hears the portal's."""

    def test_the_portals_warning_becomes_the_signal_with_its_level(self):
        bus = Bus()
        monitor = lowmem.PortalMonitor(bus)
        self.assertEqual(bus.subscribed, [("org.freedesktop.portal.Desktop", "org.freedesktop.portal.MemoryMonitor",
                                           "LowMemoryWarning", "/org/freedesktop/portal/desktop")])
        heard = []
        monitor.connect("low-memory-warning", lambda _monitor, level: heard.append(level))
        bus.callback(None, ":1.5", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.MemoryMonitor",
                     "LowMemoryWarning", GLib.Variant("(y)", (100,)))
        self.assertEqual(heard, [100])

    def test_low_memory_answers_it_and_lets_go_on_stop(self):
        bus, clock, own = Bus(), Clock(), []
        low = LowMemory(own=lambda: own.append(True) or "", natter_held=lambda: None, trim=lambda: None, clock=clock,
                        available=lambda: 0.05)
        low.start(lowmem.PortalMonitor(bus))
        with contextlib.redirect_stdout(io.StringIO()):
            bus.callback(None, ":1.5", "/", "", "", GLib.Variant("(y)", (50,)))
        self.assertEqual(own, [True])
        low.stop()
        self.assertEqual(bus.unsubscribed, [7])

    def test_the_portal_is_used_while_the_system_bus_is_hidden(self):
        from natter import system
        saved = os.environ.get(system.SYSTEM_BUS)
        try:
            os.environ[system.SYSTEM_BUS] = system.NO_SYSTEM_BUS
            monitor = lowmem.default_monitor()
            self.assertIsInstance(monitor, lowmem.PortalMonitor)
            monitor.close()
            os.environ.pop(system.SYSTEM_BUS)
            self.assertNotIsInstance(lowmem.default_monitor(), lowmem.PortalMonitor)
        finally:
            if saved is None:
                os.environ.pop(system.SYSTEM_BUS, None)
            else:
                os.environ[system.SYSTEM_BUS] = saved


class WiringTest(unittest.TestCase):
    """Where app.py starts and stops it, and what it hands it."""

    def test_started_with_the_services_and_stopped_on_quitting(self):
        services = inspect.getsource(Natter._start_services)
        self.assertIn("LowMemory(own=self._drop_own_caches)", services)
        self.assertLess(services.index("self.low_memory.start()"), services.index("then()"))
        self.assertIn("self.low_memory.stop()", inspect.getsource(Natter.quit_natter))

    def test_a_hidden_window_trims_natter_before_the_reclaimer(self):
        reclaim = inspect.getsource(Natter._reclaim)
        self.assertIs(app_module.trim, lowmem.trim)
        self.assertLess(reclaim.index("trim()"), reclaim.index("self.reclaimer.start()"))

    def test_natters_own_caches_are_the_chats_pictures(self):
        fake = SimpleNamespace(notifier=SimpleNamespace(avatars={}))
        fake.notifier.forget_pictures = lambda: Notifier.forget_pictures(fake.notifier)
        fake.notifier.avatars.update({("a", "Mum"): ("1", None), ("a", "Work"): ("2", None)})
        self.assertEqual(Natter._drop_own_caches(fake), "2 chat pictures")
        self.assertEqual(fake.notifier.avatars, {})
        self.assertEqual(Natter._drop_own_caches(fake), "")


if __name__ == "__main__":
    unittest.main()
