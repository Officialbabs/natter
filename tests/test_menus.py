"""Menus inside the window (bridge.js "Menus inside the window"): a menu WhatsApp opens at the
pointer that runs past the window's edge is moved back in, and Natter's log says how a page's
menus went, in sizes only. The live part runs the bridge as it is in a WebKit window of its own,
on a page that opens menus the way WhatsApp does; it's skipped without a display."""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from natter.account import BRIDGE, Account, menu_faults, menu_line, parse_menu, parse_message

ROOT = Path(__file__).resolve().parent.parent
SECTION = BRIDGE[BRIDGE.index("  // ---- Menus inside the window"):BRIDGE.index("  // ---- Downloads")]
PASSED_ON = ("PATH", "PYTHONPATH", "GI_TYPELIB_PATH", "LD_LIBRARY_PATH", "LANG", "WAYLAND_DISPLAY", "DISPLAY",
             "XAUTHORITY", "XDG_RUNTIME_DIR", "GDK_BACKEND")

MOVED = {"type": "menu", "how": "moved", "page": [1280, 760], "at": [300, 560], "added": 1, "away": 0, "skipped": 0,
         "box": [220, 310], "drawn": [300, 560], "shift": [0, -214], "fixed": True, "unsqueezed": False,
         "bounded": False, "scrolls": False, "by": "walk", "token": "t"}
NONE = {"type": "menu", "how": "none", "page": [1280, 760], "at": [300, 560], "added": 2, "away": 2, "skipped": 0,
        "nearest": [-10, 30, 149, 352], "under": [None, None]}
SIZES = "page 1280×760, view 1280×760 at 100%"


class MenuMessageTest(unittest.TestCase):
    def test_accepted(self):
        self.assertEqual(parse_message(MOVED), {"type": "menu", "how": "moved", "page": (1280, 760), "at": (300, 560),
                                                "added": 1, "away": 0, "skipped": 0, "box": (220, 310),
                                                "drawn": (300, 560), "shift": (0, -214), "fixed": True,
                                                "unsqueezed": False, "bounded": False, "scrolls": False,
                                                "by": "walk"})
        self.assertEqual(parse_message(NONE), {"type": "menu", "how": "none", "page": (1280, 760), "at": (300, 560),
                                               "added": 2, "away": 2, "skipped": 0, "nearest": (-10, 30, 149, 352),
                                               "under": (None, None)})
        self.assertIsNone(parse_message({**NONE, "nearest": None})["nearest"])
        drawn = parse_message({**MOVED, "by": "drawn", "reach": [True, 15]})
        self.assertEqual((drawn["by"], drawn["reach"]), ("drawn", (True, 15)))
        self.assertNotIn("reach", parse_message({**MOVED, "reach": [True, 15]}))
        under = parse_message({**NONE, "under": [[150, 388, "absolute", True, False], None]})
        self.assertEqual(under["under"], ((150, 388, "absolute", True, False), None))

    def test_wrong_shapes_are_dropped(self):
        for key, value in (("how", "gone"), ("page", [800]), ("page", [800, -1]), ("page", [800, 1.5]),
                           ("page", [800, True]), ("page", "800x600"), ("at", None), ("at", [0, 30000]),
                           ("added", 100), ("away", 100), ("away", -1), ("away", True), ("skipped", 100),
                           ("skipped", None), ("box", None), ("box", [220, 30000]), ("drawn", [0, "1"]),
                           ("shift", [0, -30000]), ("shift", [0, "1"]), ("fixed", 1), ("unsqueezed", None),
                           ("bounded", 0), ("scrolls", None), ("by", None), ("by", "guess")):
            self.assertIsNone(parse_message({**MOVED, key: value}), (key, value))
        for reach in (None, [True], [1, 15], [True, 100], [True, -1], [True, 1.5], "deep"):
            self.assertIsNone(parse_message({**MOVED, "by": "drawn", "reach": reach}), reach)
        for nearest in ([1, 2, 3], [0, 0, -1, 5], [0, 0, 5, 1.5], "x"):
            self.assertIsNone(parse_message({**NONE, "nearest": nearest}), nearest)
        for under in (None, [], [None], [None, None, None], [[150, 388, "absolute", True], None],
                      [[150, 388, "floating", True, False], None], [[150, -1, "fixed", True, False], None],
                      [[150, 388, "fixed", 1, False], None], [[150, 388, "fixed", True, None], None], "x"):
            self.assertIsNone(parse_message({**NONE, "under": under}), under)
        # Nothing is said of a menu when none was found, so nothing more is needed.
        self.assertIsNotNone(parse_menu({**NONE, "box": "x"}))

    def test_the_log_line(self):
        self.assertEqual(menu_line(parse_message(MOVED), (1280, 760), 1.0),
                         f"a menu ran past the window's bottom edge: moved up 214 px (fixed, 220×310 at 300,560; "
                         f"right-click at 300,560; {SIZES})")
        corner = parse_message({**MOVED, "shift": [-120, -214], "unsqueezed": True, "fixed": False, "away": 1})
        self.assertEqual(menu_line(corner, (1152, 684), 0.9),
                         "a menu ran past the window's bottom and right edges: moved up 214 px and left 120 px, given "
                         "its whole height; 1 other new thing ran past an edge (absolute, 220×310 at 300,560; "
                         "right-click at 300,560; page 1280×760, view 1152×684 at 90%)")
        fits = parse_message({**MOVED, "how": "fits", "shift": [0, 0], "drawn": [300, 300], "scrolls": True})
        self.assertEqual(menu_line(fits, (1280, 760), 1.0),
                         f"a menu opened inside the window, a list in it still scrolls (fixed, 220×310 at 300,300; "
                         f"right-click at 300,560; {SIZES})")
        self.assertEqual(menu_line(parse_message(NONE), (1280, 760), 1.0),
                         "no menu found at the pointer after a right-click at 300,560; the new thing nearest it was "
                         f"149×352 at -10,+30 from it; 2 other new things ran past an edge ({SIZES})")
        rows = parse_message({**NONE, "nearest": None, "away": 0, "skipped": 1})
        self.assertEqual(menu_line(rows, (1280, 760), 1.0),
                         "no menu found at the pointer after a right-click at 300,560; nothing new and positioned "
                         f"appeared; 1 row at the pointer ran past an edge, left alone ({SIZES})")
        nothing = parse_message({**NONE, "nearest": None, "added": 0, "away": 0})
        self.assertEqual(menu_line(nothing, (1280, 760), 1.0),
                         f"no menu found at the pointer after a right-click at 300,560; nothing new appeared ({SIZES})")
        under = parse_message({**NONE, "nearest": None, "away": 0, "under": [[150, 388, "absolute", True, True], None]})
        self.assertEqual(menu_line(under, (1280, 760), 1.0),
                         "no menu found at the pointer after a right-click at 300,560; nothing new and positioned "
                         "appeared; drawn below it 150×388 (absolute, new, in a row), above it nothing menu-sized "
                         f"({SIZES})")
        drawn = parse_message({**MOVED, "by": "drawn", "reach": [True, 15], "unsqueezed": True})
        self.assertEqual(menu_line(drawn, (1280, 760), 1.0),
                         "a menu ran past the window's bottom edge: moved up 214 px, found by what's drawn at the "
                         "pointer, 15 deep in what was added, given its whole height (fixed, 220×310 at 300,560; "
                         f"right-click at 300,560; {SIZES})")
        itself = parse_message({**MOVED, "by": "drawn", "reach": [True, 0]})
        self.assertIn(", found by what's drawn at the pointer, added as it is (fixed,", menu_line(itself, (1280, 760), 1.0))
        shown = parse_message({**MOVED, "how": "fits", "shift": [0, 0], "by": "drawn", "reach": [False, 0]})
        self.assertEqual(menu_line(shown, (1280, 760), 1.0),
                         "a menu opened inside the window, found by what's drawn at the pointer, already in the page "
                         f"(fixed, 220×310 at 300,560; right-click at 300,560; {SIZES})")
        pane = parse_message({**MOVED, "fixed": False, "bounded": True, "shift": [0, -60]})
        self.assertEqual(menu_line(pane, (1280, 760), 1.0),
                         "a menu ran past its pane's bottom edge: moved up 60 px (absolute in a pane, 220×310 at "
                         f"300,560; right-click at 300,560; {SIZES})")

    def test_where_it_broke(self):
        broke = {"type": "menu", "how": "broke", "where": "look", "error": "TypeError", "token": "t"}
        self.assertEqual(parse_message(broke), {"type": "menu", "how": "broke", "where": "look", "error": "TypeError"})
        self.assertEqual(menu_line(parse_message(broke), (1280, 760), 1.0),
                         "the menu keeper broke while looking for a menu (TypeError), so a menu may have been left "
                         "as WhatsApp drew it")
        for key, value in (("where", "elsewhere"), ("where", None), ("error", "Type Error"), ("error", "x" * 41),
                           ("error", "can't read 'foo'"), ("error", 3)):
            self.assertIsNone(parse_message({**broke, key: value}), (key, value))
        self.assertEqual(menu_faults({**broke, "where": "elsewhere", "error": 3}), ["where", "error"])

    def test_what_didnt_make_sense_is_named(self):
        self.assertEqual(menu_faults(MOVED), [])
        self.assertEqual(menu_faults({**MOVED, "drawn": [0, -30000], "scrolls": "yes"}), ["drawn", "scrolls"])
        self.assertEqual(menu_faults({**NONE, "nearest": [0, 0, 0]}), ["nearest"])
        self.assertEqual(menu_faults({**NONE, "under": None}), ["under"])
        self.assertEqual(menu_faults({**MOVED, "by": "drawn"}), ["reach"])
        self.assertEqual(menu_faults({"type": "menu", "how": "gone"}),
                         ["how", "page", "at", "added", "away", "skipped"])
        view = SimpleNamespace(get_width=lambda: 1280, get_height=lambda: 760, get_zoom_level=lambda: 1.0)
        account = SimpleNamespace(name="Personal", _token="t", _trusted=lambda: True, view=view)
        bad = {**MOVED, "drawn": [0, -30000], "secret": "words"}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            Account._on_message(account, None, SimpleNamespace(to_json=lambda _indent: json.dumps(bad)))
        self.assertEqual(out.getvalue(), "natter: Personal: menu: a report from the page didn't make sense (drawn)\n")

    def test_said_with_the_views_size(self):
        view = SimpleNamespace(get_width=lambda: 1280, get_height=lambda: 760, get_zoom_level=lambda: 1.0)
        account = SimpleNamespace(name="Personal", _token="t", _trusted=lambda: True, view=view)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            Account._on_message(account, None, SimpleNamespace(to_json=lambda _indent: json.dumps(MOVED)))
        self.assertEqual(out.getvalue(), "natter: Personal: menu: a menu ran past the window's bottom edge: moved up "
                                         f"214 px (fixed, 220×310 at 300,560; right-click at 300,560; {SIZES})\n")


