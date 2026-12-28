# How Natter Den works

Natter Den is a GTK 4 and libadwaita app in Python. Its window holds a WebKitGTK view of
`https://web.whatsapp.com`, and two scripts of its own in that page connect WhatsApp Web to the
desktop.

## Accounts and folders

Each account is a WebKit network session of its own, with its data in
`~/.local/share/natter/accounts/<id>/` and its cache in `~/.cache/natter/accounts/<id>/`.
Settings are in `~/.config/natter/settings.json`. Natter Den's folders (`~/.config/natter`,
`~/.local/share/natter`, `~/.cache/natter`) are readable by you only, and its settings and chat
lists are written to a temporary file that then replaces the old one, so a crash mid-write leaves
the old file rather than half of the new one.

## The page scripts

`natter/bridge.js` runs in WhatsApp Web's top frame before WhatsApp's own code (WebKit's user
scripts, at document start, on `https://web.whatsapp.com/*` only). `natter/rtc.js` runs there too:
it puts ceilings on what the page's video decoders and encoders hold, and with calls in the page it
stands in for WebRTC (below). A user style sheet, `natter/style.css`, adds the privacy blur and
Natter Den's other touches, each hung off a class Natter Den sets on `<html>`. The privacy blur
uses no CSS filter, which would paint every row again on its own each time WhatsApp's lists
scroll: words turn see-through with a soft shadow in WhatsApp's text colour, and pictures aren't
drawn. *Cover When in the Background* isn't in the page at all: while another window is in front,
an opaque cover in the window's colour lies over the page, and goes the moment Natter Den is
in front again. The bridge tells Natter Den:

- **Notifications:** WhatsApp's `new Notification(…)` comes to Natter Den, which shows it over
  `org.freedesktop.Notifications`, or through GNotification (the notification portal) inside a
  sandbox. A click goes back to the same object, so WhatsApp's own handler opens the chat.
- **The chat list:** the names of the chats WhatsApp shows, and their order. Natter Den keeps the
  names (no message text) in `chats.json`, up to 500 per account, for Ctrl+K, the dock menu and
  desktop search. WhatsApp only keeps the visible rows in the page, so older chats show up once
  you've scrolled past them.
- **The unread count:** from the page's title.
- **A voice message being recorded:** whether a microphone track WhatsApp got is live outside a
  call (below).

To open a chat by name, the bridge clicks its row, or types the name into WhatsApp's search box and
clicks the result.

