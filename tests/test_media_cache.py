"""Persistent WhatsApp Web media cache (account.py): enabling StorageAPI and StorageAPIEstimate
so WAWebStoreQuotaManager sizes lru-media-store above 0 bytes for stickers and statuses, while
keeping ServiceWorkers disabled."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import gi

gi.require_version("WebKit", "6.0")
from gi.repository import WebKit

from natter import account

ROOT = Path(__file__).resolve().parent.parent


class MediaCacheSwitchTest(unittest.TestCase):
    def test_default_enabled_and_opt_outs(self):
        self.assertTrue(account.media_cache_enabled(""))
        for on in ("1", "true", "TRUE", "on", "yes", "  1  "):
            with self.subTest(raw=on):
                self.assertTrue(account.media_cache_enabled(on))
        for off in ("0", "false", "FALSE", "off", "OFF", "no", "  0  "):
            with self.subTest(raw=off):
                self.assertFalse(account.media_cache_enabled(off))


class MediaCacheFeatureWiringTest(unittest.TestCase):
    def test_storage_api_features_enabled_while_service_workers_stay_off(self):
        for name in ("StorageAPI", "StorageAPIEstimate"):
            self.assertIn(name, account.FEATURES_ON)
            self.assertNotIn(name, account.FEATURES_OFF)
        self.assertIn("ServiceWorkers", account.FEATURES_OFF)

    @unittest.skipUnless(
        os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"),
        "WebKit.Settings() requires a graphical display in WebKitGTK 6.0",
    )
    def test_settings_apply_features_and_respect_off_override(self):
        settings = WebKit.Settings()
        account._features(settings)
        by_id = {}
        feats = WebKit.Settings.get_all_features()
        for i in range(feats.get_length()):
            feat = feats.get(i)
            by_id[feat.get_identifier()] = feat
        self.assertTrue(settings.get_feature_enabled(by_id["StorageAPI"]))
        self.assertTrue(settings.get_feature_enabled(by_id["StorageAPIEstimate"]))
        self.assertFalse(settings.get_feature_enabled(by_id["ServiceWorkers"]))

        # An explicit off list still wins over FEATURES_ON (NATTER_FEATURES_OFF precedence).
        account._features(settings, off=("StorageAPIEstimate",), on=account.FEATURES_ON)
        self.assertFalse(settings.get_feature_enabled(by_id["StorageAPIEstimate"]))


PROBE_SCRIPT = """
import json, sys
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import GLib, WebKit
from natter.account import _features, make_network_session, raise_origin_storage_quota

data_dir, cache_dir, mode = sys.argv[1], sys.argv[2], sys.argv[3]
raise_origin_storage_quota()
_anchor = WebKit.NetworkSession.new_ephemeral()
session = make_network_session(data_dir, cache_dir)

settings = WebKit.Settings()
_features(settings)
view = WebKit.WebView(network_session=session, settings=settings)
loop = GLib.MainLoop()
output = {}

if mode == "write":
    js = '''
    const out = {
      hasStorage: !!navigator.storage,
      hasEstimate: !!(navigator.storage && typeof navigator.storage.estimate === "function"),
      hasCaches: "caches" in self,
      hasSW: "serviceWorker" in navigator,
    };
    if (out.hasEstimate) {
      out.estimateBefore = await navigator.storage.estimate();
    }
    const cache = await caches.open("lru-media-array-buffer-cache");
    const payload = new Uint8Array(128 * 1024);
    for (let i = 0; i < payload.length; i++) payload[i] = (i * 31) & 0xff;
    const key = "https://_media_cache_v2_.whatsapp.com/lru-media-array-buffer-cache_sticker1";
    await cache.put(key, new Response(payload));
    if (out.hasEstimate) {
      out.estimateAfter = await navigator.storage.estimate();
    }
    return JSON.stringify(out);
    '''