class MenuBridgeTest(unittest.TestCase):
    """What the bridge's menu keeper may do in WhatsApp's page."""

    def test_only_moves_and_lengthens(self):
        # A menu's own translate and its lists' max-height or height, nothing else of WhatsApp's styles.
        self.assertEqual(sorted(set(re.findall(r"\.style\.(\w+)", SECTION))),
                         ["getPropertyPriority", "getPropertyValue", "setProperty", "translate"])
        self.assertEqual(set(re.findall(r"setProperty\(([^,]+),", SECTION)), {"property"})
        self.assertEqual(re.findall(r"const CUTS = (.*);", SECTION), ['[["max-height", "none"], ["height", "auto"]]'])
        for writes in ("setAttribute", "removeAttribute", "classList", "innerHTML", "textContent", "createElement",
                       "appendChild", "dispatchEvent", "click(", "focus(", "preventDefault", "stopPropagation",
                       "__natter", "fetch("):
            self.assertNotIn(writes, SECTION)

    def test_reads_no_words(self):
        for reads in ("innerText", "textContent", "innerHTML", "aria-label", "getAttribute", "title", "alt"):
            self.assertNotIn(reads, SECTION)

    def test_tells_only_how_menus_went(self):
        self.assertEqual(set(re.findall(r'type: "(\w+)"', SECTION)), {"menu"})
        # Where it broke and the error's kind; never the error's message, which may quote the page.
        self.assertIn('how: "broke", where, error: String((error && error.name) || "Error")', SECTION)
        self.assertNotIn(".message", SECTION)
        self.assertNotIn("stack", SECTION)

    def test_listens_without_getting_in_the_way(self):
        # Seen on the way down, before WhatsApp's own handlers, never stopped or changed: each call
        # (to its own closing parenthesis) ends with `true`.
        for event in ("contextmenu", "pointerdown", "keydown"):
            start = SECTION.index('addEventListener("%s", ' % event)
            depth = 0
            for end in range(start, len(SECTION)):
                depth += {"(": 1, ")": -1}.get(SECTION[end], 0)
                if SECTION[end] == ")" and depth == 0:
                    break
            self.assertTrue(SECTION[start:end + 1].endswith(", true)"), event)


LIVE_PROBE = r"""
import json, sys
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import GLib, Gtk, WebKit

bridge = open(sys.argv[1]).read().replace("__NATTER_TOKEN__", "lab")
page = open(sys.argv[2]).read()
told = []

app = Gtk.Application(application_id=None)
def on_activate(a):
    win = Gtk.ApplicationWindow(application=a, default_width=800, default_height=600, decorated=False)
    content = WebKit.UserContentManager()
    content.add_script(WebKit.UserScript.new(bridge, WebKit.UserContentInjectedFrames.TOP_FRAME,
                                             WebKit.UserScriptInjectionTime.START, None, None))
    content.register_script_message_handler("natter", None)
    content.connect("script-message-received::natter", lambda _c, value: told.append(json.loads(value.to_json(0))))
    view = WebKit.WebView(user_content_manager=content, network_session=WebKit.NetworkSession.new_ephemeral())
    win.set_child(view)
    win.present()
    def tell(page):
        print("RESULT:" + json.dumps({"page": page, "told": told}), flush=True)
        a.quit()
    def on_title(v, _p):
        title = v.get_title()
        if title == "done":  # the results are too long for a title
            v.evaluate_javascript("JSON.stringify(results)", -1, None, None, None,
                                  lambda v, result: tell(json.loads(v.evaluate_javascript_finish(result).to_string())))
        elif title and title.startswith("{"):
            tell(json.loads(title))
    view.connect("notify::title", on_title)
    GLib.timeout_add_seconds(90, lambda: (print("RESULT:TIMEOUT", flush=True), a.quit())[1])
    view.load_html(page, "http://lab.invalid/")
app.connect("activate", on_activate)
app.run([])
"""

