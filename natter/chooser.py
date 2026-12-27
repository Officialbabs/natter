"""Files picked through the desktop's FileChooser portal, asked directly.

GTK's own choosers (Gtk.FileDialog, and GtkFileChooserNative, which WebKit's default
run-file-chooser uses) build a hidden GtkFileChooserWidget even when the portal then shows the
picker. Its places sidebar asks GIO for the computer's drives (g_volume_monitor_get), which waits
on gvfs's volume monitors over D-Bus and starts them when they aren't running yet: the first time
in a session, the udisks2 one took 20 to 65 s on a test machine, and GLib waits up to 25 s for it
on the main loop. The window froze before the picker came up. Asked directly, the portal shows the
picker at once, and nothing in Natter asks for the drives.

open_files() asks; `done(paths)` gets the chosen files' paths ([] when the person picked nothing)
or None when the portal couldn't be asked, for the caller to fall back on GTK's chooser.
"""

from __future__ import annotations

import re
import uuid
from typing import Callable, Optional

import gi
from gi.repository import Gio, GLib

from .system import PORTAL, PORTAL_PATH

# Loaded before any window is: a surface PyGObject wraps before its backend's module is loaded
# lacks the backend's methods (export_handle) for good.
try:
    gi.require_version("GdkWayland", "4.0")
    from gi.repository import GdkWayland
except (ImportError, ValueError):
    GdkWayland = None
try:
    gi.require_version("GdkX11", "4.0")
    from gi.repository import GdkX11
except (ImportError, ValueError):
    GdkX11 = None

FILE_CHOOSER = "org.freedesktop.portal.FileChooser"
REQUEST = "org.freedesktop.portal.Request"
EXPORT_WAIT_MS = 500  # how long the window's handle may take before the picker is asked without it
MIME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]*/(\*|[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]*)$")


def mime_filter(types: Optional[list[str]]) -> Optional[tuple[str, list[tuple[int, str]]]]:
    """The portal's filter for a file input's accepted MIME types (WebKit gives only those, never
    its extensions): a name and (1, type) rules. None for no usable type: then nothing is filtered,
    as the portal turns a filter without rules down, and the whole question with it."""
    kinds = list(dict.fromkeys(kind.strip().lower() for kind in types or () if MIME.match(kind.strip())))
    if not kinds:
        return None
    tops = {kind.split("/")[0] for kind in kinds}
    name = {frozenset({"image"}): "Images", frozenset({"video"}): "Videos", frozenset({"audio"}): "Audio",
            frozenset({"image", "video"}): "Photos and Videos"}.get(frozenset(tops), "Supported Files")
    return name, [(1, kind) for kind in kinds]


def paths_of(uris: list[str]) -> list[str]:
    """The local paths of the portal's file:// URIs. Anything else is left out: the portal gives
    a host app the files themselves (a sandboxed one gets them through the document portal, still
    file://)."""
    paths = []
    for uri in uris:
        try:
            path = GLib.filename_from_uri(uri)[0]
        except GLib.Error:
            continue
        if path:
            paths.append(path)
    return paths


def for_webkit(paths: list[str]) -> list[str]:
    """Paths as WebKitFileChooserRequest.select_files wants them: it decodes %XX escapes in each,
    so a literal % is written %25 (a file named "a%41b.txt" would otherwise arrive as an empty
    "aAb.txt")."""
    return [path.replace("%", "%25") for path in paths]


def picked_line(paths: Optional[list[str]]) -> str:
    """What the picker answered, for the log: how many files, never which."""
    if paths is None:
        return "the desktop's picker couldn't be asked; using GTK's chooser"
    if not paths:
        return "nothing picked"
    return f"{len(paths)} file{'' if len(paths) == 1 else 's'} picked"


def window_handle(window, ready: Callable[[str, Callable[[], None]], None]) -> None:
    """The portal's name for `window` ("wayland:…" or "x11:…"), handed to `ready(handle, forget)`:
    `forget()` drops a Wayland handle once the picker is done with it. "" when there's none (no
    window, another backend, a compositor without xdg-foreign, an export that takes too long)."""
    surface = window.get_surface() if window is not None and window.get_visible() else None
    if surface is None:
        ready("", lambda: None)
        return
    if GdkWayland is not None and isinstance(surface, GdkWayland.WaylandToplevel):
        state = {"sent": False, "timer": 0}

        def send(handle: str) -> None:
            if state["sent"]:
                if handle:
                    forget_wayland(surface, handle)  # came after the picker was asked without it
                return
            state["sent"] = True
            if state["timer"]:
                GLib.source_remove(state["timer"])
            ready(f"wayland:{handle}" if handle else "",
                  (lambda: forget_wayland(surface, handle)) if handle else (lambda: None))

        def exported(_toplevel, handle, *_data) -> None:
            send(handle or "")

        def too_slow() -> bool:
            state["timer"] = 0
            send("")
            return False

        try:
            started = GdkWayland.WaylandToplevel.export_handle(surface, exported)
        except (AttributeError, TypeError, GLib.Error):
            started = False
        if not started:
            send("")
            return
        if not state["sent"]:
            state["timer"] = GLib.timeout_add(EXPORT_WAIT_MS, too_slow)
        return
    if GdkX11 is not None and isinstance(surface, GdkX11.X11Surface):
        ready(f"x11:{GdkX11.X11Surface.get_xid(surface):x}", lambda: None)
        return
    ready("", lambda: None)


