"""The desktop's file picker, asked directly (chooser.py), and the page's file inputs (account.py)."""

import inspect
import unittest
from types import SimpleNamespace
from unittest import mock

from gi.repository import GLib

from natter import account, chooser, prefs
from natter.account import PICK_TAG, Account

REQUEST_PATH = "/org/freedesktop/portal/desktop/request/1_42/"


class FakeBus:
    """What open_files uses of a Gio.DBusConnection: subscriptions and asynchronous calls."""

    def __init__(self, closed=False):
        self.closed = closed
        self.subscriptions = {}
        self.calls = []
        self.next_id = 0

    def is_closed(self):
        return self.closed

    def get_unique_name(self):
        return ":1.42"

    def signal_subscribe(self, sender, iface, member, path, arg0, flags, callback):
        self.next_id += 1
        self.subscriptions[self.next_id] = (sender, iface, member, path, arg0, callback)
        return self.next_id

    def signal_unsubscribe(self, number):
        del self.subscriptions[number]

    def call(self, name, path, iface, method, params, reply, flags, timeout, cancellable, callback):
        self.calls.append(SimpleNamespace(name=name, path=path, iface=iface, method=method, params=params,
                                          timeout=timeout, callback=callback))

    def call_finish(self, result):
        if isinstance(result, GLib.Error):
            raise result
        return result

    def answer(self, index=0, handle=None, error=None):
        """The portal's reply to call number `index`: its Request handle, or an error."""
        call = self.calls[index]
        if error is not None:
            call.callback(self, GLib.Error(error))
        else:
            token = call.params.unpack()[2]["handle_token"]
            call.callback(self, GLib.Variant("(o)", (handle or REQUEST_PATH + token,)))

    def emit(self, member, path, params):
        for sender, iface, name, at, arg0, callback in list(self.subscriptions.values()):
            if name == member and (at is None or at == path):
                callback(self, sender, path, iface, member, params)

    def listening(self, member):
        return [entry[3] for entry in self.subscriptions.values() if entry[2] == member]


def respond(bus, code, uris=(), path=None):
    path = path or bus.listening("Response")[0]
    bus.emit("Response", path, GLib.Variant("(ua{sv})", (code, {"uris": GLib.Variant("as", list(uris))})))


def ask(bus=None, **kwargs):
    bus = bus or FakeBus()
    answers = []
    pick = chooser.open_files(bus, None, "Select File", answers.append, **kwargs)
    return bus, pick, answers


class FilterTest(unittest.TestCase):
    def test_named_by_kind(self):
        self.assertEqual(chooser.mime_filter(["image/*", "video/mp4", "video/3gpp", "video/quicktime"]),
                         ("Photos and Videos", [(1, "image/*"), (1, "video/mp4"), (1, "video/3gpp"),
                                                (1, "video/quicktime")]))
        self.assertEqual(chooser.mime_filter(["image/png", "image/jpeg"])[0], "Images")
        self.assertEqual(chooser.mime_filter(["video/*"])[0], "Videos")
        self.assertEqual(chooser.mime_filter(["audio/ogg"])[0], "Audio")
        self.assertEqual(chooser.mime_filter(["application/pdf", "image/png"])[0], "Supported Files")

    def test_nothing_usable_filters_nothing(self):
        # The portal turns down a filter without rules, and the whole question with it.
        for types in (None, [], ["", " "], ["*", ".pdf", "image", "/png", "image/png/x"]):
            self.assertIsNone(chooser.mime_filter(types), types)
        self.assertEqual(chooser.mime_filter(["*", "Image/PNG", "image/png"]), ("Images", [(1, "image/png")]))