# Menus opened the way WhatsApp opens them: on a right-click (or a press on its menu button) the
# page adds a list of items at the pointer, scaling in from that corner; the window is W×H.
LIVE_PAGE = r"""<!doctype html>
<html><head><style>
html, body { margin: 0; height: 100%; overflow: hidden; }
#pane { position: relative; overflow: auto; width: 300px; height: 100%; }
#short { position: absolute; left: 400px; top: 0; width: 360px; height: calc(100% - 100px); overflow: hidden; }
.item { height: 40px; }
</style></head><body><div id="pane"></div><div id="short"></div><div id="layer"></div><script>
const errors = [];
let current = "";  // the scenario running, to say where an error came from
window.addEventListener("error", (event) => errors.push(`${current}: ${event.message}`));
const W = innerWidth, H = innerHeight;
const frames = (n) => new Promise((done) => {
  const step = () => (n-- <= 0 ? done() : requestAnimationFrame(step));
  requestAnimationFrame(step);
});
const wait = (ms) => new Promise((done) => setTimeout(done, ms));
let open = null;  // what the next right-click opens: (x, y) => element
document.addEventListener("contextmenu", (event) => {
  event.preventDefault();
  if (open) open(event.clientX, event.clientY);
});
// squeeze: the list cut short to scroll in the room below the pointer, less this many pixels
// (true: 10), by its max-height or by a height (`by`).
function menu(x, y, { items = 8, fixed = true, parent = document.getElementById("layer"), squeeze = false,
                       transform = "", by = "max-height" } = {}) {
  const element = document.createElement("div");
  element.style.cssText = `position: ${fixed ? "fixed" : "absolute"}; left: ${x}px; top: ${y}px; width: 220px;
    background: #eee; transform-origin: left top; transform: ${transform} scale(0.1); transition: transform 100ms`;
  const list = document.createElement("ul");
  const room = H - y - (squeeze === true ? 10 : squeeze);
  list.style.cssText = "margin: 0; padding: 0;" + (squeeze ? `${by}: ${room}px; overflow-y: auto` : "");
  for (let i = 0; i < items; i++) {
    const item = document.createElement("li");
    item.className = "item";
    list.appendChild(item);
  }
  element.appendChild(list);
  parent.appendChild(element);
  requestAnimationFrame(() => requestAnimationFrame(() => { element.style.transform = `${transform} scale(1)`; }));
  return element;
}
const rightClick = (x, y) => document.body.dispatchEvent(new MouseEvent("contextmenu",
  { bubbles: true, cancelable: true, clientX: x, clientY: y }));
const box = (element) => {
  const { left, top, right, bottom } = element.getBoundingClientRect();
  return [left, top, right, bottom].map(Math.round);
};
const results = { W, H };
async function scenario(name, x, y, opens, after) {
  current = name;
  let made = [];
  open = (cx, cy) => { made = [].concat(opens(cx, cy)); };
  rightClick(x, y);
  open = null;
  if (after) await after(made);
  await wait(1100);  // the transition, and the right-click's time up
  results[name] = { boxes: made.map(box), translate: made.map((element) => element.style.translate),
                    scroll: [document.scrollingElement.scrollTop, document.getElementById("pane").scrollTop] };
  made.forEach((element) => element.remove());
  await frames(2);
}
(async () => {
  await frames(3);
  await scenario("bottom", 300, H - 40, (x, y) => menu(x, y));
  await scenario("fits", 300, 100, (x, y) => menu(x, y));
  await scenario("right", W - 100, 100, (x, y) => menu(x, y));
  await scenario("corner", W - 100, H - 40, (x, y) => menu(x, y));
  await scenario("pane", 40, H - 40, (x, y) => menu(x, y, { fixed: false, parent: document.getElementById("pane") }));
  results.paneScrollable = (() => {
    const pane = document.getElementById("pane");
    const element = menu(100, H - 40, { fixed: false, parent: pane });
    element.style.transition = "none";
    element.style.transform = "none";
    const overflow = pane.scrollHeight > pane.clientHeight;
    element.remove();
    return overflow;  // without the bridge's help, it would have to be scrolled to
  })();
  await scenario("squeezed", 300, H - 100, (x, y) => menu(x, y, { squeeze: true }), async (made) => {
    await frames(4);
    const list = made[0].querySelector("ul");
    results.squeezedScrolls = list.scrollHeight > list.clientHeight + 1;
  });
  await scenario("none", 300, 300, () => {
    const away = document.createElement("div");
    away.style.cssText = `position: absolute; left: 400px; top: ${H - 30}px; width: 300px; height: 72px`;
    document.getElementById("layer").appendChild(away);
    return away;
  });
  await scenario("flipsItself", 300, H - 40, (x, y) => menu(x, y), async (made) => {
    await frames(3);
    made[0].style.top = `${H - 40 - 320}px`;
  });
  await scenario("grows", 300, 300, (x, y) => menu(x, y, { items: 4 }), async (made) => {
    await frames(3);
    const list = made[0].querySelector("ul");
    for (let i = 0; i < 6; i++) {
      const item = document.createElement("li");
      item.className = "item";
      list.appendChild(item);
    }
  });
  await scenario("row", 50, H - 30, () => {
    const row = document.createElement("div");
    row.setAttribute("role", "row");
    row.style.cssText = `position: absolute; left: 0; top: ${H - 50}px; width: 280px; height: 72px`;
    const highlight = document.createElement("div");
    highlight.style.cssText = "position: absolute; inset: 0";
    document.getElementById("layer").appendChild(row);
    row.appendChild(highlight);
    return [highlight, row];
  });
  // WhatsApp's menu button: a press on it opens a menu under it.
  {
    const button = document.createElement("button");
    button.setAttribute("aria-haspopup", "true");
    button.style.cssText = `position: fixed; left: 500px; top: ${H - 30}px; width: 24px; height: 24px`;
    document.body.appendChild(button);
    let made = null;
    button.addEventListener("pointerdown", () => { made = menu(490, H - 4); });
    button.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, button: 0, clientX: 512, clientY: H - 18 }));
    await wait(1100);
    results.opener = { boxes: [box(made)], translate: [made.style.translate] };
    made.remove();
    button.remove();
  }
  // A menu in a layer as big as the window: the menu is moved, not the layer.
  await scenario("backdrop", 300, H - 40, (x, y) => {
    const backdrop = document.createElement("div");
    backdrop.style.cssText = "position: fixed; inset: 0";
    const inside = menu(x, y, { fixed: false, parent: backdrop });  // added with it, in one go
    document.getElementById("layer").appendChild(backdrop);
    return [inside, backdrop];
  });
  // A dialog centred by its transform is drawn inside, though it's laid out past the edges.
  await scenario("centred", W / 2, H / 2, () => {
    const dialog = document.createElement("div");
    dialog.style.cssText = `position: absolute; left: 50%; top: 50%; width: 500px; height: 500px;
      transform: translate(-50%, -50%)`;
    document.getElementById("layer").appendChild(dialog);
    return dialog;
  });
  // The page turns a menu upward with its transform, or places it with one.
  await scenario("flipped", 300, H - 40, (x, y) => menu(x, y, { transform: "translateY(-100%)" }));
  await scenario("placedByTransform", 300, H - 40, (x, y) => menu(0, 0, { transform: `translate(${x}px, ${y}px)` }));
  // The page keeps its menu and moves it to a later right-click.
  await scenario("reused", 300, 100, (x, y) => menu(x, y), async (made) => {
    await wait(300);
    open = (x, y) => { made[0].style.left = `${x}px`; made[0].style.top = `${y}px`; };
    rightClick(300, H - 40);
    open = null;
  });
  // The page puts it away above the window instead of removing it.
  await scenario("parked", 300, H - 40, (x, y) => menu(x, y), async (made) => {
    await wait(300);
    made[0].style.top = "-9999px";
  });
  // A popover of its own height, with a list that scrolls in it: the list stays as it is.
  await scenario("fixedHeight", 300, H - 310, (x, y) => {
    const popover = document.createElement("div");
    popover.style.cssText = `position: fixed; left: ${x}px; top: ${y}px; width: 220px; height: 300px`;
    const list = document.createElement("ul");
    list.style.cssText = "margin: 0; padding: 0; max-height: 100%; overflow-y: auto";
    for (let i = 0; i < 20; i++) {
      const item = document.createElement("li");
      item.className = "item";
      list.appendChild(item);
    }
    popover.appendChild(list);
    document.getElementById("layer").appendChild(popover);
    return popover;
  }, async (made) => {
    await wait(400);
    const list = made[0].querySelector("ul");
    results.fixedHeightList = { maxHeight: list.style.maxHeight, scrolls: list.scrollHeight > list.clientHeight + 1 };
  });
  // A pane that cuts its menus off 100 px above the window's bottom: the menu has to fit in it.
  await scenario("clipped", 450, H - 200,
                 (x, y) => menu(x - 400, y, { items: 4, fixed: false, parent: document.getElementById("short") }));
  // The page moves a menu by the small anchor it's in, for a later right-click.
  await scenario("anchorMoves", 300, 100, (x, y) => {
    const anchor = document.createElement("div");
    anchor.style.cssText = `position: absolute; left: ${x}px; top: ${y}px; width: 0; height: 0`;
    const inside = menu(0, 0, { fixed: false, parent: anchor });
    document.getElementById("layer").appendChild(anchor);
    return [inside, anchor];
  }, async (made) => {
    await wait(300);
    open = (x, y) => { made[1].style.top = `${y}px`; };
    rightClick(300, H - 40);
    open = null;
  });
  // Something taller than the pane it scrolls in is left to be scrolled.
  await scenario("tallContent", 500, 150, (x, y) => {
    const content = document.createElement("div");
    content.style.cssText = `position: absolute; left: ${x - 440}px; top: 100px; width: 200px; height: 2000px`;
    document.getElementById("short").appendChild(content);
    return content;
  });
  // Pointed at below the pane its menu is cut off by: it ends inside the pane.
  await scenario("pointerBelowPane", 450, H - 60, (x, y) => menu(x - 400, H - 130,
                 { items: 4, fixed: false, parent: document.getElementById("short") }));
  // The page sets its list's height itself while the menu is open: that's kept once it closes.
  await scenario("rewritten", 300, H - 100, (x, y) => menu(x, y, { squeeze: true }), async (made) => {
    await frames(4);
    const list = made[0].querySelector("ul");
    list.style.maxHeight = "150px";
    await frames(2);
    made[0].style.display = "none";
    await frames(2);
    results.rewrittenList = list.style.maxHeight;
  });
  // And as it closes the menu, at once.
  await scenario("rewrittenAtOnce", 300, H - 100, (x, y) => menu(x, y, { squeeze: true }), async (made) => {
    await frames(4);
    const list = made[0].querySelector("ul");
    list.style.maxHeight = "150px";
    made[0].style.display = "none";
    await frames(2);
    results.rewrittenAtOnceList = list.style.maxHeight;
  });
  // WhatsApp's way in the room below the pointer: the list cut short to scroll, 60 px above the
  // bottom edge. It gets its whole height, and ends at the pointer.
  await scenario("folded", 300, H - 200, (x, y) => menu(x, y, { squeeze: 60 }), async (made) => {
    await frames(6);
    results.foldedList = made[0].querySelector("ul").style.maxHeight;
  });
  await scenario("foldedByHeight", 300, H - 200, (x, y) => menu(x, y, { squeeze: 60, by: "height" }));
  // Cut short only once it's open (and moved up whole): it gets its whole height again.
  await scenario("foldedLater", 300, H - 200, (x, y) => menu(x, y), async (made) => {
    await frames(6);
    made[0].querySelector("ul").style.cssText += "; max-height: 140px; overflow-y: auto";
  });
  // The first menu of a page comes in all it sits in: a layer, wrappers, and the reactions' bar
  // before it, deeper than one added later.
  await scenario("deepPortal", 400, H - 40, (x, y) => {
    const portal = document.createElement("span");
    let parent = document.createElement("div");
    parent.style.cssText = "position: fixed; inset: 0";
    portal.appendChild(parent);
    for (let i = 0; i < 4; i++) parent = parent.appendChild(document.createElement("div"));
    const bar = parent.appendChild(document.createElement("div"));
    bar.style.cssText = `position: fixed; left: ${x}px; top: ${y - 60}px; width: 245px; height: 44px`;
    for (let i = 0; i < 7; i++) {
      let deep = bar.appendChild(document.createElement("div"));
      for (let j = 0; j < 20; j++) deep = deep.appendChild(document.createElement("span"));
    }
    for (let i = 0; i < 2; i++) parent = parent.appendChild(document.createElement("div"));
    const inside = menu(x, y, { parent });
    document.getElementById("layer").appendChild(portal);  // all in one go
    return [inside, portal];
  });
  // A menu built inside a positioned box away from the pointer.
  await scenario("nested", 500, H - 40, (x, y) => {
    const holder = document.createElement("div");
    holder.style.cssText = "position: absolute; left: 0; top: 0; width: 300px; height: 300px";
    const inside = menu(x, y, { parent: holder });
    document.getElementById("layer").appendChild(holder);
    return [inside, holder];
  });
  // A menu that scrolls itself and is too long for the window even whole: tried a few times, then
  // left as it is, not tried again every frame.
  await scenario("tooLong", 300, 100, (x, y) => {
    const element = document.createElement("div");
    element.style.cssText = `position: fixed; left: ${x}px; top: ${y}px; width: 220px; max-height: 300px;
      overflow-y: auto`;
    for (let i = 0; i < 30; i++) element.appendChild(document.createElement("div")).className = "item";
    let changes = 0;
    new MutationObserver((records) => { changes += records.length; })
      .observe(element, { attributes: true, attributeFilter: ["style"] });
    document.getElementById("layer").appendChild(element);
    element.scrollTop = 100;  // and scrolled down a little: it stays where it was
    setTimeout(() => {
      Object.assign(results, { tooLongChanges: changes, tooLongMaxHeight: element.style.maxHeight,
                               tooLongScroll: element.scrollTop });
    }, 1000);
    return element;
  });
  // Something in the page breaks the keeper: Natter is told where, and the page goes on.
  await scenario("broken", 300, H - 40, (x, y) => {
    const element = menu(x, y);
    Object.defineProperty(element, "offsetWidth", { configurable: true, get() { throw new TypeError("lab"); } });
    setTimeout(() => delete element.offsetWidth, 300);
    return element;
  });
  // (And the keeper goes on working after it broke.) Lengthened, then grown past the window: its
  // list gets its own height back, to scroll in it.
  await scenario("lengthenedGrows", 300, H - 200, (x, y) => menu(x, y, { squeeze: 60 }), async (made) => {
    await frames(6);
    const list = made[0].querySelector("ul");
    for (let i = 0; i < 12; i++) list.appendChild(document.createElement("li")).className = "item";
    await frames(6);
    results.grownList = list.style.maxHeight;
  });
  // Lengthened, then cut short again by the page, and again: lengthened again each time.
  await scenario("recut", 300, H - 200, (x, y) => menu(x, y, { squeeze: 60 }), async (made) => {
    const list = made[0].querySelector("ul");
    for (let i = 0; i < 2; i++) {
      await frames(6);
      list.style.maxHeight = "140px";
    }
    await frames(6);
    results.recutList = list.style.maxHeight;
  });
  // Lengthened by its max-height, then cut short by a height: lengthened by that too.
  await scenario("recutOtherwise", 300, H - 200, (x, y) => menu(x, y, { squeeze: 60 }), async (made) => {
    const list = made[0].querySelector("ul");
    await frames(6);
    list.style.height = "140px";
    await frames(6);
    results.recutOtherwiseList = [list.style.maxHeight, list.style.height];
  });
  // A page that cuts the list short again each time the menu changes size: it has its way after a
  // few goes, not a fight every frame.
  await scenario("fights", 300, H - 200, (x, y) => {
    const element = menu(x, y, { squeeze: 60 });
    const list = element.querySelector("ul");
    results.fightCuts = 0;
    new ResizeObserver(() => requestAnimationFrame(() => {  // as it renders: a frame later
      if (list.style.maxHeight === "140px") return;
      results.fightCuts++;
      list.style.maxHeight = "140px";
    })).observe(element);
    setTimeout(() => { results.fightList = list.style.maxHeight; }, 1000);
    return element;
  });
  // A lot added before the menu, more than is looked at in a frame: the menu is still found.
  await scenario("starved", 300, H - 40, (x, y) => {
    const lots = [];
    for (let i = 0; i < 5; i++) {
      const big = lots[lots.push(document.createElement("div")) - 1];
      big.style.cssText = "height: 0; overflow: hidden";
      for (let j = 0; j < 20; j++) {
        const row = big.appendChild(document.createElement("div"));
        for (let k = 0; k < 20; k++) row.appendChild(document.createElement("span"));
      }
      document.getElementById("layer").appendChild(big);
    }
    return [menu(x, y), ...lots];
  });
  // A menu deeper in what the page adds than is looked through: found by what's drawn there.
  await scenario("deep", 300, H - 40, (x, y) => {
    const root = document.createElement("div");
    let inner = root;
    for (let i = 1; i < 15; i++) inner = inner.appendChild(document.createElement("div"));
    const made = menu(x, y, { parent: inner });
    document.getElementById("layer").appendChild(root);  // all at once, the menu 15 deep
    return made;
  });
  // A menu the page had all along and shows again, placed at the pointer: nothing's added.
  const kept = menu(0, 0);
  kept.style.display = "none";
  await frames(4);
  await scenario("shownAgain", 300, H - 40, (x, y) => {
    Object.assign(kept.style, { left: `${x}px`, top: `${y}px`, display: "" });
    return kept;
  });
  // A menu the page opens on the right button's press, before the right-click itself.
  current = "onPress";
  {
    const [x, y] = [300, H - 40];
    let made = null;
    const press = (event) => { if (event.button === 2) made = menu(event.clientX, event.clientY); };
    document.addEventListener("mousedown", press);
    document.body.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, button: 2, clientX: x, clientY: y }));
    document.body.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 2, clientX: x, clientY: y }));
    document.removeEventListener("mousedown", press);
    await wait(30);  // the press's own task over, as a real one's is
    rightClick(x, y);
    await wait(1100);
    results.onPress = { boxes: [box(made)], translate: [made.style.translate] };
    made.remove();
    await frames(2);
  }
  // Shown over the pointer, but with no edge at it: a dialog, say, not a menu. Left as it is.
  const dialog = menu(0, 0, { items: 12, squeeze: true });
  Object.assign(dialog.style, { left: "200px", top: "60px", width: "400px", display: "none" });
  dialog.querySelector("ul").style.maxHeight = "200px";
  await frames(4);
  await scenario("dialogOver", 400, 160, () => {
    dialog.style.display = "";
    return dialog;
  });
  // In a row of a chat, shown at the pointer: left alone.
  const row = document.createElement("div");
  row.setAttribute("role", "row");
  row.style.cssText = `position: fixed; left: 0; top: ${H - 120}px; width: ${W}px; height: 100px`;
  const inRow = row.appendChild(document.createElement("div"));
  inRow.style.cssText = "position: absolute; left: 300px; top: 80px; width: 200px; height: 100px; display: none";
  document.body.appendChild(row);
  await frames(4);
  await scenario("shownInRow", 300, H - 40, () => {
    inRow.style.display = "";
    return inRow;
  });
  row.remove();
  // Shown again inside a layer of its own as big as a pane: the menu is found, not the layer.
  const overlay = document.createElement("div");
  overlay.style.cssText = `position: absolute; left: 250px; top: 0; width: ${W - 300}px; height: ${H}px;
    pointer-events: none`;  // as WhatsApp's own layers: what's under them is what's under the pointer
  const inOverlay = menu(0, 0, { parent: overlay });
  Object.assign(inOverlay.style, { display: "none", pointerEvents: "auto" });
  document.body.appendChild(overlay);
  await frames(4);
  await scenario("inOverlay", 300, H - 40, (x, y) => {
    Object.assign(inOverlay.style, { left: `${x}px`, top: `${y}px`, display: "" });
    return inOverlay;
  });
  overlay.remove();
  results.errors = errors;
  document.title = "done";
})().catch((error) => { document.title = JSON.stringify({ error: String(error), errors }); });
</script></body></html>
"""


