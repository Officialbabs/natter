"""Ed25519 is off in WhatsApp's page (account.py FEATURES_OFF, "WebCryptoSafeCurves"): WebKitGTK
signs and verifies it through libgcrypt, which aborts the whole page on a message of about 64 KB
or more ("Ohhhh jeeee: ... _gcry_sexp_find_token"). From 27 Dec 2026 WhatsApp's page died that way
seconds into every load."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from natter import account

ROOT = Path(__file__).resolve().parent.parent

PROBE_SCRIPT = r"""
import json, sys
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import GLib, WebKit
from natter.account import _features

mode = sys.argv[1]
settings = WebKit.Settings()
if mode == "natter":
    _features(settings)
view = WebKit.WebView(network_session=WebKit.NetworkSession.new_ephemeral(), settings=settings)
loop = GLib.MainLoop()
output = {}

CHECKS = '''
async function checks(big) {
  const out = {};
  const tryIt = async (name, fn) => {
    try { await fn(); out[name] = "ok"; } catch (e) { out[name] = e.name; }
  };
  await tryIt("ed25519", () => crypto.subtle.generateKey("Ed25519", false, ["sign", "verify"]));
  await tryIt("ed25519Import", () => crypto.subtle.importKey(
    "raw", new Uint8Array(32).fill(7), "Ed25519", false, ["verify"]));
  await tryIt("x25519", () => crypto.subtle.generateKey("X25519", false, ["deriveBits"]));
  if (big) {
    await tryIt("bigSign", async () => {
      const k = await crypto.subtle.generateKey("Ed25519", false, ["sign", "verify"]);
      const data = new Uint8Array(70000);
      const signature = await crypto.subtle.sign("Ed25519", k.privateKey, data);
      if (!await crypto.subtle.verify("Ed25519", k.publicKey, signature, data))
        throw new Error("bad signature");
    });
  }
  return out;
}
'''

if mode == "natter":
    js = CHECKS + '''
    const page = await checks(true);
    const source = checks.toString() + ";checks(true).then(r => postMessage(r), e => postMessage({error: String(e)}));";
    const worker = new Worker(URL.createObjectURL(new Blob([source], {type: "text/javascript"})));
    const inWorker = await new Promise(done => { worker.onmessage = e => done(e.data); });
    return JSON.stringify({page, worker: inWorker});
    '''
else:
    js = CHECKS + "return JSON.stringify({page: await checks(true)});"

def finished(v, res):
    try:
        output["result"] = json.loads(v.call_async_javascript_function_finish(res).to_string())
    except GLib.Error as error:
        output.setdefault("error", error.message)
    loop.quit()

def on_changed(v, ev):
    if ev == WebKit.LoadEvent.FINISHED:
        v.call_async_javascript_function(js, -1, None, None, None, None, finished)

def on_terminated(v, reason):
    output["terminated"] = reason.value_nick
    loop.quit()

view.connect("load-changed", on_changed)
view.connect("web-process-terminated", on_terminated)
view.load_html("<!doctype html><body>ok</body>", "https://webcrypto.test/")
GLib.timeout_add_seconds(20, loop.quit)
loop.run()
print(json.dumps(output))
"""


def _run_probe(mode: str) -> dict:
    env = dict(os.environ)
    env.pop("NATTER_FEATURES_ON", None)
    env.pop("NATTER_FEATURES_OFF", None)
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    proc = subprocess.run([sys.executable, "-c", PROBE_SCRIPT, mode],
                          env=env, capture_output=True, text=True, timeout=40)
    lines = [line for line in proc.stdout.splitlines() if line.strip().startswith("{")]
    if not lines:
        raise AssertionError(f"Probe produced no JSON.\nstdout={proc.stdout}\nstderr={proc.stderr}")
    return json.loads(lines[-1])


class FeatureListTest(unittest.TestCase):
    def test_ed25519_is_off_and_x25519_is_not(self):
        self.assertIn("WebCryptoSafeCurves", account.FEATURES_OFF)
        self.assertNotIn("WebCryptoX25519", account.FEATURES_OFF)


@unittest.skipUnless(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"),
                     "Live WebKitGTK tests need a graphical display")
class LiveWebCryptoTest(unittest.TestCase):
    def test_natter_page_has_no_ed25519_and_survives_a_big_message(self):
        res = _run_probe("natter")
        self.assertNotIn("terminated", res)
        for where in ("page", "worker"):
            with self.subTest(where=where):
                checks = res["result"][where]
                self.assertEqual(checks["ed25519"], "NotSupportedError")
                self.assertEqual(checks["ed25519Import"], "NotSupportedError")
                self.assertEqual(checks["bigSign"], "NotSupportedError")
                self.assertEqual(checks["x25519"], "ok")

    def test_webkits_own_ed25519_fails_a_big_message(self):
        """Why the feature stays off: with WebKit's defaults, a 70 KB message ends the page
        (libgcrypt 1.12.0) or is refused (1.12.3 on); it is never signed."""
        res = _run_probe("webkit")
        if "terminated" in res:
            self.assertEqual(res["terminated"], "crashed")
            return
        checks = res["result"]["page"]
        self.assertEqual(checks["ed25519"], "ok")
        self.assertNotEqual(checks["bigSign"], "ok")


if __name__ == "__main__":
    unittest.main()