class PathsTest(unittest.TestCase):
    def test_file_uris_become_paths(self):
        self.assertEqual(chooser.paths_of(["file:///home/a/b%20c.pdf", "file:///tmp/a%2541.txt",
                                           "https://example.com/x", "not a uri", "file:///x/%E2%82%AC.txt"]),
                         ["/home/a/b c.pdf", "/tmp/a%41.txt", "/x/€.txt"])

    def test_percent_kept_for_webkit(self):
        # WebKit decodes %XX in each path it's given (a lab showed "a%41b.txt" arriving as an
        # empty "aAb.txt"): a literal % goes as %25.
        self.assertEqual(chooser.for_webkit(["/tmp/a%41b.txt", "/tmp/plain.txt", "/tmp/c%d"]),
                         ["/tmp/a%2541b.txt", "/tmp/plain.txt", "/tmp/c%25d"])


class PickedLineTest(unittest.TestCase):
    def test_counts_never_names(self):
        self.assertEqual(chooser.picked_line(["/home/me/secret.pdf"]), "1 file picked")
        self.assertEqual(chooser.picked_line(["/a", "/b"]), "2 files picked")
        self.assertEqual(chooser.picked_line([]), "nothing picked")
        self.assertIn("GTK's chooser", chooser.picked_line(None))