Files you paste or drop go to WhatsApp through a file input of the bridge's own: the bridge clicks
it, WebKit asks Natter Den which files, and WhatsApp reads them from disk. Where WebKit doesn't ask
(an older WebKit, or a page that isn't ready), Natter Den hands the bytes over itself, 4 MB per call
(256 KB during a call), up to 256 MB, and the bridge puts the file back together. Files dragged onto
the window are caught by Natter Den, and the bridge hides that drag from WhatsApp's page.

WhatsApp opens a chat's or a message's menu at the pointer, and in WebKit it may not turn the menu
upward near the window's bottom edge: the menu ran past the edge, and the page had to be scrolled to
reach the rest. So for a second after a right-click (from the right button's press, as WhatsApp may
open its menu on that), or a press on a button that opens a menu, the bridge watches what WhatsApp
adds. A menu at the pointer that runs past the edge of where it can be seen (the window, or a pane
of the page that cuts it off sooner) is moved back in with CSS `translate`, which WhatsApp's own
styles for it leave alone: it ends at the pointer (above it, or left of it) where it fits there,
else it moves just far enough to fit. Where it's drawn counts, so a menu WhatsApp turns upward or
centres with a transform of its own is left as it is. A menu WhatsApp cuts short to scroll in the
room below the pointer (by a max-height, or a height it sets itself), near the edge or not, gets its
whole height back first, if then nothing in it is cut off and it fits; if WhatsApp cuts it short
only once it's open, or again, it gets it back then (if WhatsApp keeps doing that, it has its way
after a few goes), and if it then grows past the window, or the window shrinks, it's given back its
own height to scroll in (a list that scrolls even at its whole height is tried twice, then left as
it is, where it was scrolled to). That lengthening waits for a frame of its own, never inside the
page's own resize notifications. The first menu of a page comes in all it sits in, so the bridge
looks deep in what was added (within a fixed amount of work a frame, taking turns, so a lot added
before the menu doesn't hide it), and inside a positioned box away from the pointer too. A menu
found no such way (deeper still, or one WhatsApp had already and shows again) is found by what's
drawn beside the pointer since the click: the outermost box placed by itself that covers what was
there, with an edge at the pointer as a menu opening there has (a dialog over it or a pane's layer
around it hasn't). Rows of the chat list and of a chat are never moved, nor anything in them or
holding them, nor anything smaller than 96×48, nor a layer the size of the window (a menu in one
is), nor a menu WhatsApp puts away outside the window. The log says how each right-click's menu went
(a few dozen times a page at most) and how it was found, in sizes and places on the screen only: the
pointer's, the menu's, the page's and the view's, and when none was found, the size of what's drawn
just below and above the pointer. If the bridge's menu code breaks, the log says where and the
error's kind (never its message), and if a report from the page doesn't make sense, which of its
fields didn't.

The bridge also keeps a video's object URL out of `<img>` elements: WhatsApp loads an attachment's
full preview into an image, and WebKitGTK decodes a video given to an image as an animated image,
every frame at once. An `<img>` gets an empty address instead, which fails to load the way any
picture that can't be decoded does; `<video>` elements are untouched.

WhatsApp saves a file by clicking a link to a `blob:` address of it, or by opening that address in
a new window. WebKit saves a link with a download name itself. Natter Den has no other windows, so
a `blob:` or `data:` address that WhatsApp's page opens in one (a link with `target="_blank"`, or
`window.open()`), or loads into a frame or the page, is saved instead. Only addresses WhatsApp's own
page made are saved, and never opened in the browser. A `data:` address says nothing of who made
it, so it's saved only when you clicked, and never from a frame. The page may revoke the address straight
after, and a revoked `blob:` can't be fetched, so the bridge revokes an address clicked or opened in
the last minute a minute later. It also tells Natter Den the file's name (the link's download name,
or the File's), which keeps its spaces; without one, the file is "download" with its type's
extension. Files go to Preferences → General → Downloads, or to Downloads when that folder can't
take them. Natter Den makes the empty file first, so a folder it can't write in, or a full disk, is said
by name. WebKit only says "Load request cancelled" when it can't write a `blob:` download.

## Calls

WhatsApp Web disables its call buttons where the browser has no WebRTC, as in the WebKitGTK
Natter Den has been run with. Natter Den has three ways to call, picked at start (all of them
experimental):

1. **In the page**, when GStreamer's WebRTC plugins and their Python bindings are installed
   (`rtc.available()`). `rtc.js` gives the page `RTCPeerConnection` and `RTCDataChannel` (data
   channels only), and `natter/rtc.py` does the networking with GStreamer's `webrtcbin`. This
   relies on WhatsApp's own call engine, in the page, making and encrypting the sound and pictures
   itself and sending them over data channels. Natter Den's call actions press WhatsApp's own
   call buttons. `NATTER_CALLS=window` turns this way off.
2. **A call window**, when Qt WebEngine for Python (PyQt6) is installed: a separate process
   (`natter/calls.py`, `natter/callwindow.py`) running WhatsApp Web in Qt WebEngine, linked once to
   your phone as a device of its own. It holds the first account only.
3. **Your browser**, otherwise, and for the other accounts' calls when the call window is used.

In the last two, the bridge turns WhatsApp's disabled call buttons back on and hands a press on
them to Natter Den.

With calls in the page, and outside a sandbox, WebKit also gets read-only access to
`/run/udev/data`, so it can find the camera itself when the desktop's camera portal answers too
late. As that way doesn't ask the desktop, Natter Den keeps the desktop's own answer for the camera:
a camera the desktop refused stays refused, and with nothing stored yet the desktop is asked before
WhatsApp gets it (`natter/media.py`).

With GStreamer 1.28 and newer, WebKit's camera picture freezes on its first frame
([WebKit bug 324582](https://bugs.webkit.org/show_bug.cgi?id=324582)). `natter/camfix/nattercamfix.c`,
a GStreamer tracer that `install.sh` or meson builds when a C compiler, `pkg-config` and
GStreamer's headers are there, puts back the `videorate` settings WebKit used to set.
The same tracer clears the gap marks WebKit before 2.54.2 puts on Web Audio's silent blocks
([WebKit bug 326494](https://bugs.webkit.org/show_bug.cgi?id=326494)): their data is silence anyway,
but pulsesink skips them and clicks when a call's sound comes back. It touches only what WebKit's
Web Audio source pushes, and has nothing to do on a WebKit that no longer marks them. It comes
with the camera fix, so only with GStreamer 1.28 and newer.
It also fixes video thumbnails. A `<video>` drawn onto a canvas and read back (how WhatsApp makes a
video's thumbnail) came out transparent black under WebKit's GL video sink: WebKit's converter
(`glcolorconvert ! gldownload`) passed on an external-OES texture, which gldownload can't map
("Cannot map External OES textures"). In the converter's pipelines (`video-frame-converter-dmabuf`,
`video-frame-converter-gl`), the tracer takes external-OES out of gldownload's caps answer, so
glcolorconvert makes a 2D texture on the GPU, as GStreamer 1.28.10's gldownload asks for itself.
Playback has no gldownload and this part leaves it alone. Turning WebKit's GL sink off
(`WEBKIT_GST_DISABLE_GL_SINK=1`) fixes it too, but in the lab it cost every video 2.7× (720p) to
5.4× (1080p) the processor time.
And it stops videos you play shaking. With a hardware decoder (`vah264dec`), WebKit's GL video sink
takes frames as DMA-BUF, and WebKit before 2.54 keeps only their file descriptors for drawing, not
the frame: when the next frame comes the decoder gets the old one's surface back and decodes into it
while the compositor may still draw it. A redraw in between (a status's progress bar moving) shows
a frame from about half a second ahead for one refresh, and the picture jumps forward and back. The
page can't see it: its frame counts stay right. In the appsink of WebKit's GL video sink
(`WebKitGLVideoSink`), the tracer keeps each frame until a quarter of a second after it left the
screen (always the last two, never more than 16; a frame waits at the sink for its time, so one
leaves the screen when the frame after next comes), and lets go of the rest a quarter of a second
after a video pauses or ends. It does that only for frames from the VA decoders' pool (`GstVaPool`),
which makes a new surface when none is free; decoders with a fixed pool (V4L2 on ARM boards) could
run out, so they're left alone. WebKit 2.54 and newer keep the frame themselves, and the tracer,
which asks the WebKit it's in for its version, keeps none there. Like the rest of the tracer, it
runs only with GStreamer 1.28 and newer. In the lab, 60 s of a 720x1280 video with a progress bar
running showed a frame from ahead in 8 of 15 plays without it (36 in all), and in none of 33 with
it (15 with its first form, 18 with its later ones); `WEBKIT_GST_DMABUF_SINK_DISABLED=1` stops it too.
`natter/gstfix.py` turns it on for WebKit's processes only; `NATTER_CAMFIX=0` turns it off. It
does nothing in the Flatpak, whose runtime brings its own GStreamer.

## Desktop integration

The tray is a StatusNotifierItem with a dbusmenu, and the dock badge uses the Unity LauncherEntry
API. The dock menu is written as `[Desktop Action]` entries into Natter Den's own `.desktop` file in
`~/.local/share/applications` (never a package's or the Flatpak's), naming chats by a hash rather
than by name on the command line. It's left empty while a passcode is set or privacy blur is on.

Desktop search (`natter/search.py`) lists chats by name, through the interface GNOME Shell uses
for app search results:

| | |
|---|---|
| Bus name | `io.github.Officialbabs.Natter` (D-Bus service: `~/.local/share/dbus-1/services/io.github.Officialbabs.Natter.service`) |
| Object | `/io/github/Officialbabs/Natter/SearchProvider` |
| Interface | `org.gnome.Shell.SearchProvider2` |
| Provider file | `~/.local/share/gnome-shell/search-providers/io.github.Officialbabs.Natter.search-provider.ini` (in the Flatpak, under its exports) |
| Result ids | `<account id>/<chat name>`, e.g. `main/Ana Souza` |
| Result metas | `id`, `name` (the chat), `description` ("WhatsApp chat", followed by " · <account name>" when there are several accounts), `gicon` (`io.github.Officialbabs.Natter`) |

`GetInitialResultSet` returns the chats whose names contain what was typed, best first.
`ActivateResult` opens that chat, and `LaunchSearch` opens Natter Den's own chat search with the
terms filled in. Only chat names are searched, never messages.

Searches are answered from the chat lists on disk, so a search doesn't start WhatsApp. The
provider file says `AutoStart=false`, but Natter Den's bus name is D-Bus-activatable: a desktop
that calls it anyway starts a Natter Den that only answers searches and quits 30 s after the last
one, without opening WhatsApp.

### What it asks of the desktop

Natter Den has been run on Ada 26.04 (based on Ubuntu) and on CachyOS (based on Arch) with KDE
Plasma. Elsewhere, each feature needs the desktop to offer what the right-hand column names; whether
it then works there is untried.

| Feature | Needs |
|---|---|
| Notifications, one per chat | a notification server (`org.freedesktop.Notifications`), or the notification portal in the Flatpak |
| Reply window | a notification server that shows actions |
| Typing the reply in the notification | a notification server with KDE's inline reply (`x-kde-reply-*` hints) |
| Tray icon and menu | a StatusNotifierItem host with dbusmenu (on GNOME, the AppIndicator extension) |
| Unread badge on the dock icon | a dock that reads `com.canonical.Unity.LauncherEntry`; not in the Flatpak |
| Recent chats in the dock menu | a dock that shows desktop actions, and the desktop entry `install.sh` installs |
| Chats in desktop search | a shell that reads `org.gnome.Shell.SearchProvider2` providers from where Natter Den's file is (GNOME Shell doesn't read `~/.local/share`) |
| Start hidden at login | XDG autostart, or the Background portal in the Flatpak |
| Window forward from a notification | an activation token from the notification server (on Wayland) |
| One process group, memory back while hidden | a systemd user session; for memory, zram or zswap too |
| Other audio paused while recording | players that speak MPRIS (`org.mpris.MediaPlayer2`) on the session bus |
| Attaching files, choosing the download folder | the FileChooser portal (`org.freedesktop.portal.FileChooser`); without it, GTK's own file chooser, which can hold the window while the computer's drives are listed |

On Ada, adding `io.github.Officialbabs.Natter` to `AllowBackground` in
`~/.config/os-ai/lifecycle.ini` keeps Natter Den receiving messages while its window is closed.

### Voice messages that can't be heard

Why voice messages go silent on some systems isn't known yet. WebKit's GStreamer player, which
plays `<audio>` and `<video>` elements, opens its sound stream with the role `music`. Web Audio's
stream likely has that role too (`music` is the only role named in WebKitGTK 2.52), but that isn't
checked. WirePlumber can give each new stream the mute, volume and output it remembers for its
role, shared by every app's streams of that role. So a mute remembered for `music` (a music player
muted once in the volume applet) would silence voice messages in Natter Den if they play through
`<audio>`, and through Web Audio as well if its stream has the same role. Whether WhatsApp plays
them through `<audio>`, or decodes them itself and plays them through Web Audio, isn't confirmed. Other candidates: a regression in a WebKit release, something on WhatsApp's side (or
a change rolled out to some accounts), or Natter's idle audio on a path not yet seen. Silent voice
messages are reported in a Chromium-based client too.

One cause is known: WebKitGTK 2.52.6 can drop a `play()` that comes while an element is still
settling a seek it was given before its data came. WhatsApp plays a voice message again after a
pause just that way (a new source, the place it paused at, then `play()`), and the message stood
still and silent until its slider was moved: the element says it plays, has its data and no error,
and its time doesn't move. In a lab of that order every try stalled, with Natter Den's scripts or
without. So the bridge looks at each `play()` of that kind (away from the start, while the element
still loads or seeks) once it has settled, a second on (or each second while it still settles, up
to five times). One still standing then is asked to play again, which starts it; one that still
doesn't move a second later has its place nudged by a thousandth of a second, a real seek, which
starts it too. A live stream (a call's sound) is left alone, and a later `play()` ends the look.
The log says how it went, once a page for each kind of element and outcome, and only when it went
somewhere (a pause or a new source in between says nothing):
`natter: <account>: media: an <audio> (audio/ogg), from the element itself said it played while
its time stood still; WebKit dropped the play(); play() again started it`. One that neither starts
is held by something else, and its line says so.

Natter Den leaves a stream the sound server opened muted or at 0% as it is (it may be your
choice) and says so in the log, once a stream:
`natter: sound: a sound stream of the page with media.role music (<audio>, perhaps Web Audio too:
voice messages may play through either) is muted by the sound server, …`.

The bridge's idle audio (see [Memory](memory.md#idle-audio)) wakes a context it suspended before
anything plays through it: a sound started, an element played through it (one made a source of the
context by `createMediaElementSource` or `new MediaElementAudioSourceNode`), and any worklet or
script processor made or connected, which is how a page decoding sound itself would play it. An
element that plays by itself, as WhatsApp's voice messages do, wakes none: waking every context
first held the page while each opened its sound stream again, one more connection to the sound
server each time, before the voice message could start. A wake that fails is tried again a second
later, and the log says when that fails too. While such a worklet (not a call's) is connected, or a
script processor with `onaudioprocess` set or an `audioprocess` listener, the context isn't
suspended, so a long note isn't cut off; a context with neither still rests. A voice message's
recorder (a processor fed by the microphone) whose microphone has stopped holds its context 10
minutes more, connected or not: a paused voice message records on into the same context, and one
rested meanwhile would open its output stream again just as the microphone opens again (with
Bluetooth headphones, as they switch to their headset profile); a stream that fails to open then
stops the context's clock, and the recording with it. Without Natter Den the context would run on,
as it now does. After the 10 minutes it rests (a recorder left connected). So the hold comes after a
voice message sent or deleted too, as the bridge can't tell them from a paused one. The log's and
About's audio sets say how many contexts are held up this way (`held`), and how many elements the
page started are still playing (`started`).

The log's lines are there to tell these candidates apart, a few a page, each once for what it says:
at the page's first sound, WebKit's and GStreamer's versions and how WebKit answers `canPlayType`
and `MediaSource.isTypeSupported` for the formats voice messages come in; each way sound played
(from the element itself, or through a Web Audio context, with its state, and the kind of source);
`decodeAudioData` resolved or rejected (the error's name); an Opus WebCodecs `AudioDecoder`
supported or not, configured, or failing (the error's name); a decoded sound started, and its
context's state a moment later; the page's own worklet or script processor connected, and its
context's state a moment later; a voice recorder fed by the microphone again (a voice message
resumed after a pause, or the next one recorded into the same recorder), with whether the idle audio
had rested its context meanwhile, and 2.5 s on (after a failed wake's second try) its state and
whether its clock moves (it stands still when its output stream couldn't open, and then nothing is
recorded); and each failure: the element's error (`MediaError`'s code), `play()` refused (the
error's name), the context an element plays through still not running 1.5 s after it started, an
element whose `play()` WebKit dropped (and what started it again), or a context the idle audio
rested not resuming, twice (the error's name). A muted `music` stream beside
`played` lines points at the sound server; `MediaError` or `decodeAudioData` failures at WebKit or
GStreamer; a context left suspended at the idle audio. No sound lines at all while voice messages
are tried rules out `<audio>` and decoding on the page's main thread only: sound decoded in a worker
and played some other way leaves none. Only kinds, codes, states and error names, never an address
or a name (`natter/playback.py`). `tools/report.sh` adds the GStreamer elements a voice message plays
through and the sinks' ranks, a test voice message made and played into `fakesink`, the outputs by
number and kind, Natter Den's sound streams (mute, volume, role), and what WirePlumber remembers
for them (role or app, mute, volume and the kind of output); with `--watch`, the streams each time
they change.

Videos have lines of their own, for statuses that play as if short of bandwidth. A status plays
from a blob of its whole file, decrypted before it starts, so the network is out of it; what's
left is WebKit's GStreamer player and the page. So for each `<video>` that plays (not a call's
stream) the bridge measures a spell of playback, from when it starts playing (or a seek has
settled) until it pauses, ends, fails, seeks or takes a new source, or 20 s of it (the next spell
goes on from there): the media seconds it played in how many seconds; how often it waited for data
(`waiting`, until it plays again) and for how long, and how often it said `stalled`; the frames it
presented (`requestVideoFrameCallback`), with the stretches without one over 100 ms (between
frames, and after the last until the spell ends) and the longest, while it plays and doesn't wait;
the frames WebKit dropped of all that reached its sink (`getVideoPlaybackQuality`, added up as it
goes, since GStreamer counts from 0 again after a pause, a seek or a loop); and how late a light
timer on the page's main thread ran meanwhile (every 100 ms, only while a video plays). WebKit
counts a frame when its sink hands it on, not when it is on screen, so frames counted at once are
taken as shown one by one only when the page's main thread was held meanwhile; otherwise the
picture stood still, a gap. Waits point at its data coming too slowly; gaps or dropped frames
without waits at frames not drawn in time; a late main thread at the page holding things up. A
hidden page draws no frames and runs its timers late, so its spells aren't told. Without hardware
acceleration WebKit calls back no frames, and the lines say they weren't counted. Measuring isn't
free: while a frame callback is asked for, WebKit runs the page's rendering update at the
display's rate, so at most 5 spells of one element's source are measured (1 of a video that
loops). The log has a page's first spell, to compare with, then only rough ones (a wait or a
stall, a gap or a late main thread over 150 ms, two frames or more and over 5% of them dropped,
or more than 400 ms of its media behind the clock, which is how a slow playback clock shows: no
wait, and its time running behind), 16 a page and 2 for one element's source, apart from the
sound's lines:
`natter: <account>: media: an <video> (video/mp4) 720x1280 played 12.3 s in 14.1 s: waited 3 times
(1.6 s), stalled twice; 350 frames, 4 gaps over 100 ms (longest 640 ms), dropped 12 of 360; the
page's main thread up to 420 ms late`. Only counts, durations and the video's size (to tens of
pixels), never an address or a name.

Voice notes have lines of their own too, for recordings that break up. WhatsApp records through a
script processor fed by the microphone. WebKitGTK 2.52 fills one of its two buffers on the audio
thread, a chunk at a time (4096 frames, say: 85 ms at 48 kHz), and hands each full one to the page
in an `audioprocess` event on the main thread, copying it out for the page only as that event runs.
An event that runs more than a chunk after its chunk filled copies out a buffer the audio thread is
already filling again: the page gets part or all of a later chunk's sound in place of its own, so
that much of the voice note is lost and a later bit of it comes twice (and while an event runs on
the buffer the audio thread is on, the audio thread skips what it would write: that sound is lost
too). Every chunk is still handed over, the late ones in a burst, so their count doesn't show it. An
event's `playbackTime` is the context's clock as it runs, not where its chunk was: less a chunk for
each chunk before it, it's the same for each that ran as soon as its chunk filled, later by as much
as one ran late, and later for good by what the audio thread skipped before its chunk filled (its
clock runs on as it skips). A late one is followed by less late ones in its burst, down to one on
time, while a skip moves all the chunks after it on alike, so each is held against the earliest of
it and those in the two seconds after it (a burst at the very start is seen from those after it,
and the skips drop out of it), and the sound skipped is how much later the last chunk sits than the
earliest from the first on. So for each recording, from its first chunk after a microphone feeds
the recorder until the microphone stops, the recorder is disconnected, its context closes, or 10
minutes, the bridge notes beside the page's own handler (listening through `EventTarget`'s own
`addEventListener`, so neither the page nor the idle audio counts it): the chunks, their size and
the context's sample rate (and the microphone's, where WebKit says it); the seconds they hold, the
seconds they took (to the last look that found the microphone still on, where that's later: a
clock that stops for good hands over no chunk after it) and the seconds on the context's clock
meanwhile; the sound the audio thread skipped; the longest gap between two (or since the last,
while the microphone was still on); those handed over more than a chunk late, and the sound lost
that way; how late the page's main thread was; the microphone muted, unmuted or ended other than by
the page; and the context suspended (and how often by the idle audio). It never reads the sound or
changes what the page gets, and a timer looks for the end once a second while a recording runs, not
at all otherwise. The log has a page's first recording, to compare with, then only rough ones (a
chunk handed over late; a chunk's worth skipped or more; a gap between two of two chunks and 128
frames or more, as a main thread held long enough to hand one over late makes; the context's clock
behind by more than two chunks and 1%; the microphone muted or ended; the context suspended; or no
chunk at all with the microphone seen on a second or more after it began), 6 a page, apart from the
other lines:
`natter: <account>: media: a voice recording 39.2 s in 40.1 s (40.0 s on its context's clock, of
which the audio thread skipped 0.8 s): 459 chunks of 4096 at 48000 Hz (microphone 48000 Hz), 12
handed over more than a chunk late (1.0 s of its sound lost), longest gap 420 ms; the page's main
thread up to 380 ms late; the microphone muted once; its context never suspended; measured until
the microphone stopped`. Chunks handed over late point at the page's main thread (or the memory it
waits for); sound skipped at the page's handler running long; a clock behind or a long gap with
none late at the audio thread or its output; mutes at the microphone. Sound the microphone hands
WebKit too late for its turn gets silence in its place and comes after it, late, which only the
recording itself shows. Only counts, durations and rates.

So WhatsApp's recorder is kept away from the main thread where it can be. When the page asks for a
script processor, the bridge makes an `AudioWorkletNode` of its own dressed as one (to the page it is
a `ScriptProcessorNode`, with its `bufferSize`, channels, `onaudioprocess` and `audioprocess`
listeners): its processor gathers each chunk on the audio thread and posts it whole to the main
thread, where the page gets it in an `audioprocess` event like WebKit's, its sound in buffers of its
own. A main thread running late hands chunks over late, but whole and in order. In the lab (WebKitGTK
2.52.6, a sample-exact test signal recorded the way WhatsApp records), with the page's main thread
held 150 ms every second, WebKit's script processor lost 0.24 s of a 20 s recording and repeated as
much (300 ms every 2 s: 1.3 s), and the worklet lost and repeated nothing. What the page writes into
an event's `outputBuffer` plays two chunks after its chunk began, as with WebKit's (silence where it
comes back later than that), and the event's `playbackTime` says when. The node is processed only
while its output leads somewhere, as WebKit's is (an unconnected `AudioWorkletNode` would be
processed regardless, so it's connected into an idle `GainNode` of Natter Den's meanwhile), and the
idle audio counts it as a script processor.

A worklet's module loads into each context on its own, asynchronously: it's done about 10 ms after
the context first runs. A page that asks for the microphone as it makes its context gets
`getUserMedia`'s answer at about that moment, and in the lab always just before the module, so a
script processor made on that answer, in the same task as its context, or in a context made after
`getUserMedia` would be WebKit's own; that covers a voice note recorded into a fresh context. And
the module can't simply load into a context that is playing: as the first worklet processor
registers in one, WebKit stops and starts that context's sound output again (in the lab 14 to 75 ms
after it started; a recording's lands just after its microphone opens, and with Bluetooth headphones
switching to their headset profile then, an output that fails to open stops the context's clock and
the recording with it). So the bridge makes a context ahead, a spare: as the page starts it makes
one as `new AudioContext()` would and suspends it before it ever runs (WebKit opens no output for it
then, and the module registering restarts none), and loads the module into it. The page's next
`new AudioContext()` with no options, WebKit's own rate asked for (44100 Hz in WebKitGTK), or only a
`latencyHint` (WebKitGTK makes the same context for each) is that spare, its module loaded, and it
starts a moment later as a new context would (unless the page suspends or closes it first); the next
spare is made as it's handed over. Besides spares, the module loads only into a context the idle
audio has rested, once suspended, and not while a `getUserMedia` call of the page's is unanswered or
a track from one is live; a context resumed before its turn to load waits for its next rest. A
page's `getUserMedia` reaches WebKit at once, inside the page's call (so a request that follows a
click still counts as the click's), but the answer the page gets waits for modules loading at that
moment (250 ms at most; a spare is made then if none is at hand), so a context it makes or records
into once the microphone opens has its module. In the lab (WebKitGTK 2.52.6, with the page sitting a
second before recording, as after a click on record) every order got the worklet: `getUserMedia`
then the context and the processor at once, the context then `getUserMedia`, a context and processor
in one task, a context made long before, a new context for each of two notes, and one context
reused; with the main thread held 150 ms every second, WhatsApp's order (the context made on
`getUserMedia`'s answer, no pause before the processor) lost and repeated nothing, where WebKit's
own lost and repeated about 0.2 s of each 20 s recording; and no context's output was stopped and
started again. A call's context made with no options is a spare too, so the call's own worklets
register in it with no restart of its output either (one made at another rate restarts once as they
register, as it would without Natter Den). Modules load one context at a time (WebKitGTK 2.52.6
hangs the page's main thread for good when a dozen or so modules load from `blob:` URLs at once),
from a `blob:` URL, or a `data:` one where WhatsApp's Content-Security-Policy refuses that. A kind
the policy refuses (a `SecurityError`) isn't tried again in that page, so a policy that reports
refusals hears of each kind at most once; nor is one that has failed to load 3 times. Any other
failure fails only that context's load (a spare is closed, and the next one made as the page next
makes a context or asks for the microphone). With both kinds given up no spares are made. A script
processor is WebKit's own, as before, for as long as the page keeps it, when its context has no
module: made while no spare was ready (as the page loads, before the first spare's module has, or a
second context right after the first), or made with other options (another sample rate), until the
idle audio has rested it (WhatsApp's long-lived context, from its next recording on); also in a
context where neither kind may load, beyond 16 open contexts with the module (spares count), or of a
shape the worklet doesn't take (no input or output channels, or WebKit's own pick of buffer size).
Each context with the module renders through a worklet thread: about 2 MB and a thread each, the
spare too, and in the lab a running context took about 1.3% of a core more, and recording through
the worklet about 3% more than through WebKit's own (a suspended context, as a spare is, takes
nothing). The log says once a page which kind the page got, and why: `natter: <account>: media: a
script processor (a voice recorder, say) made as Natter Den's worklet recorder; its module loaded
(from a blob: URL)`, or `… made as WebKit's own; its context was made while no spare context with
Natter Den's worklet recorder's module was ready, and hasn't rested since` (or with options a spare
doesn't have, the module still loading, its load failed or refused, with the error's name, and so
on); a fresh context the page records into at once shows as the first of those. And should the page
resume a rested context while its module loads, so that WebKit likely restarted its output after
all: `natter: <account>: media: Natter Den's worklet recorder's module loaded into a context the
page resumed meanwhile, so WebKit likely stopped and started that context's sound output (from a
blob: URL)`. A recording through the worklet says so (`a voice recording (through Natter Den's
worklet recorder) …`), and its chunks handed over more than a chunk late are
`late, but whole (nothing lost)`: its events' `playbackTime` stays where each chunk was, so how late
each came is the context's clock past its chunk's end.