# More of them, on a page of its own: menus found by what's drawn at the pointer.
LIVE_PAGE_MORE = LIVE_PAGE[:LIVE_PAGE.index("(async () => {")] + r"""
const kept = (x, y, options) => {  // a menu the page has all along, hidden until shown at (x, y)
  const element = menu(x, y, options);
  Object.assign(element.style, { display: "none", transition: "none" });
  return element;
};
const show = (element, x, y) => Object.assign(element.style, { left: `${x}px`, top: `${y}px`, display: "" });
const press = (x, y) => {
  document.body.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, button: 2, clientX: x, clientY: y }));
  document.body.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 2, clientX: x, clientY: y }));
};
const done = async (name, elements) => {
  results[name] = { boxes: elements.map(box), translate: elements.map((element) => element.style.translate) };
  elements.forEach((element) => element.remove());
  await frames(2);
};
(async () => {
  await frames(3);
  // Found by what's drawn for one right-click, then moved by the page to the next one's pointer.
  current = "handedOver";
  {
    const element = kept(0, 0);
    await frames(4);
    open = () => show(element, 300, H - 40);
    rightClick(300, H - 40);
    await wait(1100);
    results.handedOverFirst = box(element);
    open = () => show(element, 400, H - 60);
    rightClick(400, H - 60);
    open = null;
    await wait(1100);
    await done("handedOver", [element]);
  }
  // Right-clicked, the menu put away, and right-clicked there again straight away: the second
  // one's menu, shown again, is looked for too.
  current = "again";
  {
    const first = kept(0, 0), second = kept(0, 0);
    await frames(4);
    press(300, H - 40);
    await wait(30);
    open = () => show(first, 300, H - 40);
    rightClick(300, H - 40);
    await wait(300);
    first.style.display = "none";
    press(300, H - 40);
    await wait(30);
    open = () => show(second, 300, H - 40);
    rightClick(300, H - 40);
    open = null;
    await wait(1100);
    await done("again", [second, first]);
  }
  // Its items drawn in SVG, under every spot beside the pointer it covers.
  current = "svgIcon";
  {
    const element = kept(0, 0);
    element.querySelectorAll("li").forEach((item) => {
      item.style.listStyle = "none";  // no bullet's line pushing the drawing down
      item.innerHTML = '<svg style="display: block; width: 100%; height: 40px"><rect width="100%" height="100%"/></svg>';
    });
    show(element, 300, H - 40);
    element.style.visibility = "hidden";  // laid out (as SVG is hit only once it is), not yet seen
    await frames(4);
    open = () => { element.style.visibility = ""; };
    rightClick(300, H - 40);
    open = null;
    await wait(1100);
    await done("svgIcon", [element]);
  }
  // Shown a little away from the pointer, not touching it.
  current = "offset";
  {
    const element = kept(0, 0);
    await frames(4);
    open = () => show(element, 320, H - 20);
    rightClick(300, H - 40);
    open = null;
    await wait(1100);
    await done("offset", [element]);
  }
  // What was under the pointer drawn again by the page as it shows its menu.
  current = "redrawnUnder";
  {
    const list = document.createElement("div");
    list.style.cssText = `position: absolute; left: 200px; top: ${H - 120}px; width: 400px; height: 120px`;
    const bubble = () => {
      const element = document.createElement("div");
      element.style.cssText = "margin: 20px 0 0 60px; width: 200px; height: 100px; background: #cde";
      return element;
    };
    list.appendChild(bubble());
    document.body.insertBefore(list, document.getElementById("layer"));  // under the menus
    const element = kept(0, 0);
    await frames(4);
    open = () => {
      list.replaceChildren(bubble());
      show(element, 300, H - 40);
    };
    rightClick(300, H - 40);
    open = null;
    await wait(1100);
    await done("redrawnUnder", [element]);
    list.remove();
  }
  // Held from one right-click, hidden and shown again for the next by what it's in, which isn't
  // watched: nothing of its own changes, so it's found again by what's drawn there.
  current = "heldShownAgain";
  {
    const holder = document.createElement("div");
    holder.style.cssText = "position: fixed; left: 0; top: 0; width: 0; height: 0; transform: translate(0, 0)";
    document.body.appendChild(holder);
    await frames(2);
    let element = null;
    open = (x, y) => { element = menu(x, y, { parent: holder }); };
    rightClick(300, H - 40);
    await wait(1100);
    results.heldShownAgainFirst = box(element);
    holder.style.visibility = "hidden";
    await frames(2);
    open = () => Object.assign(holder.style, { visibility: "", transform: `translate(100px, ${200 - (H - 40)}px)` });
    rightClick(400, 200);
    open = null;
    await wait(1100);
    await done("heldShownAgain", [element]);
    holder.remove();
  }
  // Shown at the pointer with rows of a list in it: a pane, not a menu. Left as it is.
  current = "rowsInside";
  {
    const element = kept(0, 0);
    element.style.paddingTop = "40px";  // the spots beside the pointer on it, not on its rows
    element.querySelectorAll("li").forEach((item) => item.setAttribute("role", "row"));
    await frames(4);
    open = () => show(element, 300, H - 40);
    rightClick(300, H - 40);
    open = null;
    await wait(1100);
    await done("rowsInside", [element]);
  }
  // In a pane placed by itself, over what was right-clicked in it: the menu is found, not the pane.
  current = "inPane";
  {
    const pane = document.createElement("div");
    pane.style.cssText = `position: absolute; left: 250px; top: 0; width: ${W - 300}px; height: ${H}px`;
    const bubble = document.createElement("div");
    bubble.style.cssText = `margin-top: ${H - 100}px; height: 100px; background: #cde`;
    pane.appendChild(bubble);
    document.body.insertBefore(pane, document.getElementById("layer"));
    const element = kept(0, 0, { parent: pane });
    await frames(4);
    open = () => show(element, 300, H - 20);
    rightClick(300, H - 20);
    open = null;
    await wait(1100);
    results.paneMoved = pane.style.translate;
    await done("inPane", [element]);
    pane.remove();
  }
  // The right button pressed twice, the first opening nothing: the menu shown a while after the
  // second is that one's.
  current = "pressedTwice";
  {
    const element = kept(0, 0);
    await frames(4);
    press(300, H - 40);
    await wait(500);
    press(300, H - 40);
    await wait(600);
    show(element, 300, H - 40);
    await wait(1100);
    await done("pressedTwice", [element]);
  }
  results.errors = errors;
  document.title = "done";
})().catch((error) => { document.title = JSON.stringify({ error: String(error), errors }); });
</script></body></html>
"""