class OpenFilesTest(unittest.TestCase):
    def test_asks_after_listening(self):
        bus, pick, answers = ask(multiple=True, mime_types=["image/*", "video/mp4"])
        self.assertIsNotNone(pick)
        [call] = bus.calls
        self.assertEqual((call.name, call.path, call.iface, call.method),
                         (chooser.PORTAL, chooser.PORTAL_PATH, chooser.FILE_CHOOSER, "OpenFile"))
        handle, title, options = call.params.unpack()
        self.assertEqual((handle, title), ("", "Select File"))
        self.assertTrue(options["handle_token"].startswith("natter_"))
        self.assertEqual(bus.listening("Response"), [REQUEST_PATH + options["handle_token"]])
        self.assertEqual((options["multiple"], options["modal"]), (True, True))
        self.assertEqual(options["filters"], [("Photos and Videos", [(1, "image/*"), (1, "video/mp4")])])
        self.assertEqual(options["current_filter"], ("Photos and Videos", [(1, "image/*"), (1, "video/mp4")]))
        self.assertNotIn("directory", options)
        self.assertNotIn("current_folder", options)  # the picker's own memory of the app's folder stays
        self.assertEqual(call.timeout, GLib.MAXINT)
        self.assertEqual(answers, [])

    def test_no_types_no_filters(self):
        bus, _pick, _answers = ask()
        options = bus.calls[0].params.unpack()[2]
        self.assertNotIn("filters", options)
        self.assertNotIn("current_filter", options)
        self.assertFalse(options["multiple"])

    def test_folder(self):
        bus, _pick, _answers = ask(directory=True, accept_label="Select", folder="/home/me/Downloads")
        options = bus.calls[0].params.unpack()[2]
        self.assertTrue(options["directory"])
        self.assertEqual(options["accept_label"], "Select")
        self.assertEqual(bytes(options["current_folder"]), b"/home/me/Downloads\0")

    def test_chosen(self):
        bus, _pick, answers = ask()
        bus.answer()
        respond(bus, 0, ["file:///home/me/a%20b.pdf", "file:///home/me/c.png"])
        self.assertEqual(answers, [["/home/me/a b.pdf", "/home/me/c.png"]])
        self.assertEqual(bus.subscriptions, {})  # nothing left listening

    def test_quick_answer_before_the_reply(self):
        bus, _pick, answers = ask()
        respond(bus, 0, ["file:///x.txt"])  # the Response came before OpenFile's reply
        bus.answer()
        self.assertEqual(answers, [["/x.txt"]])

    def test_cancelled_or_failed_is_nothing(self):
        for code in (1, 2):
            bus, _pick, answers = ask()
            bus.answer()
            respond(bus, code, ["file:///x.txt"])
            self.assertEqual(answers, [[]], code)
            respond(bus, 0, ["file:///y.txt"], path=REQUEST_PATH + "again")  # nothing listens any more
            self.assertEqual(answers, [[]], code)

    def test_unaskable_portal_falls_back(self):
        bus, _pick, answers = ask()
        bus.answer(error="org.freedesktop.DBus.Error.ServiceUnknown: no portal")
        self.assertEqual(answers, [None])
        self.assertEqual(bus.subscriptions, {})

    def test_older_portal_answers_elsewhere(self):
        bus, _pick, answers = ask()
        bus.answer(handle="/org/freedesktop/portal/desktop/request/1_42/t")
        self.assertEqual(bus.listening("Response"), ["/org/freedesktop/portal/desktop/request/1_42/t"])
        respond(bus, 0, ["file:///z.txt"])
        self.assertEqual(answers, [["/z.txt"]])

    def test_portal_gone_is_nothing(self):
        bus, _pick, answers = ask()
        bus.answer()
        bus.emit("NameOwnerChanged", "/org/freedesktop/DBus",
                 GLib.Variant("(sss)", (chooser.PORTAL, "", ":1.7")))  # only it starting (the call started it)
        self.assertEqual(answers, [])
        bus.emit("NameOwnerChanged", "/org/freedesktop/DBus", GLib.Variant("(sss)", (chooser.PORTAL, ":1.7", "")))
        self.assertEqual(answers, [[]])
        self.assertEqual(bus.subscriptions, {})

    def test_portal_replaced_is_nothing(self):
        # Another portal taking the name over (--replace) knows nothing of the question.
        bus, _pick, answers = ask()
        bus.answer()
        bus.emit("NameOwnerChanged", "/org/freedesktop/DBus", GLib.Variant("(sss)", (chooser.PORTAL, ":1.7", ":1.8")))
        self.assertEqual(answers, [[]])
        self.assertEqual(bus.subscriptions, {})

    def test_closed_takes_it_back(self):
        bus, pick, answers = ask()
        bus.answer()
        request = bus.listening("Response")[0]
        pick.close()
        self.assertEqual(bus.subscriptions, {})
        close = bus.calls[-1]
        self.assertEqual((close.path, close.iface, close.method), (request, chooser.REQUEST, "Close"))
        close.callback(bus, GLib.Error("gone"))  # a Close that fails is quiet
        respond(bus, 0, ["file:///x.txt"], path=request)
        self.assertEqual(answers, [])
        pick.close()
        self.assertEqual(len(bus.calls), 2)  # once

    def test_no_bus_no_question(self):
        self.assertIsNone(chooser.open_files(None, None, "t", lambda paths: None))
        self.assertIsNone(chooser.open_files(FakeBus(closed=True), None, "t", lambda paths: None))

    def test_no_window_no_handle(self):
        handed = []
        chooser.window_handle(None, lambda handle, forget: handed.append((handle, forget())))
        self.assertEqual(handed, [("", None)])
        hidden = SimpleNamespace(get_visible=lambda: False, get_surface=lambda: object())
        chooser.window_handle(hidden, lambda handle, forget: handed.append(handle))
        self.assertEqual(handed[-1], "")

    def test_never_builds_a_gtk_chooser(self):
        source = inspect.getsource(chooser)
        for name in ("FileDialog", "FileChooserNative", "FileChooserDialog", "FileChooserWidget", "VolumeMonitor",
                     "call_sync", "Gtk.", "import Gtk"):
            self.assertNotIn(name, source.split('"""', 2)[2], name)


class FakeRequest:
    def __init__(self, types=None, multiple=False):
        self.types, self.multiple = types, multiple
        self.selected = None
        self.cancelled = 0

    def get_mime_types(self):
        return self.types

    def get_select_multiple(self):
        return self.multiple

    def select_files(self, files):
        assert self.selected is None and not self.cancelled, "answered twice"
        self.selected = list(files)

    def cancel(self):
        self.cancelled += 1


class FakePick:
    def __init__(self, done):
        self.done = done
        self.closed = 0

    def close(self):
        self.closed += 1