### Pausing other audio

While you record a voice message, other apps' players pause, and play again after. The bridge says
"recording" once a microphone track from `getUserMedia` has been live for 300 ms outside a call, and
"not recording" as soon as the last one ends. Natter Den (`natter/mediapause.py`) then asks each
`org.mpris.MediaPlayer2.*` name on the session bus whether it's playing and can pause, and pauses
those that are, skipping players of its own (by name, and by owner process). 400 ms after the
recording ends, it plays again only those it paused that are still paused: one you played, stopped
or closed meanwhile is left alone, and nothing plays again after 15 minutes. A call, ringing or
connected, holds them until it's over; then they play again. A page that reloads or
crashes mid-recording, or Natter Den quitting, ends the recording. Each D-Bus call is asynchronous,
with a 500 ms timeout. The log gets one line per recording with the counts, never the players'
names. *Pause Other Audio While Recording* in Preferences → Privacy turns it off (what it paused
already still plays again); the Flatpak has `--talk-name=org.mpris.MediaPlayer2.*` for it.

A call placed from WhatsApp's own call button can look like a voice message for a moment: if its
microphone comes on more than 300 ms before the call's first data channel is made, other audio
pauses a moment early, and plays again when the call ends.

### The desktop's media controls

WebKitGTK puts up a media player (`org.mpris.MediaPlayer2.<app id>.Sandboxed.instance-N`) for an
`<audio>` in the page as it plays (a voice message, the send tone, a ringtone), only for the one
that last began to play, and takes it down only when the element is gone or another sound in the
page starts. WhatsApp keeps its elements to play them again, so the last one's player stayed in the
desktop's media controls for good: paused, or, when WhatsApp takes the element's source away as it
ends, still "Playing" at 0:00. A desktop sends the keyboard's play key to a player that says it's
playing, so after a message tone the key could reach Natter Den instead of your music. WebKit has no
setting for it. So the bridge (`natter/bridge.js`, with the idle audio) plays an empty `<audio>` of
its own for an instant. To WebKit that's a sound starting, which takes the other's player down; it
plays nothing, opens no sound stream, and has no player itself.

