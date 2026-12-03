"""WebKitGTK 6.0 per-origin storage quota fix (account.py, app.py): parsing NATTER_STORAGE_RATIO,
wiring before the first WebKitNetworkSession, and live WebKitGTK verification."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from natter import account

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WEBKIT_QUOTA = 1000 * 1024 * 1024  # 1,000 MiB (0x3e800000)


class StorageRatioParsingTest(unittest.TestCase):
    def test_defaults_and_opt_outs(self):
        self.assertEqual(account.storage_ratio(""), account.ORIGIN_STORAGE_RATIO)
        for off in ("0", "-1", "off", "OFF", "default", "  default  "):
            with self.subTest(raw=off):
                self.assertIsNone(account.storage_ratio(off))

    def test_custom_and_invalid_values(self):
        self.assertEqual(account.storage_ratio("0.25"), 0.25)
        self.assertEqual(account.storage_ratio("0.6"), 0.6)
        self.assertEqual(account.storage_ratio("1.0"), 1.0)
        for bad in ("-0.5", "1.5", "nan", "inf", "-inf", "abc"):
            with self.subTest(raw=bad):
                self.assertEqual(account.storage_ratio(bad), account.ORIGIN_STORAGE_RATIO)


class StorageQuotaWiringTest(unittest.TestCase):
    def test_app_raises_quota_before_first_network_session(self):
        text = (ROOT / "natter" / "app.py").read_text()
        raise_pos = text.index("raise_origin_storage_quota()")
        anchor_pos = text.index("WebKit.NetworkSession.new_ephemeral()")
        self.assertLess(raise_pos, anchor_pos)

    def test_account_uses_make_network_session(self):
        text = (ROOT / "natter" / "account.py").read_text()
        self.assertIn("self.session = make_network_session(str(data), str(cache))", text)


PROBE_SCRIPT = """
import json, os, sys
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import GLib, WebKit
from natter.account import make_network_session, raise_origin_storage_quota

data_dir, cache_dir, mode = sys.argv[1], sys.argv[2], sys.argv[3]
applied = raise_origin_storage_quota()
# Mirror Natter's start-up: an ephemeral sandbox anchor before the persistent account session.
_anchor = WebKit.NetworkSession.new_ephemeral()
session = make_network_session(data_dir, cache_dir)

settings = WebKit.Settings()
feats = WebKit.Settings.get_all_features()
for i in range(feats.get_length()):
    feat = feats.get(i)
    if feat.get_identifier() in ("StorageAPI", "StorageAPIEstimate"):
        settings.set_feature_enabled(feat, True)

view = WebKit.WebView(network_session=session, settings=settings)
loop = GLib.MainLoop()
output = {}

if mode == "estimate":
    js = "return JSON.stringify(await navigator.storage.estimate());"
elif mode == "fill":
    js = '''
    const est0 = await navigator.storage.estimate();
    let err = null, written = 0;
    try {
      const db = await new Promise((res, rej) => {
        const req = indexedDB.open("wa_sim", 1);
        req.onupgradeneeded = () => req.result.createObjectStore("s");
        req.onsuccess = () => res(req.result);
        req.onerror = () => rej(req.error || new Error("open failed"));
      });
      const chunk = new Uint8Array(1024 * 1024);
      for (let i = 0; i < 30; i++) {
        await new Promise((res, rej) => {
          const tx = db.transaction("s", "readwrite");
          const put = tx.objectStore("s").put(chunk, i);
          tx.oncomplete = () => res();
          tx.onabort = () => rej(tx.error || put.error || new Error("tx aborted"));
          put.onerror = () => rej(put.error || tx.error || new Error("put error"));
        });
        written++;
      }
      db.close();
    } catch (e) {
      err = e ? `${e.name || "Error"}: ${e.message || e}` : "unknown";
    }
    const est1 = await navigator.storage.estimate();
    return JSON.stringify({est0, written, err, est1});
    '''