def forget_wayland(surface, handle: str) -> None:
    try:
        if hasattr(GdkWayland.WaylandToplevel, "drop_exported_handle"):  # GTK 4.12
            GdkWayland.WaylandToplevel.drop_exported_handle(surface, handle)
        else:
            GdkWayland.WaylandToplevel.unexport_handle(surface)
    except (AttributeError, TypeError, GLib.Error):
        pass


class Pick:
    """One question to the portal. close() takes it back: the picker closes, and `done` isn't called."""

    def __init__(self, bus: Gio.DBusConnection, done: Callable[[Optional[list[str]]], None]) -> None:
        self.bus = bus
        self._done: Optional[Callable[[Optional[list[str]]], None]] = done
        self._response = 0
        self._owner = 0
        self.request: Optional[str] = None  # the Request object, once asked
        self.forget: Callable[[], None] = lambda: None

    @property
    def open(self) -> bool:
        return self._done is not None

    def listen(self, request: str) -> None:
        """Hear the answer at `request`, before asking, so a quick one isn't missed (and again
        where an older portal answers instead of the path handle_token asked for)."""
        if self._response:
            self.bus.signal_unsubscribe(self._response)
        self.request = request
        self._response = self.bus.signal_subscribe(PORTAL, REQUEST, "Response", request, None,
                                                   Gio.DBusSignalFlags.NONE, self._on_response)
        if not self._owner:
            # A portal that goes away (it ended, or restarted) answers nothing: the question is over.
            self._owner = self.bus.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus",
                                                    "NameOwnerChanged", "/org/freedesktop/DBus", PORTAL,
                                                    Gio.DBusSignalFlags.NONE, self._on_owner)

    def _on_response(self, _bus, _sender, _path, _iface, _signal, params: GLib.Variant) -> None:
        response, results = params.unpack()
        uris = (results.get("uris") or []) if response == 0 else []
        self.finish(paths_of(list(uris)))

    def _on_owner(self, _bus, _sender, _path, _iface, _signal, params: GLib.Variant) -> None:
        _name, old, _new = params.unpack()
        if old:  # it ended, or another took its name over ('' → owner is only it starting)
            print("natter: files: the file picker's portal went away before answering", flush=True)
            self.finish([])

    def finish(self, paths: Optional[list[str]]) -> None:
        done, self._done = self._done, None
        self._unsubscribe()
        if done is not None:
            done(paths)

    def close(self) -> None:
        """Take the question back (the page it was for went), closing the picker."""
        if self._done is None:
            return
        self._done = None
        self._unsubscribe()
        if self.request:
            self.bus.call(PORTAL, self.request, REQUEST, "Close", None, None, Gio.DBusCallFlags.NONE, -1, None,
                          lambda source, result: _quietly(source.call_finish, result))

    def _unsubscribe(self) -> None:
        for name in ("_response", "_owner"):
            if getattr(self, name):
                self.bus.signal_unsubscribe(getattr(self, name))
                setattr(self, name, 0)
        forget, self.forget = self.forget, lambda: None
        forget()


def _quietly(call: Callable, *args) -> None:
    try:
        call(*args)
    except GLib.Error:
        pass


def open_files(bus: Optional[Gio.DBusConnection], window, title: str,
               done: Callable[[Optional[list[str]]], None], *, multiple: bool = False, directory: bool = False,
               mime_types: Optional[list[str]] = None, accept_label: str = "",
               folder: Optional[str] = None) -> Optional[Pick]:
    """Ask the desktop's picker for files (a folder with `directory`), over `window`. `done(paths)`
    is called once, from the main loop, unless the Pick is closed first: the chosen paths, [] for
    none, or None when the portal couldn't be asked. Returns None, without calling `done`, when
    there's no bus to ask on. Never waits on the bus: the method call, and the window's handle,
    are both asynchronous."""
    if bus is None or bus.is_closed():
        return None
    pick = Pick(bus, done)
    token = "natter_" + uuid.uuid4().hex
    sender = (bus.get_unique_name() or "").lstrip(":").replace(".", "_")
    options = {"handle_token": GLib.Variant("s", token), "modal": GLib.Variant("b", True),
               "multiple": GLib.Variant("b", multiple)}
    if directory:
        options["directory"] = GLib.Variant("b", True)
    if accept_label:
        options["accept_label"] = GLib.Variant("s", accept_label)
    kept = mime_filter(mime_types)
    if kept is not None:
        options["filters"] = GLib.Variant("a(sa(us))", [kept])
        options["current_filter"] = GLib.Variant("(sa(us))", kept)
    if folder:
        options["current_folder"] = GLib.Variant("ay", folder.encode() + b"\0")

    def called(source, result) -> None:
        try:
            request = source.call_finish(result).unpack()[0]
        except GLib.Error as error:
            print(f"natter: files: the file picker's portal couldn't be asked: {error.message}", flush=True)
            pick.finish(None)
            return
        if pick.open and request != pick.request:
            pick.listen(request)  # a portal too old for handle_token answers somewhere else

    def ask(handle: str, forget: Callable[[], None]) -> None:
        if not pick.open:  # closed while the window's handle was on its way
            forget()
            return
        pick.forget = forget
        pick.listen(f"{PORTAL_PATH}/request/{sender}/{token}")
        bus.call(PORTAL, PORTAL_PATH, FILE_CHOOSER, "OpenFile",
                 GLib.Variant("(ssa{sv})", (handle, title, options)), GLib.VariantType("(o)"),
                 Gio.DBusCallFlags.NONE, GLib.MAXINT, None, called)  # as GTK: a portal starting slowly is waited for

    window_handle(window, ask)
    return pick