def run_live(page: str) -> tuple[dict, list]:
    """The lab page's results and what Natter was told, from the bridge as it is (BRIDGE) in a
    WebKit window of its own."""
    with tempfile.TemporaryDirectory(prefix="natter_menus_") as tmp:
        tmp = Path(tmp)
        (tmp / "bridge.js").write_text(BRIDGE)
        (tmp / "page.html").write_text(page)
        env = {name: os.environ[name] for name in PASSED_ON if name in os.environ}
        env.setdefault("PATH", "/usr/bin:/bin")
        env.update(HOME=str(tmp / "home"), XDG_CACHE_HOME=str(tmp / "cache"), XDG_CONFIG_HOME=str(tmp / "config"),
                   XDG_DATA_HOME=str(tmp / "data"), GTK_A11Y="none", NO_AT_BRIDGE="1", WEBKIT_A11Y_BUS_ADDRESS="",
                   GSETTINGS_BACKEND="memory")
        proc = subprocess.run([sys.executable, "-c", LIVE_PROBE, str(tmp / "bridge.js"), str(tmp / "page.html")],
                              env=env, capture_output=True, text=True, timeout=150)
    lines = [line for line in proc.stdout.splitlines() if line.startswith("RESULT:")]
    assert lines and lines[-1] != "RESULT:TIMEOUT", f"stdout={proc.stdout}\nstderr={proc.stderr}"
    found = json.loads(lines[-1][len("RESULT:"):])
    assert "error" not in found["page"], found["page"]
    return found["page"], [message for message in found["told"] if message["type"] == "menu"]