else:
    js = '''
    const est0 = await navigator.storage.estimate();
    let err = null, count = -1;
    try {
      const db = await new Promise((res, rej) => {
        const req = indexedDB.open("wa_sim", 1);
        req.onupgradeneeded = () => req.result.createObjectStore("s");
        req.onsuccess = () => res(req.result);
        req.onerror = () => rej(req.error || new Error("open failed"));
      });
      count = await new Promise((res, rej) => {
        const tx = db.transaction("s", "readwrite");
        const put = tx.objectStore("s").put(new Uint8Array(1024 * 1024), 999);
        const c = tx.objectStore("s").count();
        tx.oncomplete = () => res(c.result);
        tx.onabort = () => rej(tx.error || put.error || new Error("tx aborted"));
        put.onerror = () => rej(put.error || tx.error || new Error("put error"));
      });
      db.close();
    } catch (e) {
      err = e ? `${e.name || "Error"}: ${e.message || e}` : "unknown";
    }
    const est1 = await navigator.storage.estimate();
    return JSON.stringify({est0, count, err, est1});
    '''

def on_changed(v, ev):
    if ev == WebKit.LoadEvent.FINISHED:
        def cb(v, res):
            val = v.call_async_javascript_function_finish(res)
            output["applied"] = applied
            output["result"] = json.loads(val.to_string())
            loop.quit()
        v.call_async_javascript_function(js, -1, None, None, None, None, cb)

view.connect("load-changed", on_changed)
view.load_html("<!doctype html><body>ok</body>", "https://quota.test/")
GLib.timeout_add_seconds(15, loop.quit)
loop.run()
print(json.dumps(output))
"""


@unittest.skipUnless(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"),
                     "needs a display for live WebKitGTK WebView")
class LiveWebKitQuotaTest(unittest.TestCase):
    def _run_probe(self, data_dir: str, cache_dir: str, mode: str, ratio_env=None) -> dict:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        if ratio_env is None:
            env.pop(account.STORAGE_RATIO_SWITCH, None)
        else:
            env[account.STORAGE_RATIO_SWITCH] = ratio_env
        out = subprocess.check_output(
            [sys.executable, "-c", PROBE_SCRIPT, data_dir, cache_dir, mode],
            env=env, text=True, timeout=25,
        ).strip()
        return json.loads(out)

    def test_raises_origin_quota_above_1000_mib_default(self):
        with tempfile.TemporaryDirectory(prefix="natter_quota_test_") as folder:
            off = self._run_probe(f"{folder}/d0", f"{folder}/c0", "estimate", ratio_env="0")
            self.assertIsNone(off["applied"])
            self.assertEqual(off["result"]["quota"], DEFAULT_WEBKIT_QUOTA)

            on = self._run_probe(f"{folder}/d1", f"{folder}/c1", "estimate", ratio_env=None)
            self.assertEqual(on["applied"], account.ORIGIN_STORAGE_RATIO)
            # On volumes >= 4 GiB, 0.5 ratio exceeds WebKit's 1,000 MiB default (typically 4–8 GiB).
            st = os.statvfs(folder)
            vol_total = st.f_blocks * st.f_frsize
            if vol_total >= 4 * 1024 ** 3:
                self.assertGreater(on["result"]["quota"], DEFAULT_WEBKIT_QUOTA * 2)

    def test_over_quota_indexeddb_recovers_with_raised_ratio(self):
        with tempfile.TemporaryDirectory(prefix="natter_quota_repro_") as folder:
            data_dir, cache_dir = f"{folder}/data", f"{folder}/cache"
            # Cap quota to ~0.0005 of volume (a few MiB on tmpfs) and fill until QuotaExceededError.
            st = os.statvfs(folder)
            vol_total = st.f_blocks * st.f_frsize
            tiny_ratio = f"{min(0.001, max(0.00005, (6 * 1024 * 1024) / max(vol_total, 1))):.6f}"

            filled = self._run_probe(data_dir, cache_dir, "fill", ratio_env=tiny_ratio)
            self.assertIsNotNone(filled["result"]["err"])
            self.assertIn("QuotaExceededError", filled["result"]["err"])
            written = filled["result"]["written"]
            self.assertGreater(written, 0)

            # Reopening the same origin directory under the same tiny quota fails with QuotaExceededError.
            blocked = self._run_probe(data_dir, cache_dir, "reopen", ratio_env=tiny_ratio)
            self.assertIsNotNone(blocked["result"]["err"])
            self.assertIn("QuotaExceededError", blocked["result"]["err"])

            # Reopening the exact same over-quota directory with Natter's default ratio recovers cleanly.
            recovered = self._run_probe(data_dir, cache_dir, "reopen", ratio_env=None)
            self.assertIsNone(recovered["result"]["err"])
            self.assertEqual(recovered["result"]["count"], written + 1)


if __name__ == "__main__":
    unittest.main()
