"""Video readback (camfix/nattercamfix.c), live: a <video> drawn onto a 2D canvas and read back
(drawImage, getImageData: how WhatsApp makes a video's thumbnail) gives the video's own pixels
with WebKit's GL video sink, not transparent black or leftover memory. WebKit runs in a window of
its own with the tracer built from this tree, turned on by gstfix.apply() as Natter does. Skipped
without a display, ffmpeg, a C compiler and GStreamer's headers, or GStreamer 1.28."""

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from natter import gstfix

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "natter" / "camfix" / "nattercamfix.c"
# Passed on to the probe: what it needs to find Python's modules and to reach the display.
PASSED_ON = ("PATH", "PYTHONPATH", "GI_TYPELIB_PATH", "LD_LIBRARY_PATH", "LANG", "WAYLAND_DISPLAY", "DISPLAY",
             "XAUTHORITY", "XDG_RUNTIME_DIR", "GDK_BACKEND")

LIVE_PROBE = r"""
import http.server, json, sys, threading
from pathlib import Path
sys.path.insert(0, sys.argv[2])
from natter import gstfix
fix = gstfix.apply(dirs=[Path(sys.argv[3])])  # as Natter does, with the plugin just built
print("FIX:" + json.dumps({"on": fix.on, "reason": fix.reason}), flush=True)

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import GLib, Gtk, WebKit

mp4_bytes = open(sys.argv[1], "rb").read()
PAGE = b'''<!doctype html><body>
<video id="v" muted playsinline width="160" height="120"></video>
<canvas id="c" width="32" height="32"></canvas>
<script>
(async () => {
  const blob = await (await fetch("/v.mp4")).blob();
  const v = document.getElementById("v");
  v.src = URL.createObjectURL(blob);
  await new Promise(r => v.addEventListener("loadeddata", r, {once: true}));
  v.currentTime = 0.2;
  await new Promise(r => v.addEventListener("seeked", r, {once: true}));
  const ctx = document.getElementById("c").getContext("2d");
  ctx.drawImage(v, 0, 0, 32, 32);
  const d = ctx.getImageData(0, 0, 32, 32).data;
  let nonOpaque = 0, rSum = 0, gSum = 0, bSum = 0;
  for (let i = 0; i < d.length; i += 4) {
    rSum += d[i]; gSum += d[i + 1]; bSum += d[i + 2];
    if (d[i + 3] !== 255) nonOpaque++;
  }
  const n = d.length / 4;
  document.title = JSON.stringify({nonOpaque, meanR: Math.round(rSum / n), meanG: Math.round(gSum / n),
                                   meanB: Math.round(bSum / n)});
})().catch(e => { document.title = JSON.stringify({error: String(e)}); });
</script></body>'''

class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body, kind = (mp4_bytes, "video/mp4") if self.path == "/v.mp4" else (PAGE, "text/html")
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a): pass

srv = http.server.HTTPServer(("127.0.0.1", 0), H)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

app = Gtk.Application(application_id=None)
def on_activate(a):
    win = Gtk.ApplicationWindow(application=a, default_width=240, default_height=200)
    settings = WebKit.Settings()
    settings.set_property("media-playback-requires-user-gesture", False)
    settings.set_hardware_acceleration_policy(WebKit.HardwareAccelerationPolicy.ALWAYS)
    view = WebKit.WebView(settings=settings, network_session=WebKit.NetworkSession.new_ephemeral())
    win.set_child(view)
    win.present()
    def on_title(v, _p):
        t = v.get_title()
        if t and t.startswith("{"):
            print("RESULT:" + t, flush=True)
            win.close()
            a.quit()
    view.connect("notify::title", on_title)
    GLib.timeout_add_seconds(30, lambda: (print("RESULT:TIMEOUT", flush=True), win.close(), a.quit())[1])
    view.load_uri(f"http://127.0.0.1:{port}/")

app.connect("activate", on_activate)
app.run([])
srv.shutdown()
"""