@unittest.skipUnless(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"), "needs a graphical display")
class LiveDrawnMenuTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page, cls.told = run_live(LIVE_PAGE_MORE)

    def setUp(self):
        self.W, self.H = self.page["W"], self.page["H"]

    def test_no_errors(self):
        self.assertEqual(self.page["errors"], [])

    def test_a_menu_handed_over_to_the_next_right_click_is_told_of(self):
        self.assertEqual(self.page["handedOverFirst"], [300, self.H - 40 - 320, 520, self.H - 40])
        self.assertEqual(self.page["handedOver"]["boxes"], [[400, self.H - 60 - 320, 620, self.H - 60]])
        self.assertEqual([self.told[1][key] for key in ("how", "at", "by", "reach")],
                         ["moved", [400, self.H - 60], "drawn", [False, 0]])

    def test_a_second_right_click_straight_after_is_looked_at_too(self):
        self.assertEqual(self.page["again"]["boxes"][0], [300, self.H - 40 - 320, 520, self.H - 40])
        self.assertEqual([self.told[2][key] for key in ("how", "by")], ["moved", "drawn"])

    def test_found_through_an_icon_drawn_in_svg(self):
        self.assertEqual(self.page["svgIcon"]["boxes"], [[300, self.H - 40 - 320, 520, self.H - 40]])

    def test_a_menu_shown_a_little_away_from_the_pointer(self):
        self.assertEqual(self.page["offset"]["boxes"], [[320, self.H - 40 - 320, 540, self.H - 40]])

    def test_a_menu_over_what_the_page_drew_again(self):
        self.assertEqual(self.page["redrawnUnder"]["boxes"], [[300, self.H - 40 - 320, 520, self.H - 40]])

    def test_a_held_menu_shown_again_by_what_its_in(self):
        self.assertEqual(self.page["heldShownAgainFirst"], [300, self.H - 40 - 320, 520, self.H - 40])
        self.assertEqual(self.page["heldShownAgain"]["boxes"], [[400, 200, 620, 520]])
        self.assertEqual(self.page["heldShownAgain"]["translate"], [""])
        self.assertEqual([self.told[7][key] for key in ("how", "by", "reach")], ["fits", "drawn", [False, 0]])

    def test_something_with_rows_in_it_is_left_alone(self):
        self.assertEqual(self.page["rowsInside"]["boxes"], [[300, self.H - 40, 520, self.H + 320]])
        self.assertEqual(self.page["rowsInside"]["translate"], [""])

    def test_a_menu_in_a_pane_placed_by_itself_not_the_pane(self):
        self.assertEqual(self.page["inPane"]["boxes"], [[300, self.H - 20 - 320, 520, self.H - 20]])
        self.assertEqual(self.page["paneMoved"], "")

    def test_a_second_press_soon_after_one_that_opened_nothing(self):
        self.assertEqual(self.page["pressedTwice"]["boxes"], [[300, self.H - 40 - 320, 520, self.H - 40]])

    def test_natter_is_told_how_each_went(self):
        # The first of the two right-clicks straight after each other isn't told of: it was cut short,
        # nor the first of the two presses.
        self.assertEqual([message["how"] for message in self.told], ["moved"] * 7 + ["fits", "none"] + ["moved"] * 2)
        self.assertEqual([message.get("by") for message in self.told],
                         ["drawn"] * 6 + ["walk", "drawn", None] + ["drawn"] * 2)
        for message in self.told:
            self.assertIsNotNone(parse_message(message), message)


@unittest.skipUnless(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"), "needs a graphical display")
class LiveMenuTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page, cls.told = run_live(LIVE_PAGE)

    def setUp(self):
        self.W, self.H = self.page["W"], self.page["H"]

    def test_no_errors(self):
        self.assertEqual(self.page["errors"], [])

    def test_a_menu_past_the_bottom_ends_at_the_pointer(self):
        found = self.page["bottom"]
        self.assertEqual(found["boxes"], [[300, self.H - 40 - 320, 520, self.H - 40]])
        self.assertEqual(found["translate"], ["0px -320px"])
        self.assertEqual(found["scroll"], [0, 0])

    def test_a_menu_inside_is_left_alone(self):
        self.assertEqual(self.page["fits"]["boxes"], [[300, 100, 520, 420]])
        self.assertEqual(self.page["fits"]["translate"], [""])

    def test_past_the_right_edge_it_ends_left_of_the_pointer(self):
        self.assertEqual(self.page["right"]["boxes"], [[self.W - 100 - 220, 100, self.W - 100, 420]])

    def test_in_a_corner_both(self):
        self.assertEqual(self.page["corner"]["boxes"], [[self.W - 320, self.H - 360, self.W - 100, self.H - 40]])

    def test_in_a_pane_that_scrolls_nothing_has_to_be_scrolled(self):
        self.assertTrue(self.page["paneScrollable"])  # what it would be without
        self.assertEqual(self.page["pane"]["boxes"], [[40, self.H - 360, 260, self.H - 40]])
        self.assertEqual(self.page["pane"]["scroll"], [0, 0])

    def test_a_squeezed_menu_gets_its_whole_height(self):
        self.assertFalse(self.page["squeezedScrolls"])
        self.assertEqual(self.page["squeezed"]["boxes"], [[300, self.H - 100 - 320, 520, self.H - 100]])

    def test_something_away_from_the_pointer_is_left_alone(self):
        self.assertEqual(self.page["none"]["boxes"], [[400, self.H - 30, 700, self.H + 42]])
        self.assertEqual(self.page["none"]["translate"], [""])

    def test_once_the_page_turns_it_itself_it_goes_back(self):
        self.assertEqual(self.page["flipsItself"]["boxes"], [[300, self.H - 360, 520, self.H - 40]])
        self.assertEqual(self.page["flipsItself"]["translate"], [""])

    def test_a_menu_that_grows_past_the_edge_is_moved_as_far_as_fits(self):
        # 400 high from 300: it can't end at the pointer, so it ends just inside the bottom edge.
        self.assertEqual(self.page["grows"]["boxes"], [[300, self.H - 8 - 400, 520, self.H - 8]])

    def test_a_highlight_filling_its_row_is_left_alone(self):
        self.assertEqual(self.page["row"]["boxes"], [[0, self.H - 50, 280, self.H + 22]] * 2)
        self.assertEqual(self.page["row"]["translate"], ["", ""])

    def test_a_menu_button_near_the_bottom(self):
        self.assertEqual(self.page["opener"]["boxes"], [[490, self.H - 18 - 320, 710, self.H - 18]])

    def test_a_menu_in_a_layer_as_big_as_the_window(self):
        self.assertEqual(self.page["backdrop"]["boxes"],
                         [[300, self.H - 360, 520, self.H - 40], [0, 0, self.W, self.H]])
        self.assertEqual(self.page["backdrop"]["translate"], ["0px -320px", ""])

    def test_a_dialog_centred_by_its_transform_is_left_alone(self):
        x, y = self.W // 2, self.H // 2
        self.assertEqual(self.page["centred"]["boxes"], [[x - 250, y - 250, x + 250, y + 250]])
        self.assertEqual(self.page["centred"]["translate"], [""])

    def test_a_menu_the_page_turns_upward_by_its_transform_is_left_alone(self):
        self.assertEqual(self.page["flipped"]["boxes"], [[300, self.H - 360, 520, self.H - 40]])
        self.assertEqual(self.page["flipped"]["translate"], [""])

    def test_a_menu_the_page_places_by_its_transform(self):
        self.assertEqual(self.page["placedByTransform"]["boxes"], [[300, self.H - 360, 520, self.H - 40]])
        self.assertEqual(self.page["placedByTransform"]["translate"], ["0px -320px"])

    def test_a_menu_kept_for_a_later_right_click_ends_at_the_new_pointer(self):
        self.assertEqual(self.page["reused"]["boxes"], [[300, self.H - 360, 520, self.H - 40]])

    def test_a_menu_put_away_outside_the_window_stays_there(self):
        self.assertEqual(self.page["parked"]["boxes"], [[300, -9999, 520, -9999 + 320]])
        self.assertEqual(self.page["parked"]["translate"], [""])

    def test_a_list_scrolling_in_a_popover_of_its_own_height_stays_as_it_is(self):
        self.assertEqual(self.page["fixedHeightList"], {"maxHeight": "100%", "scrolls": True})
        self.assertEqual(self.page["fixedHeight"]["boxes"], [[300, self.H - 310, 520, self.H - 10]])
        self.assertEqual(self.page["fixedHeight"]["translate"], [""])

    def test_a_menu_a_pane_cuts_off_short_of_the_window_fits_in_the_pane(self):
        # Inside the window, but 60 px past the pane's bottom: it ends at the pointer instead.
        self.assertEqual(self.page["clipped"]["boxes"], [[450, self.H - 360, 670, self.H - 200]])
        self.assertEqual(self.page["clipped"]["translate"], ["0px -160px"])

    def test_a_menu_the_page_moves_by_its_anchor(self):
        self.assertEqual(self.page["anchorMoves"]["boxes"][0], [300, self.H - 360, 520, self.H - 40])
        self.assertEqual(self.page["anchorMoves"]["translate"], ["0px -320px", ""])

    def test_content_taller_than_its_pane_is_left_to_scroll(self):
        self.assertEqual(self.page["tallContent"]["boxes"], [[460, 100, 660, 2100]])
        self.assertEqual(self.page["tallContent"]["translate"], [""])

    def test_pointed_at_below_its_pane_it_ends_inside_the_pane(self):
        bottom = self.H - 100 - 8
        self.assertEqual(self.page["pointerBelowPane"]["boxes"], [[450, bottom - 160, 670, bottom]])

    def test_a_list_height_the_page_sets_while_open_is_kept(self):
        self.assertEqual(self.page["rewrittenList"], "150px")
        self.assertEqual(self.page["rewrittenAtOnceList"], "150px")

    def test_a_menu_cut_short_short_of_the_edge_gets_its_whole_height(self):
        self.assertEqual(self.page["folded"]["boxes"], [[300, self.H - 200 - 320, 520, self.H - 200]])
        self.assertEqual(self.page["folded"]["translate"], ["0px -320px"])
        self.assertEqual(self.page["foldedList"], "none")
        self.assertEqual(self.page["foldedByHeight"]["boxes"], [[300, self.H - 200 - 320, 520, self.H - 200]])

    def test_a_menu_cut_short_once_open_gets_its_whole_height_again(self):
        self.assertEqual(self.page["foldedLater"]["boxes"], [[300, self.H - 200 - 320, 520, self.H - 200]])
        self.assertEqual(self.page["foldedLater"]["translate"], ["0px -320px"])

    def test_the_first_menu_deep_in_all_it_came_in(self):
        self.assertEqual(self.page["deepPortal"]["boxes"][0], [400, self.H - 360, 620, self.H - 40])
        self.assertEqual(self.page["deepPortal"]["translate"], ["0px -320px", ""])

    def test_a_menu_inside_a_positioned_box_away_from_the_pointer(self):
        self.assertEqual(self.page["nested"]["boxes"], [[500, self.H - 360, 720, self.H - 40], [0, 0, 300, 300]])
        self.assertEqual(self.page["nested"]["translate"], ["0px -320px", ""])

    def test_a_menu_too_long_even_whole_is_left_to_scroll(self):
        self.assertEqual(self.page["tooLong"]["boxes"], [[300, 100, 520, 400]])
        self.assertEqual(self.page["tooLongMaxHeight"], "300px")
        self.assertLess(self.page["tooLongChanges"], 10)  # a try is two changes: lengthened, put back
        self.assertEqual(self.page["tooLongScroll"], 100)

    def test_a_menu_that_grows_past_the_window_once_lengthened_scrolls_again(self):
        self.assertEqual(self.page["grownList"], "140px")
        top, bottom = self.page["lengthenedGrows"]["boxes"][0][1], self.page["lengthenedGrows"]["boxes"][0][3]
        self.assertEqual((top, bottom), (self.H - 200, self.H - 60))
        self.assertEqual(self.page["lengthenedGrows"]["translate"], [""])

    def test_a_list_cut_short_again_is_lengthened_again(self):
        self.assertEqual(self.page["recutList"], "none")
        self.assertEqual(self.page["recut"]["boxes"], [[300, self.H - 200 - 320, 520, self.H - 200]])

    def test_a_list_cut_short_again_otherwise_is_lengthened_that_way_too(self):
        self.assertEqual(self.page["recutOtherwiseList"], ["none", "auto"])
        self.assertEqual(self.page["recutOtherwise"]["boxes"], [[300, self.H - 200 - 320, 520, self.H - 200]])

    def test_a_page_that_keeps_cutting_a_list_short_has_its_way(self):
        self.assertEqual(self.page["fightList"], "140px")
        self.assertEqual(self.page["fightCuts"], 3)  # lengthened three times, then left
        self.assertEqual(self.page["fights"]["boxes"], [[300, self.H - 200, 520, self.H - 60]])

    def test_a_menu_after_more_than_is_looked_at_in_a_frame(self):
        self.assertEqual(self.page["starved"]["boxes"][0], [300, self.H - 360, 520, self.H - 40])
        self.assertEqual(self.page["starved"]["translate"][0], "0px -320px")

    def test_a_menu_deeper_than_is_looked_through_is_found_where_its_drawn(self):
        found = self.page["deep"]
        self.assertEqual(found["boxes"], [[300, self.H - 40 - 320, 520, self.H - 40]])
        self.assertEqual(found["translate"], ["0px -320px"])

    def test_a_menu_shown_again_without_being_added(self):
        found = self.page["shownAgain"]
        self.assertEqual(found["boxes"], [[300, self.H - 40 - 320, 520, self.H - 40]])
        self.assertEqual(found["translate"], ["0px -320px"])

    def test_a_menu_opened_on_the_right_buttons_press(self):
        found = self.page["onPress"]
        self.assertEqual(found["boxes"], [[300, self.H - 40 - 320, 520, self.H - 40]])
        self.assertEqual(found["translate"], ["0px -320px"])

    def test_a_dialog_over_the_pointer_is_left_alone(self):
        found = self.page["dialogOver"]
        self.assertEqual(found["boxes"], [[200, 60, 600, 260]])  # its list still cut short
        self.assertEqual(found["translate"], [""])

    def test_something_shown_in_a_row_is_left_alone(self):
        found = self.page["shownInRow"]
        self.assertEqual(found["boxes"], [[300, self.H - 40, 500, self.H + 60]])
        self.assertEqual(found["translate"], [""])

    def test_a_menu_in_a_layer_as_big_as_a_pane_not_the_layer(self):
        found = self.page["inOverlay"]
        self.assertEqual(found["boxes"], [[300, self.H - 40 - 320, 520, self.H - 40]])
        self.assertEqual(found["translate"], ["0px -320px"])

    def test_when_it_breaks_natter_is_told_and_the_page_goes_on(self):
        self.assertEqual(self.page["broken"]["translate"], [""])
        broke = [message for message in self.told if message["how"] == "broke"]
        self.assertEqual(broke, [{"type": "menu", "how": "broke", "where": "look", "error": "TypeError",
                                  "token": "lab"}])

    def test_natter_is_told_how_each_right_click_went(self):
        W, H = self.W, self.H
        # One for each right-click whose time ran out (a second right-click soon after cuts the
        # first one's short), 40 at most (the page's last isn't told of), and where it broke once.
        self.assertEqual(len(self.told), 41)
        self.assertEqual(self.told[0], {
            "type": "menu", "how": "moved", "page": [W, H], "at": [300, H - 40], "added": 1, "away": 0, "skipped": 0,
            "fixed": True, "box": [220, 320], "drawn": [300, H - 40], "shift": [0, -320], "unsqueezed": False,
            "bounded": False, "scrolls": False, "by": "walk", "token": "lab"})
        self.assertEqual(self.told[1], {
            "type": "menu", "how": "fits", "page": [W, H], "at": [300, 100], "added": 1, "away": 0, "skipped": 0,
            "fixed": True, "box": [220, 320], "drawn": [300, 100], "shift": [0, 0], "unsqueezed": False,
            "bounded": False, "scrolls": False, "by": "walk", "token": "lab"})
        self.assertEqual(self.told[6], {  # something away from the pointer
            "type": "menu", "how": "none", "page": [W, H], "at": [300, 300], "added": 1, "away": 1, "skipped": 0,
            "nearest": [100, H - 330, 300, 72], "under": [None, None], "token": "lab"})
        self.assertEqual((self.told[9]["how"], self.told[9]["skipped"]), ("none", 2))  # a row and its highlight
        self.assertEqual((self.told[17]["how"], self.told[17]["scrolls"]), ("fits", True))  # a popover's own list
        self.assertEqual(self.told[24], {  # cut short to scroll, short of the edge
            "type": "menu", "how": "moved", "page": [W, H], "at": [300, H - 200], "added": 1, "away": 0,
            "skipped": 0, "fixed": True, "box": [220, 320], "drawn": [300, H - 200], "shift": [0, -320],
            "unsqueezed": True, "bounded": False, "scrolls": False, "by": "walk", "token": "lab"})
        self.assertEqual([self.told[27][key] for key in ("how", "added", "by")], ["moved", 1, "walk"])  # deep in all it came in
        self.assertEqual([self.told[28][key] for key in ("how", "by")], ["moved", "walk"])  # inside a positioned box
        self.assertEqual((self.told[29]["how"], self.told[29]["scrolls"]), ("fits", True))  # too long even whole
        self.assertEqual(self.told[30]["how"], "broke")
        self.assertEqual((self.told[31]["how"], self.told[31]["away"]), ("none", 1))  # the menu it broke on
        # Found by what's drawn at the pointer: deeper than is looked through, and shown again.
        self.assertEqual([self.told[37][key] for key in ("how", "by", "reach")], ["moved", "drawn", [True, 15]])
        self.assertEqual([self.told[38][key] for key in ("how", "added", "by", "reach")],
                         ["moved", 0, "drawn", [False, 0]])
        self.assertEqual([self.told[39][key] for key in ("how", "added", "by")], ["moved", 1, "walk"])  # on the press
        self.assertEqual(self.told[40]["how"], "none")  # a dialog over the pointer: what's under it said
        self.assertEqual(self.told[40]["under"], [[400, 200, "static", False, False]] * 2)
        for message in self.told:
            self.assertIsNotNone(parse_message(message), message)


if __name__ == "__main__":
    unittest.main()