A sound of 5 s or less (the message tone) loses its player as it starts, and plays on. For any
other, the bridge watches the elements the page plays, and takes the player down once the last one
has stopped, and nothing else plays (a muted element, one with no source, or one whose data hasn't
come doesn't count: it has no player), no microphone is on and no call is. How soon:

- 2 s after it ends, after a looping one (a ringtone) is paused, or after its source changes;
- 2 minutes after a pause you make in the page (a click or key just before, not typing in a text
  box), to carry on from the desktop's controls;
- 30 minutes after a pause from outside it: those controls, or an app that paused it for its own
  sound and plays it again after, as Handset does for a phone.

One due while something else plays, or during a call or a recording (a ringtone paused for the
call), waits for its end, looked for with the idle audio's check every 30 s. Playing a voice message
again puts its player back up.

## Replies from notifications

A reply goes through WhatsApp's own page, the way you would send it by hand, once for each time you
press Send:

1. WhatsApp's own handler for its notification opens the chat by its id. It's clicked even when a
   chat of that name is open already, as it may be another of the same name, and then given a
   moment to open the right one. A notification WhatsApp has closed since (the chat read) is
   clicked too.
2. The bridge checks the open chat is that chat, and that its message box is empty: words you left
   there aren't touched. WhatsApp's messages no longer carry the chat's id, so the chat is told by
   its name, which must be the notification's title, and at least one more sign: the message you
   were notified of among its latest messages (generic ones, such as "📷 Photo" or "Sticker", don't
   count), its picture in the header being the notification's (WhatsApp's picture addresses compared
   by their host and path, as the same picture comes with other query strings), the reply's own
   click having opened it, from no chat or from one with another name, or the chat list marking it
   as the chat open while it's the only chat of that name in the list, the list shows all the chats
   from its top with the chat among its first four chats (up to three pinned chats, then the latest;
   the Archived row above them takes no place, told by its icon; any other row does, one still
   loading too), and the notification was still shown when you asked to reply (`listed`). A name
   alone is never enough, as two chats can share one; a chat of that name open before the click
   needs the message, the picture or the list. Only messages that came in count as the message, not
   your own; where WhatsApp no longer marks which way its messages went, any of the latest messages
   counts, but only
   for a notification still shown when you asked, with the chat list as for `listed` (it needn't
   mark the chat open). A message drawn with a word set apart at its start (bold, a link, an
   @mention) counts for the words after that only when they have four letters or digits at least,
   unless that word is the group sender's name in the notification. The message is looked for as
   WhatsApp draws it: its time or a group's sender's name drawn in with its words, and a long
   message cut short with "Read more" by enough of its start. For a notification WhatsApp had closed
   when you asked to reply, whose click may open nothing, the message must have four letters or
   digits at least (twelve if the notification cut it short), and in a group the sender's name must
   show with it, or on the message that starts that sender's run of messages just above, with no
   message between that WhatsApp says another person sent. One WhatsApp closes after you asked (the
   reply having the chat read) counts as still shown. A chat the click didn't open is never taken
   while the chat list shows two chats of that name, nor while a search is typed or a filter chip is
   on, when the list may leave one out, nor while its names can't be counted: no chat drawn, a row
   drawn that may be a chat's (WhatsApp's cell for one, or a name and a time, say) whose name can't
   be read, or the open chat's row read as a name its header doesn't show (`mismatch (unnamed)`).
   The click may open nothing, or open the other one only later, and the chat open may be the other
   one, with the same words. Where messages do carry the chat's id, as WhatsApp's once did, that id
   decides instead. The bridge waits for the chat's
   messages as long as the reply may take, less the time typing and Send need: when the message
   isn't the chat's latest, WhatsApp can take some seconds to load the ones around it. Just before
   Send it checks it's still the same chat, with the same name, and for a chat the click didn't
   open, with the message, the picture or the list's mark still there, and still no second chat of
   that name in the list, nor names there that can't be counted. One case remains: with two
   chats of the same name that aren't both in the visible chat list, and WhatsApp's click not opening
   the chat, or opening it only after a second or so, the open one can be taken for the other if it
   shows the same message. The list's mark only counts near the list's top, where the other, just
   written to, would be drawn too; archived chats aren't in the list at all, so an archived chat
   notifying (a mention in a group, say) with the same name as an open chat near the top is a case
   the list can't rule out.