class Page:
    """Account's file-input handling on a page fake: open_files is replaced per test."""
    _on_file_chooser = Account._on_file_chooser
    _choose_files = Account._choose_files
    _end_choosing = Account._end_choosing
    attach = Account.attach

    def __init__(self):
        self.app = SimpleNamespace(get_dbus_connection=lambda: "bus")
        self.view = SimpleNamespace(get_root=lambda: "window", get_uri=lambda: "https://web.whatsapp.com/")
        self._choosing = self._choosing_request = None
        self._picked = None
        self.removed = False
        self.gtk = []
        self.copies = []
        self.ran = []

    def _gtk_choose(self, request, types, multiple, title):
        self.gtk.append((request, types, multiple, title))

    def _trusted(self, uri=None):
        return True

    def _held(self, run):
        return False

    def _send_copies(self, paths, finish):
        self.copies.append(paths)

    def run(self, script, args=None, done=None):
        self.ran.append(script)


class PageChooserTest(unittest.TestCase):
    def setUp(self):
        self.picks = []
        self.asked = []

        def open_files(bus, window, title, done, **kwargs):
            self.asked.append((bus, window, title, kwargs))
            self.picks.append(FakePick(done))
            return self.picks[-1]

        patcher = mock.patch.object(chooser, "open_files", open_files)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.page = Page()

    def test_whatsapps_input_goes_to_the_picker(self):
        request = FakeRequest(["image/*", "video/mp4"], multiple=True)
        self.assertTrue(self.page._on_file_chooser(None, request))  # WebKit's own chooser never runs
        self.assertEqual(self.asked, [("bus", "window", "Select Files",
                                       {"multiple": True, "mime_types": ["image/*", "video/mp4"]})])
        self.assertIs(self.page._choosing_request, request)
        self.picks[0].done(["/home/me/a%41.png", "/home/me/b.mp4"])
        self.assertEqual(request.selected, ["/home/me/a%2541.png", "/home/me/b.mp4"])
        self.assertIsNone(self.page._choosing)

    def test_nothing_chosen_cancels(self):
        request = FakeRequest(None)
        self.page._on_file_chooser(None, request)
        self.assertEqual(self.asked[0][2:], ("Select File", {"multiple": False, "mime_types": []}))
        self.picks[0].done([])
        self.assertEqual((request.selected, request.cancelled), (None, 1))

    def test_unaskable_portal_gets_gtks_chooser(self):
        request = FakeRequest(["application/pdf"])
        self.page._on_file_chooser(None, request)
        self.picks[0].done(None)
        self.assertEqual(self.page.gtk, [(request, ["application/pdf"], False, "Select File")])
        self.assertEqual((request.selected, request.cancelled), (None, 0))

    def test_no_bus_leaves_it_to_webkit(self):
        with mock.patch.object(chooser, "open_files", lambda *args, **kwargs: None):
            self.assertFalse(self.page._on_file_chooser(None, FakeRequest(["image/*"])))
        self.assertIsNone(self.page._choosing)

    def test_page_gone_takes_it_back(self):
        request = FakeRequest(["image/*"])
        self.page._on_file_chooser(None, request)
        pick = self.picks[0]
        self.page._end_choosing()
        self.assertEqual((pick.closed, request.cancelled), (1, 1))
        pick.done(["/late.png"])  # a late answer for a page that's gone changes nothing
        self.assertIsNone(request.selected)
        self.page._end_choosing()
        self.assertEqual((pick.closed, request.cancelled), (1, 1))

    def test_a_new_question_ends_the_old(self):
        first, second = FakeRequest(["image/*"]), FakeRequest(None)
        self.page._on_file_chooser(None, first)
        self.page._on_file_chooser(None, second)
        self.assertEqual((self.picks[0].closed, first.cancelled), (1, 1))
        self.picks[1].done(["/b.txt"])
        self.assertEqual(second.selected, ["/b.txt"])

    def test_bridges_own_input_answered_at_once(self):
        self.page._picked = ["/tmp/a%41b.txt", "/tmp/c.txt"]
        request = FakeRequest([PICK_TAG])
        self.assertTrue(self.page._on_file_chooser(None, request))
        self.assertEqual(request.selected, ["/tmp/a%2541b.txt", "/tmp/c.txt"])
        self.assertEqual(self.asked, [])

    def test_drop_while_the_picker_is_up_sends_copies(self):
        self.page._on_file_chooser(None, FakeRequest(None))
        self.page.attach(["/tmp/x.png"], how="drop")
        self.assertEqual(self.page.copies, [["/tmp/x.png"]])
        self.assertEqual(self.page.ran, [])  # the bridge's input isn't clicked: WebKit wouldn't ask
        self.picks[0].done([])
        self.page.attach(["/tmp/y.png"], how="drop")
        self.assertEqual(len(self.page.ran), 1)

    def test_page_teardowns_end_the_question(self):
        for method in (Account.remove, Account.end_page, Account._on_load_changed, Account._on_crash):
            self.assertIn("self._end_choosing()", inspect.getsource(method), method.__name__)

    def test_gtk_chooser_only_as_fallback(self):
        source = inspect.getsource(account)
        self.assertEqual(source.count("Gtk.FileDialog("), 1)
        self.assertIn("Gtk.FileDialog(", inspect.getsource(Account._gtk_choose))
        self.assertNotIn("FileChooserNative", source)
        prefs_source = inspect.getsource(prefs)
        self.assertEqual(prefs_source.count("Gtk.FileDialog("), 1)
        self.assertIn("chooser.open_files(", inspect.getsource(prefs.Preferences._choose_folder))
        self.assertIn("Gtk.FileDialog(", inspect.getsource(prefs.Preferences._gtk_choose_folder))


