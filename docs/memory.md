# Memory

Most of Natter Den's memory is WhatsApp's own page, in WebKit's web process. This is what Natter
Den does about it. The numbers are constants in `natter/app.py`, `natter/system.py` and
`natter/memguard.py`.

## WebKit's memory limit

Natter Den gives WebKit a 2,048 MB memory limit, checked every 30 s. At every check past 65% of
it (1,331 MB) WebKit drops its caches, Skia's included, and trims malloc; at every check past 85%
(1,741 MB) it also deletes all its compiled code and asks for a garbage collection (a request,
which often doesn't follow). Each runs at every check while the page is above its line, not once
at the crossing. WebKit counts the web process's
resident memory (VmRSS: libraries in, swap out). The strict line sits well above an idle page
(about 1,260-1,280 MB resident on 24 Oct 2026; with the old 1,536 MB and 55%/80% the strict line,
1,229 MB, lay under it, and the full release ran every 30 s all day). The conservative line sits
only just above that idle page: one that creeps past it, about 140 MB an hour, has its caches
dropped at every check again within half an hour or so, which is cheap. `NATTER_MEMORY_LIMIT=<MB>` overrides the limit
(0 = WebKit's own) and `NATTER_MEMORY_THRESHOLDS=0.65,0.85` the two thresholds.

WebKit's counting doesn't see the page's GPU buffers: on Intel the driver backs them with shared
memory (542 MB of a page's, one morning; 1.4-1.6 GB all afternoon on 28 October 2026), which
shows only as the unit's `shmem`. The guard (below) counts them, read from the page's DRM files'
`fdinfo`, as they are charged to Natter Den's unit and swapped like the rest; the log's step lines
and `tools/compare-memory.py` report them.

## WebKit, JSC and Skia memory defaults

Before WebKit starts any web process, Natter Den sets tighter runtime defaults (`natter/system.py`,
`tune_webkit_memory`; set `NATTER_MEMORY_TUNE=0` to disable, or override any variable individually):

- **JavaScriptCore & allocator:** `JSC_forceMiniVMMode=1` (tighter heap growth; ~29% smaller
  anonymous heap in lab tests at virtually the same speed), `JSC_freeRetiredWasmCode=1`,
  compiler/GC thread caps (`JSC_numberOfDFGCompilerThreads=1`, `JSC_numberOfFTLCompilerThreads=1`,
  `JSC_numberOfGCMarkers=2`), and `MALLOC_ARENA_MAX=2`.
- **Skia CPU tile painting:** `WEBKIT_SKIA_ENABLE_CPU_RENDERING=1` and
  `WEBKIT_SKIA_CPU_PAINTING_THREADS=2`, plus disabling unused `TemporaryTileCohortRetention`,
  `CanvasUsesAcceleratedDrawing`, `WebGL`, `WebGLDraftExtensions`, DNS prefetching and the legacy
  offline application cache (`natter/account.py`). Hardware compositing and video playback stay
  enabled while preventing Skia's GPU resource cache from accumulating gigabytes of non-purgeable
  Intel `i915` `shmem` buffers.
- **Worker pool cap:** `natter/rtc.js` caps `navigator.hardwareConcurrency` at 4 so WhatsApp's
  WebAssembly worker pool doesn't spawn 20+ workers at page load on high-core CPUs while keeping
  E2EE, voice messages and calls smooth.
- **External apps clean:** every variable Natter Den adds itself is stripped again in
  `give_system_bus()` / `program_environ()` before launching links or external programs.

## Idle audio

WhatsApp keeps a Web Audio context open, and in WebKitGTK an open context keeps a GStreamer pipeline
running. The bridge suspends it after 30 s of silence, and a voice message's recorder 10 minutes
after its microphone stopped (paused, sent or deleted alike: the bridge can't tell them apart)
([why](how-it-works.md#voice-messages-that-cant-be-heard)). Taking a played voice message's media
player down from the desktop's controls wakes a rested context for a moment, and it rests again at
once ([media controls](how-it-works.md#the-desktops-media-controls)).

## Memory back while hidden

90 s after the window closes, and every 15 minutes after that, Natter Den asks the kernel to
reclaim its unit's cold memory in 64 MB steps (`memory.reclaim`), down to 800 MB of the unit's
private memory (`memory.stat` anon: not the file cache or the GPU's shared memory beside it). It
does this only:

- in a systemd unit of its own (see [process grouping](how-it-works.md#process-names-and-grouping)),
- where swapping is cheap: zram, or zswap in front of the swap file, so the memory is compressed
  rather than written to disk,
- where the unit's swap isn't turned off,
- until 1 GB of Natter Den is in swap, 60% of the computer's swap is in use, or memory pressure is
  past 20%,
- and not during a call, while a reply is being sent, or while a page loads or in its first ten
  minutes.

What it puts in swap is never a reason to reload WhatsApp. *Use Less Memory in the Background* in
Preferences → General turns it off (it's shown only where giving memory back is possible, and
greyed, saying why, while swap is full already and a run would do nothing).

For all of this, a call is on from its first sign (WhatsApp making a call's data channel, Natter
Den's call button, or a ringing call's notification) until 30 s after its last channel closes, so
the moment a Wi-Fi roam closes them all doesn't count as the end (`rtc.py`, `GRACE`). Every packet
of a call goes through Natter Den's main loop, so meanwhile it does no more there than it must:
the guard's thread reads the pages' sizes, chats seen are saved once the call is over, and the
dock's recent chats, the Reclaimer and the audio-set check wait. When a call ends the log says how
late the main loop ran: `natter: call: main loop late max N ms, over 50 ms K times, …`.

## Fresh pages

A fresh page (a new web process, back on the chat that was open) reloads WhatsApp, and messages
that arrive meanwhile come without notifications. So a hidden Natter Den gives one only for one of
these reasons:

- a page holds more than the guard's limit for a page (below);
- the computer is short of memory (under a tenth of it available, and swap, if any, more than 60%
  in use) and a page holds more than WebKit's limit;
- a page has grown big and stayed so: past 2 GB, or past 1.5 times its idle size when that's more,
  for half an hour while hidden. The idle size belongs to a page's web process: what it holds,
  resident and swapped, at the first quiet look between ten minutes and an hour after Natter Den
  first saw that process (no call on or just ended, every page up and none loaded in the last ten
  minutes, no reply, voice recording or notification in the last five). It's measured once per
  process: WhatsApp reloading itself stays in the same process and measures nothing again, and a
  page never quiet in its first hour keeps the 2 GB floor alone, so a page that has crept never
  sets its own ceiling. A fresh page or a crash brings a new process, measured afresh; another
  account's fresh page leaves this one's as it was. The log says
  `natter: page: reloaded because it grew to N MB while hidden (idle N MB)`. What's under 300 MB
  isn't a page (WebKit's blank spare process holds 20 MB, and was once taken for an idle page)
  and isn't measured. What's over 2 GB at that first quiet look is a page that has grown already
  (one measured 2,166 MB minutes after growing at 94 MB/s, which raised its ceiling to 3.2 GB):
  it keeps the 2 GB floor, and the log says `a page holds N MB at its first quiet look, more than
  an idle page`;
- a call left 512 MB or more behind.

And only once the window has been hidden ten minutes; not during a call (ringing or connected,
and 30 s after), a reply or a voice recording, nor while the page is lent to a reply window, nor
within five minutes of a call ending or a notification; not while the page loads; and, except
after a call, not within four hours of the page's last load. With several accounts, one page at a
time, and never two within a minute. Natter Den looks every minute, and again when it runs after a desktop has
paused it while hidden. Each fresh page is logged with the memory it saw, and the chat that was
open opens again.

While you're using the window, Natter Den never gives a page a fresh one by itself. A page past
2.25 GB, or its growth ceiling (above) when that's more, gets a toast instead, once per web
process: *WhatsApp's page has grown to N GB. Reload frees it.* Its *Reload* gives that page a
fresh one. With several accounts Natter Den can't tell which page grew, so *Reload* goes to the
one longest since its last load, and the toast says so. The menu's *Reload*
doesn't free memory: WhatsApp loads again in the same web process (on 28 October 2026 a page held
3,096 MB after two of them). Not during a call, a reply or a voice recording, while a page loads,
or while the window is locked or behind others: it waits for the next minute's look.

WebKit's own limit ends a page only at 2.5 times the limit, or higher: half a gigabyte above the
most the guard lets a page hold during a call, as WebKit doesn't know about calls.

## The guard

WebKit's limit only counts what's resident, and only looks when the page's own main thread lets
it, so a page busy growing can get past it (on 20 October 2026 a video being attached took one to
12 GB). Natter Den's guard (`natter/memguard.py`) looks at each page every 2 s from a thread of its
own, with the window shown or hidden, swap included, and its GPU buffers where they can be read
(the DRM files are looked through every 30 s, and only those read in between). A page's limit is
a quarter of the computer's memory, between 2.5 and 6 GB and never more than half. It's sized for
the page's own memory, and an idle page holds up to 1.5 GB of GPU buffers beside, so only those
past 1.5 GB count towards it, and none towards how fast the page grows. A page past it that grows
faster than 64 MB/s, or 1.5 GB past it whatever it does (less on small computers), is ended and reloaded,
back on the chat that was open, with a toast if you're using the window. Ended again within ten
minutes, it stays down until you press *Try Again*, and a notification says so if you're not
looking at the window. During a call, and for a minute after it ends (30 s after its last channel
closes), the page may hold 1.5 GB more before growth counts, and half a gigabyte more again
whatever it does. The most a page may hold, call or not, is what Natter Den's unit leaves it
(below), less half a gigabyte; there its GPU buffers count in full, as the unit is charged for them.

The last backstop is the kernel's. In a unit whose `OOMPolicy` is `continue`, such as the scope
Natter Den makes for itself, it sets `MemoryMax` (one page's limit, plus 1.5 GB for each account and
half a gigabyte for Natter Den, at most 60% of the computer's memory) and as much swap as one
page's limit, but never more than half the computer's swap (a fixed 1.5 GB sat full all morning
once, with the page idle; the guard counts what's swapped, so a runaway parked in swap is still
ended), and makes its pages the kernel's first
choice: the kernel ending a page there leaves Natter Den running. The units desktops start apps
in have had `OOMPolicy=stop` wherever it was checked, and in those the kernel ending one page
stops all of Natter Den: there Natter Den sets no limit, leaves its pages' standing with the
kernel as it is, and the guard alone ends a page that grows without end (the log says so once).
The log says what each page held (`held N MB (N MB its own, N MB GPU buffers)` when it ends one),
and the files handed to WhatsApp by number, size and type, not by name. At every half gigabyte a
page's own memory passes above 1.5 GB, it says what the page's largest regions look like, how
many of WhatsApp's workers are alive (their threads), and beside them the page's GPU buffers and
the unit's shared memory and zswap pool (the guard counts the first, as above, not the others).

The 28 October 2026 freeze passed under all of this. The page grew from 1.6 to 2.56 GB in an hour,
up to 94 MB/s, with 1.4-1.6 GB of GPU buffers beside; the computer swapped and Natter Den's window
stalled for 30 s at 4.2 GB held by its unit. That page never passed its limit of 3.9 GB on its
own, nor, as far as the log shows, at a runaway's pace even with all its GPU buffers counted
(3.6 GB at 94 MB/s; 4.0 GB at 3 MB/s). The window was in use, so no fresh page could come; hidden, its idle
size, measured after it grew, would have held it to 3.2 GB, and it had loaded under four hours
before. The growth notice would have come at 2.25 GB, before the page reached 2.56 GB.

## WhatsApp's workers

`natter: webcodecs: workers=N alive (M created)` counts the Web Workers WhatsApp starts: M ever,
N of them not ended (by `terminate()`, or collected). Each voice message played starts one, and
each call about twenty, so M only goes up (40 in an afternoon on 28 October). In WebKitGTK 2.52 a
worker with a message handler lives until it's terminated, even with nothing referring to it; an
empty one holds about 1.3 MB of the page's memory, one with a 4 MB WebAssembly heap about 2.5 MB,
so even 40 live ones are a small part of a page of gigabytes. Natter Den doesn't end them: from
outside, a worker waiting for the next voice message looks the same as a forgotten one, and
ending one WhatsApp still uses breaks it. A fresh page ends them all.

## Closing when asked

A close request to a hidden window, or SIGTERM, quits Natter Den rather than sending it to the
tray, so a desktop closing apps to make room gets the memory back.

## Low-memory warnings

Two sources warn that the computer is short of memory: the desktop portal, which relays
low-memory-monitor (GLib's `GMemoryMonitor`), and the desktop's early memory level
(`org.ada.MemoryLevel`), where there is one. A warning only asks Natter Den to look: it reads
`/proc/meminfo`, and only with less than a tenth of the memory available, the line where WebKit's
own monitor starts releasing its pages' memory, does it give back what of its own it can make
again: the chats' pictures it keeps for notifications, Python's garbage and malloc's free memory,
at most once every 30 s (`natter: memory: the system's memory monitor warns (critical) with 6.2% of
memory available: dropped 3 chat pictures and gave Python's and malloc's free memory back`).
Without `/proc/meminfo`, a critical warning does that. The memory level warns as it rises, not as
it falls. A warning that comes with memory to spare is said once, then counted, in a line at the
first one after an hour and when Natter Den quits (`natter: memory: 14 warnings in the last 60 min
came with memory to spare (…), 19.3% of it available or more`). The warnings never reload a page or
end one.

low-memory-monitor warns on stalls, not on what's left. In version 2.1, one complete stall of a
tenth of a second is enough for low, medium and critical at once, and its own "half the memory is
free" check never holds (an integer division). On 22 December 2026 it warned every few minutes
(half a minute to ten apart), and in a 15-minute watch with about a fifth of the memory available.

The pages are WebKit's to free. Natter Den used to clear their memory cache at every warning, and
when its window was hidden, and that gave back next to nothing: 3,317 of 3,327 clears in its log
freed under 10 MB, measured as the clear finished, and in the minute after one neither the real
page nor a lab's (18 runs) shrank any more than without it. In WebKitGTK 2.52 the clear releases
nothing itself: it takes resources out of WebKit's memory cache (and empties the back/forward and
CORS preflight caches), with no collection or trim. An image still on the page keeps its decoded
pixels, and going by WebKit's source is then out of reach of its own pruning: drawn again, a lab
page held 110 to 120 MB more than without the clear (6 runs of 6). WebKit frees pages itself. Its
UI process's monitor tells them when the system is short: at 90 % of the memory used, unused cache
entries and small caches go and malloc is trimmed; at 95 %, decoded images and compiled code go too
and a garbage collection is asked for. And each page checks its own resident size against the
limits above.

## Spare processes

Process swapping and the back/forward cache are off (one site, no history). With calls in the page,
Natter Den keeps one blank web process for as long as it runs: WebKit names every sandbox after the
first one it started, and the desktop's camera portal checks that sandbox is still there.

## Measuring

`tools/compare-memory.py` adds up every process in each running app's systemd scopes: memory as
PSS from `/proc/<pid>/smaps_rollup` plus each process's `Swap:`, and beside them what no process
shows, the scopes' `shmem` and zswap pool from `memory.stat` and each process's GPU buffers from
its `fdinfo`; CPU as user and system time over the window (30 s by default), as a percentage of
one core. It finds Natter Den only in `*.scope` units, so it misses KDE Plasma's
`app-…@….service`. Chat history, open chats and media all change the numbers. The log's own
figure for Natter Den (`holds N MB`) is the unit's private memory, what's swapped and its shared
memory together; not the zswap pool, as what's in it is counted as swapped already (the step
lines give the pool on its own).