3. Your words go into the box through the page's own editing commands, a line at a time, and must
   land as you typed them (WhatsApp's own swap of `:-)` for an emoji aside).
4. WhatsApp's Send button is pressed once, not the Enter key, and the reply counts as sent when
   WhatsApp empties the box or shows a new message with your words in the chat.

Anything that doesn't look right stops it before Send, and the reply window says why and keeps your
words: a picture or file waiting to be sent, words typed over the chat list and not yet saved (a new
group's name, a profile name being changed, a search), a voice message being recorded or waiting to
be sent, a draft or a message you were replying to in that chat, a chat that takes no messages from
you, a call. These are checked whether Natter Den's window is open or not. Status, Settings or
another tab left open over the chat list with nothing typed in it just closes, as WhatsApp's own
notification click closes it. If Send was pressed but the reply wasn't seen to go, the reply window
says so and doesn't send again.

WhatsApp only draws a chat and its messages while its page is on screen. So while Natter Den's
window is closed or minimised (or hidden by the desktop some other way, as the page itself says),
or shows another account, Natter Den moves WhatsApp's page under the reply window for as long as
the reply runs: unseen, out of reach and at the size it had in the window, so WhatsApp draws the
chat and its messages as it would there. It's drawn at an opacity of 0.001, not 0, which GTK would
skip drawing altogether, leaving the page without frames; at 0.001 it changes no colour on screen.
The page goes back as soon as the reply ends, the reply window closes, Natter Den locks, or its
window opens on that account, is no longer minimised or gets the focus. A reply typed in a KDE notification brings the reply window up for it, showing the
words being sent. With the page on screen, WhatsApp may show you as online and mark the chat as
read, as replying in WhatsApp itself would.

While a reply is under way nothing else acts on that page (opening chats, links, files and fresh
pages wait), and a hidden window's page isn't throttled meanwhile. A locked Natter Den starts no
send: Reply asks for the passcode first, words typed in a KDE notification while it's locked wait in
the reply window until you press Send, and a reply window the lock closes with words in it comes
back after the passcode. Natter Den's log says how each reply ended, and how the chat was told
(`natter: reply: sent (name+body)`, or `name+avatar`, `name+click`, `name+listed`, `ids`), not who to
or what. When the chat wasn't the one or couldn't be told (`mismatch (other-name)`, `mismatch (unconfirmed)`,
`mismatch (ambiguous)`, `mismatch (filtered)` and the like, or `gone` or `not-ready` once WhatsApp's
notification was clicked), or the reply stopped after the check (`draft (quote)`, `left-as-draft
(no-button)`, `left-as-draft (text)`, `cant-send`, `unsure`), the line ends with what the page was
like, in brackets: whether WhatsApp's page counted itself visible and was drawing, whether it was on
screen and lent to the reply window, whether the chat, its header, footer and message box were
there, the page's size in hundreds of pixels, how many message keys and rows the chat held, and the
shape of its first key (each run of digits as 9, of letters as a). Then the footer: which of the
bridge's places for the message box found it, how many buttons it had, the shapes of its icons'
names, and whether a message being replied to or a preview showed by the box or a picture or file
waited to be sent. Then which signs of the chat held (its name, the click opening it, the message,
the picture, the list), whether the notification had a body and a picture, how many rows the chat
list marked as the chat open and whether the one had the notification's name, whether the chat's
messages were marked with which way they went, whether the notified message was among the latest
ones whichever way they went, or within their words at all, and the kinds of the notification's and
the header's picture addresses (`data`, `blob`, `wa`, `https-other` or `none`). Then where in the
header the name was found (which of the bridge's places for it, and whether it was the first name
there), the kind of the notification's data and the names of its keys, the shape of its tag, the
names of the attributes on the chat, its header, its first message and that message's row, and the
shapes of the values with an `@` or `_` in them of those that hold keys (`id` and `data-` ones). Never a name, words, an id or their
lengths. A notification's id and its Reply and Mute actions name no chat, only a random reference,
as desktops may keep them.

Where the notification server offers KDE's inline reply, Natter Den offers the field only when the
notification shows who wrote, and takes the text only from the server's own bus name, once per
field.

## Themes

WhatsApp Web paints through its own colour names (`--WDS-accent`,
`--WDS-systems-bubble-surface-outgoing` and so on). WhatsApp's chat themes change a few of them (the
accent, links, read ticks, the sent bubble and the chat background; Default blue, Default mono and
Sky blue the bubbles' small grey text too). A Natter Den theme redefines those, the accent names
around them (the label on the accent, the brand colour, the chosen filter) and the start-up
screen's, and nothing else. `natter/themes.py` writes them; `natter/account.py` hands the result to
WebKit.

- **WhatsApp's 22 chat themes** are copied as colour values, in their tonal form, light and dark,
  with WhatsApp's names in the order its picker has them.
- **Den** (the default, from the icon's orange) is a ramp at that hue with WhatsApp green's
  lightness and chroma at every step, each colour name on the step green uses.
- **Custom** keeps the colour you pick as the accent in light wherever white reads on it (3:1), or
  else takes the nearest colour of the same hue and chroma that white reads on; in dark it's a step
  lighter. Its other names come from a ramp at its hue.
- **Plain** adds no style sheet at all.

The label on the accent is white on Den and Custom. WhatsApp's themes keep WhatsApp's own label,
white in light and near-black in dark, except Lemon, Warm yellow and Cream, where white has under
3:1: Natter Den paints a chat theme across the page, not only the open chat, so those fills also
label the chat list's unread badges, and there the label is near-black in light too. A pale
yellow, cream or lime picked for Custom does the same. WhatsApp's surfaces and text keep
WhatsApp's colours, and the window keeps libadwaita's greys, at most faintly turned towards the
theme. Light, Dark or Follow System passes through to WhatsApp; on Ada, Follow System follows Ada's
own Light, Dark or Dune, from `~/.config/os-ai/desktop.ini`.

So that a theme changes how WhatsApp looks and nothing else, it is:

- **A user style sheet and nothing more:** WebKit applies it at the user level to WhatsApp's
  pages, top frame only. It's never put in the page as an element, and no script changes the page
  for it (the bridge only reads whether WhatsApp's colour names are there).
- **Colour values only:** custom properties named `--WDS-*` or `--splashscreen-*`, every one
  `!important`, on `html`, `body`, `#main` and `body.dark` only. No `url()`, `@import` or
  `@font-face`, so nothing is loaded. Custom's colour must be `#rrggbb` to get in.
- **Not WhatsApp's own settings:** Natter Den doesn't read or write WhatsApp's storage
  (localStorage, sessionStorage, IndexedDB), doesn't turn on, choose or change WhatsApp's own chat
  theme, wallpaper or app theme or the flags behind them, and sends no events for a theme.

`tests/test_themes.py` and `tests/test_theme_wiring.py` hold the theme code to these rules.

## WebKit settings

- **No service worker.** WhatsApp's service worker passes every download through itself, and in
  WebKitGTK 2.52 some arrived damaged (emoji sprite sheets drew as slivers and blank cells).
  Without it they draw whole. A registration left from before is cleared once.
- **A web browser's cache model** on Natter Den's own web context, so WhatsApp's code isn't
  downloaded on every start. Before that, WebKit's default context gets the document browser's
  model, which sizes WebKit's cache of finished web processes to none, so the first, blank one
  doesn't stay around.
- **No process swapping or back/forward cache:** one site, no history.
- **No Ed25519 in WebCrypto** (`WebCryptoSafeCurves`). WebKitGTK signs and verifies it through
  libgcrypt, which aborts the whole page on a message of about 64 KB or more ("Ohhhh jeeee: ...
  `_gcry_sexp_find_token`"). From 27 Dec 2026 WhatsApp's page died that way seconds into every
  load, three times and then "WhatsApp Keeps Stopping". Without it WhatsApp finds Ed25519
  unsupported, as in browsers that lack it. X25519 stays on.
- **Hardware acceleration** on, unless you turn it off in Preferences → General →
  *Troubleshooting*, or with *Turn Off Hardware Acceleration* on the notice shown when the page
  has closed three times in two minutes (for a blank or flickering page on some graphics drivers).

## Process names and grouping

`natter` is a Python script (not a shell wrapper), so the main process is called `natter`. Its
program name is the app id, so on X11 the window's `WM_CLASS` matches `StartupWMClass` in the
desktop file and the dock puts the window under Natter Den's icon.

Desktops start apps in a systemd unit of their own, named after the app id. By the XDG convention
these are `app-gnome-<app id>-<pid>.scope` (GNOME), `app-<app id>@<random>.service` (KDE Plasma)
and `app-flatpak-<app id>-<pid>.scope` (a Flatpak); on Ada it's
`app-ada-io.github.Officialbabs.Natter-<pid>.scope`. When Natter Den finds itself in a unit that
isn't named after it (started from a terminal or a script, say), it asks systemd for
`app-io.github.Officialbabs.Natter-<pid>.scope` before WebKit starts any process, so every WebKit
process, sandbox and proxy joins it. It doesn't wait on systemd meanwhile: the answers come back
through the main loop (see [Start-up](#start-up)). Without a systemd user manager, or inside a
sandbox, it leaves things as they are.

### Start-up

The first Natter Den owns its bus name before it starts, and from then on every launch waits on
its main loop: GLib asks it for its actions first (`org.gtk.Actions.DescribeAll`) and gives up
after 25 s. So start-up does only what can't wait before the main loop runs: GTK's start, the app's
actions, and the instance lock's first try. When no Natter Den was running at launch, libadwaita
starts before the name is taken, as it takes a quarter to half a second. The rest follows on the
main loop one step at a time, with launches, searches and the bus answered in between:

1. the instance lock, if another Natter Den holds it ([One at a time](#one-at-a-time));
2. the look (icons, style, theme);
3. the scope (above), with systemd's answers coming back through the main loop, then the calls
   check;
4. WebKit's context (and, for calls in the page, the blank page that keeps the camera portal's
   identity valid);
5. the memory guard, then notifications, the badge, sound and the timers (the daily
   [update check](#updates) among them).

The order is kept: no step starts before the lock is taken, and every WebKit process starts in
the scope. What arrives meanwhile (the window asked for, a launch's command line with `--chat`,
links or files, a search result opened, a notification's button or any other action) waits, and
runs once start-up is done, in the order it came, each once. A launch's command line is answered
once it has run, so the launch exits with its real status. If start-up is given up (another
Natter Den still holds the lock), what waited is dropped, and launches that waited are told it
failed. Started by D-Bus for a search (`--gapplication-service`), it answers searches from the chat
lists on disk at once and leaves 30 s after the last one, or 10 s after ready if none comes, much
as before (10 s then counted from the start); opening a result waits like the rest. `--background` builds the window hidden, once ready. With `NATTER_DEBUG` set, each step logs
`natter: start-up: <step> +N ms`.

In 0.1.5 and before, all of it ran before the main loop, and launches waited the whole time: 0.4
to 0.7 s on a warm start here, plus however long the lock was held (up to 20 s, and 10 s more to
end a frozen holder), plus systemd's answers (up to 3.5 s on a busy login). Now the first answer
comes 30 to 45 ms after the name is taken, the lock held or not, or 0.2 to 0.3 s when another
Natter Den was running at launch, as libadwaita then starts after the name.

### One at a time

GLib keeps one Natter Den per app id through its D-Bus name: a later launch hands its command line
to the one running and ends. On 25 Oct 2026 that wasn't enough. The desktop froze a hidden Natter
Den, its bus connection was dropped, and the next launch took the free name: two Natter Dens on the
same WhatsApp login, for seven hours. So there's more than the name now (`natter/instance.py`):

- **The instance lock.** The Natter Den that owns the name takes an `flock` on
  `$XDG_RUNTIME_DIR/natter-<app id>.lock` before anything else starts (in the Flatpak,
  `$XDG_RUNTIME_DIR/app/<app id>/`, which every run of the app shares; without `XDG_RUNTIME_DIR`,
  `~/.cache/natter-instance/`). The kernel lets go of it when the process ends, however it ends,
  and WebKit's processes never hold it. The file says which process holds it and, once it has
  started, which bus it's on and its unique name there. If it's held, an older Natter Den is
  still running without its name: the new one waits up to 20 s for it to end, trying every
  quarter second from its main loop, which answers launches meanwhile (their requests wait their
  turn: [Start-up](#start-up)). If it's still there
  and has provably lost its bus connection (the file names this same bus, and its unique name is
  no longer on it), it's frozen, as on 25 Oct: the new one ends it and its WebKit processes with
  `SIGKILL`, which reaches a frozen process, and takes over. The process is checked first (its
  start time, and `/proc/locks` showing it holds this lock). One that still has its connection
  (quitting, say) is left alone, and so is everything in the Flatpak, where each run has its own
  process namespace. Otherwise the new one says *Natter Den is already running but not answering*
  and quits without opening WhatsApp (silently when D-Bus started it for a search); what launches
  asked of it meanwhile is dropped, and they're told it failed.
- **The name watchdog.** A thread of its own (a stalled main loop doesn't stall it) asks the bus
  every 3 s who owns the name. The name is lost once Natter Den's own bus connection has closed,
  another process owns the name, or no one has owned it at two looks in a row; a slow bus, a
  timeout or an error never counts. Then it logs `natter: lost the bus name …`, asks the main loop
  to quit, and ends the process itself 10 s later if it's still there, ending WebKit's web and
  network processes first, so none is still writing WhatsApp's data when the next one starts. A
  frozen Natter Den's thread runs as soon as it's thawed, before the main loop has swapped back in.
- **The launch's check.** A launch that finds a Natter Den running pings it first, with 3 s to
  answer, then asks its main loop for its actions (`org.gtk.Actions.DescribeAll`, what GLib asks
  first), with 5 s. GDBus answers pings from a thread of its own, so the ping tells a frozen
  Natter Den apart and the second question one whose main loop is stalled (swapping back in after
  a thaw). Either way the launch says *Natter Den is running but not answering* or *… running
  but busy* and exits, instead of handing over a command line GLib would wait on for good. The
  check takes 15 s at most, however slow the bus. If the one it found ends before answering (a
  search's Natter Den leaving after its last search), the launch runs once more. The search
  service itself (`--gapplication-service`) isn't checked: D-Bus only starts it while nothing owns
  the name.

Each start logs `natter: primary instance: app id …, pid …, lock taken` (or `lock taken over
from pid …`, with `which was ended` when it was).

## Updates

Once a day Natter Den asks GitHub whether a newer release is out (`natter/update.py`). It first
downloads `latest.json`, a small file attached to the latest release, through
`https://github.com/Officialbabs/natter/releases/latest/download/latest.json`: the redirect names
the release's tag, and the file itself (never read) is fetched from where GitHub keeps release
files, a `githubusercontent.com` host, because that download is what GitHub counts. Those counts
are how many copies are in use is known (`tools/usage.py`; `tools/release-files.sh` attaches the
file to each release). When the release has no such file, or GitHub doesn't answer, it asks
`https://api.github.com/repos/Officialbabs/natter/releases/latest`, and when that doesn't answer as
it should (rate-limited, an error), a `HEAD` of the Releases page's *latest* link, whose redirect
names the release's tag, as `get.sh` finds it. Each request has a fixed `User-Agent` (GitHub turns
away requests without one) and nothing else: no cookies, no ETag, no version, no ids. Only the tag
is read from the answers, and every address is made from the repository's and the tag. Drafts,
pre-releases and tags that aren't plain versions (`v1.0-rc1`) are never offered, and a version is
newer by its numbers (0.1.10 comes after 0.1.9). The check runs from the minute timer, two minutes
after start-up is ready at the earliest, so it stays out of WhatsApp's own load; not while offline,
during a call (ringing too), while a page loads or syncs (ten minutes at most: a page that never
gets ready doesn't hold it off for good), or while you link an account. One GitHub didn't answer is
tried again an hour later, then two, four and so on, a day apart at most, until it answers.
*Check for Updates* in Preferences → General → Updates turns the daily check off, and with it the
banner, the tray item and the notification; Preferences still says what was found, and *Check Now*
there asks at once. A Natter Den started for desktop search alone never asks.

A newer release shows in the window's banner, in the tray menu and in Preferences, and as a
notification, once for each version, when the window is hidden or locked; while notifications are
paused, the notification waits until they aren't, and in a visible window the release counts as
told once its own banner is up. *Skip This Version* keeps it quiet until there's a newer one. What
*Update* or *Details* offers depends on how this copy was installed:

- **`get.sh`'s copy** (`~/.local/lib/natter/source`, which the `natter` command starts) updates in
  place ([below](#updating-in-place)).
- **A git checkout:** the commands to pull and run its `install.sh`.
- **Any other copy** (an unpacked archive, or `get.sh`'s folder while the `natter` command starts
  another copy): `get.sh`'s command.
- **The Flatpak `get.sh --flatpak` builds:** `get.sh --flatpak`'s command, which builds the new one.
- **A package** (meson's `/usr/share/natter`, a Snap, a folder Natter Den can't write in): update it
  the way it was installed. Packages whose updates come from the distribution build with
  `-Dupdate_check=false` ([Distribution packages](packaging.md#distribution-packages)), and never ask.
- **A separate instance** (an app id of its own, as [the test page](development.md#the-test-page)
  uses) never asks, unless `NATTER_UPDATE_FEED` gives it a feed of its own, and never updates itself.

`NATTER_UPDATE_CHECK=0` turns checks off wherever it's set, a lab's feed too; Preferences then
says so, and the copy is otherwise what it is.

### Updating in place

*Update* doesn't run `get.sh`. While Natter Den still runs, it:

1. asks GitHub again when the last answer is more than ten minutes old, and takes the newer of the
   release it told you about and the one found; if GitHub no longer offers the one it told you about
   (pulled, or made a pre-release), it installs nothing, and says so;
2. downloads that tag's archive from GitHub (redirects followed only to this repository on
   `github.com` and `codeload.github.com`, 16 MB at most) into `~/.local/lib/natter/.update/<tag>/`;
3. unpacks it there, writing each file itself: files and folders only, no links, nothing outside
   that folder, 2000 files and 64 MB at most, headers included;
4. checks that it's a whole copy of that version: `install.sh`, `bin/natter` and the `natter`
   package, whose one `VERSION` is the tag's;
5. runs the new copy's own start-up check, as `install.sh` would, so a release that can't run here
   is turned down before anything changes.

The banner says it's downloading meanwhile. A failure in any of these changes nothing outside that
folder, and the banner and its *Details* say why (a notification too, when the window is hidden).
Then Natter Den looks again for what would hold the update off (a call, in a page or the call
window, ringing or on; a page loading; a voice message being recorded; a reply being sent, which
finishes first; replies written since the dialog, which it asks about), starts the updater, and
quits once the updater has taken its plan. If the updater doesn't start, Natter Den keeps running
and says so. If a call comes in just then, Natter Den stays, and tells the updater to change
nothing (the file `cancel` beside the plan).

The updater (`natter/updater.py`) is a script of its own, copied to `~/.cache/natter/update/` before
it starts, so swapping the folder it came from doesn't pull it from under itself. It needs only
Python. It runs as a transient service of your systemd user manager (`systemd-run --user`), not as
Natter Den's child: what ends Natter Den's unit doesn't end it, Natter Den's memory limit doesn't
apply to it, and it has no terminal to ask on. Without systemd it runs in a session of its own.
Each step has a time limit of its own:

1. It waits for Natter Den, and the WebKit processes and call window it started, to end (a minute
   at most). If Natter Den is still there, nothing changes, and it starts again as it was once it
   has ended; if only what it started is, nothing changes, and Natter Den starts again as it was.
2. It takes the instance lock ([One at a time](#one-at-a-time)), noting `updating` in its file, so a
   Natter Den started meanwhile waits without loading WhatsApp, for as long as the update may take.
3. It checks that the `natter` command still starts `~/.local/lib/natter/source`.
4. It swaps that folder and the new copy in one step (`renameat2`'s exchange: a power cut leaves
   one of them in place, never neither), moves the old one to `.update/<tag>/old`, and keeps a copy
   of the `natter` command.
5. It runs the new copy's `install.sh --force --no-deps` (five minutes at most), which never asks
   and never runs `sudo`.
6. It asks a Natter Den that was started meanwhile (by a notification's click, say) to stop: it's
   still waiting on the lock, with nothing loaded.
7. It starts Natter Den again, hidden if it was, and waits up to two minutes for it to say it's
   ready. A Natter Den still in the updater's own unit then (its move to a scope of its own failed)
   is waited for as long as it runs, as the unit's end would end it too. Started without
   systemd, the updater shares the old Natter Den's scope, which outlives it, and doesn't wait.

When anything after step 4 fails (`install.sh`'s error or time limit, or the new version ending
before it's ready), the updater puts the old copy back, with its `natter` command, runs the old
copy's own `install.sh` again for its menu entry and icons, ends a start that waited meanwhile (it
came from the new copy), and starts the old one, all under the lock. If the new version ended
before it was ready and another Natter Den has the lock by then (opened from the menu, say), it
runs the new copy, and the updater leaves it be. What the new version said as it ended is in the
journal of the updater's unit (`update.log` names it). What happened goes to
`~/.cache/natter/update/result.json`, and the steps, with `install.sh`'s own output, to
`update.log` beside it. The next Natter Den reads `result.json` once it's ready: *Updated to
Natter Den 0.2.0* with *What's New* (the release's page), or why it failed, with the command to
update by hand. A minute later `.update/` goes, with the old copy in it.

If the computer stops halfway, the next start says the update was interrupted (without saying how
far it got), and the old copy stays in `~/.local/lib/natter/.update/<tag>/old`. `get.sh`'s command puts the latest release in
place whole. To go back to the old copy instead, with Natter Den closed:

```sh
cd ~/.local/lib/natter && mv source .update/<tag>/failed && mv .update/<tag>/old source && source/install.sh
```