class FolderChoiceTest(unittest.TestCase):
    """The download folder in Preferences, from the desktop's picker."""

    def setUp(self):
        self.asked = []
        self.gtk = []
        class Settings(dict):
            download_dir = "/home/me/Downloads"

        self.dialog = SimpleNamespace(
            settings=Settings(),
            folder=SimpleNamespace(subtitle=None),
            app=SimpleNamespace(get_dbus_connection=lambda: "bus"),
            get_root=lambda: "window",
            _gtk_choose_folder=lambda start, keep: self.gtk.append((start, keep)))
        self.dialog.folder.set_subtitle = lambda text: setattr(self.dialog.folder, "subtitle", text)

    def choose(self, returned=True):
        def open_files(bus, window, title, done, **kwargs):
            self.asked.append((bus, window, title, kwargs, done))
            return object() if returned else None
        with mock.patch.object(chooser, "open_files", open_files):
            prefs.Preferences._choose_folder(self.dialog, None)

    def test_folder_kept(self):
        self.choose()
        bus, window, title, kwargs, done = self.asked[0]
        self.assertEqual((bus, window, title), ("bus", "window", "Save Files To"))
        self.assertEqual(kwargs, {"directory": True, "accept_label": "Select", "folder": "/home/me/Downloads"})
        done(["/home/me/Saved"])
        self.assertEqual(self.dialog.settings, {"download_dir": "/home/me/Saved"})
        self.assertIsNotNone(self.dialog.folder.subtitle)

    def test_nothing_picked_changes_nothing(self):
        self.choose()
        self.asked[0][4]([])
        self.assertEqual((self.dialog.settings, self.gtk), ({}, []))

    def test_gtk_where_the_portal_cant_be_asked(self):
        self.choose()
        self.asked[0][4](None)
        self.assertEqual(self.gtk[0][0], "/home/me/Downloads")
        self.choose(returned=False)
        self.assertEqual(len(self.gtk), 2)


if __name__ == "__main__":
    unittest.main()