elif mode == "read":
    js = '''
    const out = {
      hasEstimate: !!(navigator.storage && typeof navigator.storage.estimate === "function"),
      hasCaches: "caches" in self,
      hasSW: "serviceWorker" in navigator,
    };
    const cache = await caches.open("lru-media-array-buffer-cache");
    const key = "https://_media_cache_v2_.whatsapp.com/lru-media-array-buffer-cache_sticker1";
    const resp = await cache.match(key);
    if (resp) {
      const buf = new Uint8Array(await resp.arrayBuffer());
      let ok = buf.length === 128 * 1024;
      for (let i = 0; ok && i < buf.length; i++) {
        if (buf[i] !== ((i * 31) & 0xff)) ok = false;
      }
      out.hitBytes = buf.length;
      out.intact = ok;
    } else {
      out.hitBytes = 0;
      out.intact = false;
    }
    return JSON.stringify(out);
    '''
else:
    js = '''
    return JSON.stringify({
      hasStorage: !!navigator.storage,
      hasEstimate: !!(navigator.storage && typeof navigator.storage.estimate === "function"),
      hasSW: "serviceWorker" in navigator,
    });
    '''

def on_changed(v, ev):
    if ev == WebKit.LoadEvent.FINISHED:
        def cb(v, res):
            val = v.call_async_javascript_function_finish(res)
            output["result"] = json.loads(val.to_string())
            loop.quit()
        v.call_async_javascript_function(js, -1, None, None, None, None, cb)

view.connect("load-changed", on_changed)
view.load_html("<!doctype html><body>ok</body>", "https://mediacache.test/")
GLib.timeout_add_seconds(15, loop.quit)
loop.run()
print(json.dumps(output))
"""


def _run_probe(data_dir: str, cache_dir: str, mode: str, env_extra: dict) -> dict:
    env = dict(os.environ)
    env.pop("NATTER_STORAGE_RATIO", None)
    env.pop("NATTER_MEDIA_CACHE", None)
    env.pop("NATTER_FEATURES_ON", None)
    env.pop("NATTER_FEATURES_OFF", None)
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env.update(env_extra)
    proc = subprocess.run(
        [sys.executable, "-c", PROBE_SCRIPT, data_dir, cache_dir, mode],
        env=env, capture_output=True, text=True, timeout=25, check=True,
    )
    lines = [line for line in proc.stdout.splitlines() if line.strip().startswith("{")]
    if not lines:
        raise AssertionError(f"Probe produced no JSON.\nstdout={proc.stdout}\nstderr={proc.stderr}")
    return json.loads(lines[-1])


@unittest.skipUnless(
    os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"),
    "Live WebKitGTK media cache tests require a graphical display",
)
class LiveWebKitMediaCacheTest(unittest.TestCase):
    def test_media_cache_persists_across_restarts(self):
        with tempfile.TemporaryDirectory(prefix="natter_mediacache_") as tmp:
            data_dir = os.path.join(tmp, "data")
            cache_dir = os.path.join(tmp, "cache")
            wrote = _run_probe(data_dir, cache_dir, "write", {})["result"]
            self.assertTrue(wrote["hasStorage"])
            self.assertTrue(wrote["hasEstimate"])
            self.assertTrue(wrote["hasCaches"])
            self.assertFalse(wrote["hasSW"])
            # Quota must be well above WebKit's 1,000 MiB default so WAWebStoreQuotaManager
            # gives lru-media-store a meaningful disk budget (20% of quota).
            self.assertGreaterEqual(wrote["estimateBefore"]["quota"], 4 * 1024 * 1024 * 1024)
            self.assertGreaterEqual(wrote["estimateAfter"]["usage"], 128 * 1024)

            read = _run_probe(data_dir, cache_dir, "read", {})["result"]
            self.assertTrue(read["hasEstimate"])
            self.assertTrue(read["hasCaches"])
            self.assertFalse(read["hasSW"])
            self.assertEqual(read["hitBytes"], 128 * 1024)
            self.assertTrue(read["intact"])

    def test_opt_out_leaves_storage_api_off(self):
        with tempfile.TemporaryDirectory(prefix="natter_mediacache_off_") as tmp:
            res = _run_probe(
                os.path.join(tmp, "data"),
                os.path.join(tmp, "cache"),
                "check",
                {"NATTER_MEDIA_CACHE": "0"},
            )["result"]
            self.assertFalse(res["hasEstimate"])
            self.assertFalse(res["hasSW"])


if __name__ == "__main__":
    unittest.main()