def x264() -> bool:
    """ffmpeg, with the H.264 encoder the test video is made with."""
    return bool(shutil.which("ffmpeg")) and "libx264" in subprocess.run(
        ["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout


def toolchain() -> bool:
    cc = shlex.split(os.environ.get("CC") or "cc") or ["cc"]
    return bool(shutil.which(cc[0]) and shutil.which("pkg-config")) and subprocess.run(
        ["pkg-config", "--exists", "gstreamer-1.0"], capture_output=True).returncode == 0


@unittest.skipUnless((os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")) and x264(),
                     "needs a graphical display, and ffmpeg with libx264")
@unittest.skipUnless(toolchain(), "needs a C compiler, pkg-config and GStreamer's headers")
class LiveVideoThumbnailReadbackTest(unittest.TestCase):
    def test_video_to_canvas_readback_has_no_oes_error_or_garbage_alpha(self):
        found = gstfix.gstreamer_version()
        if not found or tuple(found[:3]) < gstfix.FIRST_AFFECTED:
            self.skipTest(f"Natter loads the tracer only on GStreamer {gstfix.dotted(gstfix.FIRST_AFFECTED)} and newer")
        with tempfile.TemporaryDirectory(prefix="natter_videosink_") as tmp:
            tmp = Path(tmp)
            build = tmp / "gst"
            build.mkdir()
            flags = subprocess.run(["pkg-config", "--cflags", "--libs", "gstreamer-1.0"], capture_output=True,
                                   text=True, check=True).stdout.split()
            cc = shlex.split(os.environ.get("CC") or "cc") or ["cc"]
            subprocess.run([*cc, "-shared", "-fPIC", "-O2", "-Wall", "-o", str(build / gstfix.PLUGIN), str(SOURCE),
                            *flags], check=True, capture_output=True, timeout=120)
            mp4 = tmp / "solid.mp4"
            subprocess.run([
                "ffmpeg", "-y", "-v", "error",
                "-f", "lavfi", "-i", "color=c=0x2080e0:size=320x240:rate=30:d=1", "-an",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(mp4),
            ], check=True, timeout=60)
            env = {name: os.environ[name] for name in PASSED_ON if name in os.environ}
            env.setdefault("PATH", "/usr/bin:/bin")
            env.update(HOME=str(tmp / "home"), XDG_CACHE_HOME=str(tmp / "cache"), XDG_CONFIG_HOME=str(tmp / "config"),
                       XDG_DATA_HOME=str(tmp / "data"), GTK_A11Y="none", NO_AT_BRIDGE="1", WEBKIT_A11Y_BUS_ADDRESS="",
                       GST_DEBUG="glbasetexture:2,videometa:2,videofilter:2,nattercamfix:4", GST_DEBUG_NO_COLOR="1")
            proc = subprocess.run([sys.executable, "-c", LIVE_PROBE, str(mp4), str(ROOT), str(build)],
                                  env=env, capture_output=True, text=True, timeout=90)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            fix = [line for line in proc.stdout.splitlines() if line.startswith("FIX:")]
            self.assertTrue(fix and json.loads(fix[0][len("FIX:"):])["on"], proc.stdout)
            lines = [line for line in proc.stdout.splitlines() if line.startswith("RESULT:")]
            self.assertTrue(lines, f"No RESULT line.\nstdout={proc.stdout}\nstderr={proc.stderr}")
            self.assertNotEqual(lines[-1], "RESULT:TIMEOUT", proc.stderr)
            data = json.loads(lines[-1][len("RESULT:"):])
            self.assertNotIn("error", data, data)
            self.assertEqual(data["nonOpaque"], 0, data)
            # The solid #2080e0 frame reads back as that blue, not transparent black or static.
            self.assertLess(data["meanR"], 80, data)
            self.assertGreater(data["meanB"], 170, data)
            self.assertNotIn("Cannot map External OES textures", proc.stderr)


if __name__ == "__main__":
    unittest.main()
