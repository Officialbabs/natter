/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * nattercamfix: a GStreamer tracer with four fixes for WebKitGTK: it unfreezes the camera on
 * GStreamer >= 1.28, it stops Web Audio's sound clicking after silence on WebKit < 2.54.2, it
 * lets a page read back the pixels of a video drawn onto a canvas, and it stops hardware-decoded
 * video flashing a frame from ahead now and then on WebKit < 2.54.
 *
 * The camera. Why: WebKit's camera capture pipeline runs on the system clock with base time 0, so
 * a camera's buffers carry absolute CLOCK_MONOTONIC timestamps (hours). Its "videorate" element,
 * left at its defaults, fills the gap from the segment start (0) up to the first real frame by
 * repeating that frame: millions of copies, so the page shows one frozen frame for a minute or
 * more. WebKit set drop-only and average-period=1 on that videorate until it gated them off for
 * GStreamer >= 1.28 (WebKit 309310@main, in every 2.52.x and 2.54.x). WebKit bug 324582 and PR
 * 74373 (skip-to-first) fix it upstream; this tracer applies the same settings until that lands
 * where Natter runs.
 * What: on "bin-add-post", once the element sits inside a pipeline WebKit's capturer made (named
 * "<Kind>_capturer_pipeline<N>_<address>" by GStreamerCapturer::makeElement), every element of
 * factory "videorate" in it gets skip-to-first=TRUE, drop-only=TRUE and average-period=1. One INFO
 * line (category nattercamfix) per videorate it changes.
 *
 * Web Audio. Why: WebKit's Web Audio source (WebKitWebAudioSrc, a bin around an appsrc, made with
 * g_object_new, so it has no factory) marks each block it renders silent with GST_BUFFER_FLAG_GAP
 * and GST_BUFFER_FLAG_DROPPABLE. The buffer holds zeros all the same, but pulsesink skips gap
 * buffers, underruns and clicks when sound starts again: WhatsApp calls play through Web Audio.
 * WebKit's OpenMAX quirk cleared both flags for the same reason, and WebKit bug 326494 (2.54.2)
 * stopped setting them.
 * What: the first time an element of type "WebKitWebAudioSrc" joins a bin ("bin-add-post"), its
 * type is noted; from then on "pad-push-pre" and "pad-push-list-pre" clear both flags on what that
 * element's src pad (its ghost pad) pushes. Other pads cost a pointer read and a compare. A WebKit
 * that no longer sets the flags leaves it nothing to do. LOG lines (category nattercamfix) count
 * the buffers it clears.
 *
 * Video readback. Why: a page that draws a <video> onto a 2D canvas and reads it back
 * (drawImage, then getImageData: how WhatsApp makes a video's thumbnail) got transparent black or
 * leftover memory. WebKit's GL video sink holds DMA-BUF frames (or GL textures imported from them),
 * whether vah264dec or a software decoder made them, and WebKit's GStreamerVideoFrameConverter
 * turns one into system memory with "[glupload !] glcolorconvert ! gldownload ! videoconvert".
 * There the frame is an external-OES texture, and glcolorconvert hands it on as it is whenever
 * downstream accepts it; gldownload (GStreamer 1.28.2) accepts any texture target, then can't
 * map an external-OES one ("Cannot map External OES textures"), so the frame comes out empty.
 * GStreamer 1.28.10 fixed it in gldownload ("gldownload: Request 2D texture target upstream").
 * Playback isn't affected: on screen, frames go to the compositor without a gldownload. A limit
 * it can't lift: WebKit gives a conversion 200 ms, and a fresh converter's first 4K frame can take
 * longer (blank that once; later reads take under 100 ms).
 * What: on "bin-add-post", a "gldownload" added to one of the converter's pipelines (named
 * "video-frame-converter-dmabuf" and "video-frame-converter-gl" in WebKit 2.52) gets a probe on
 * its sink pad that takes external-OES out of its answer to a caps query, keeping 2D, as
 * 1.28.10 does. glcolorconvert then converts to a 2D texture on the GPU, which gldownload maps.
 * Caps that offer no external-OES (a GStreamer with the fix) are left as they are. One INFO
 * line per gldownload it watches.
 *
 * Video frames on screen. Why: with a hardware decoder (vah264dec) WebKit's GL video sink takes
 * frames as DMA-BUF, and WebKit 2.52 then keeps only their file descriptors for the compositor, not
 * the GstBuffer: when the next frame comes it lets go of the old one, and the decoder's pool hands
 * that surface out again while the compositor may still draw it. A redraw in between (the page
 * animating something else, such as a status's progress bar) shows the frame decoded into it, about
 * half a second ahead, for one refresh: the picture jumps forward and back, a shake. Seen in a lab
 * as a frame 15 ahead about once every two minutes of a 720x1280 video. WebKit 2.54 keeps the frame
 * itself on every path (CoordinatedPlatformLayerBufferVideo).
 * What: an "appsink" joining WebKit's GL video sink ("WebKitGLVideoSink") gets a probe on its sink
 * pad that, while its caps are DMA-BUF and its frames come from the VA decoders' pool ("GstVaPool",
 * which makes a new surface whenever none is free), keeps a reference to each frame until a quarter
 * of a second after it left the screen (always the last two, never more than 16), so a surface goes
 * back to the decoder only when no redraw can still show it; a timer lets go of the rest a quarter
 * of a second after a video pauses or ends. A frame comes to the sink before its time and waits
 * there, so one leaves the screen when the frame after next comes. The pool grows by as many
 * surfaces (about 1.4 MB each at 720x1280, 3 MB at 1080p). Other DMA-BUF pools can be fixed in size
 * (the V4L2 stateless decoders on ARM boards), where keeping frames could starve the decoder, so
 * they're left alone, as are GL textures, which WebKit keeps itself. From WebKit 2.54 on (as
 * webkit_get_major_version() and webkit_get_minor_version() in the process say) nothing is kept.
 * INFO lines: the WebKit version found, one per sink it looks at, one per switch to or from DMA-BUF
 * caps, and one per change of the pool frames come from (looked at afresh after caps).
 *
 * Elsewhere the tracer only looks.
 *
 * Use: Natter (natter/gstfix.py) puts the folder holding libnattercamfix.so first in
 * GST_PLUGIN_PATH(_1_0) and "nattercamfix" in GST_TRACERS before WebKit starts; WebKit's sandbox
 * passes both on to its web processes. Native installs with GStreamer >= 1.28 only.
 *
 * Build: install.sh and meson.build do it; by hand:
 *   cc -shared -fPIC -O2 -Wall -o libnattercamfix.so nattercamfix.c \
 *       $(pkg-config --cflags --libs gstreamer-1.0)
 * Check: GST_TRACERS=nattercamfix GST_DEBUG=nattercamfix:4 GST_PLUGIN_PATH=<its folder> ...
 *   (nattercamfix:6 adds a line per Web Audio buffer cleared and per caps answer it narrows)
 */
#include <dlfcn.h>
#include <string.h>

#include <gst/gst.h>

#ifndef NATTER_VERSION
#define NATTER_VERSION "0.1.0"
#endif
#ifndef PACKAGE
#define PACKAGE "natter"   /* GST_PLUGIN_DEFINE wants it: the plugin's source module */
#endif

GST_DEBUG_CATEGORY_STATIC (natter_cam_fix_debug);
#define GST_CAT_DEFAULT natter_cam_fix_debug

/* What WebKit's GStreamerCapturer::makeElement puts in its pipeline's name. */
#define CAPTURE_PIPELINE_MARK "_capturer_pipeline"
/* The type of WebKit's Web Audio source (WebKitWebAudioSourceGStreamer.cpp). */
#define WEB_AUDIO_SRC_TYPE "WebKitWebAudioSrc"
/* What WebKit's GStreamerVideoFrameConverter (2.52.6) names its GL pipelines:
 * "video-frame-converter-dmabuf" and "video-frame-converter-gl". */
#define CONVERTER_PIPELINE_MARK "video-frame-converter-"
#define GL_MEMORY "memory:GLMemory"
/* WebKit's GL video sink (GLVideoSinkGStreamer.cpp): its type, and its factory's name. */
#define GL_VIDEO_SINK_TYPE "WebKitGLVideoSink"
#define GL_VIDEO_SINK_FACTORY "webkitglvideosink"
#define DMABUF_MEMORY "memory:DMABuf"
/* The first WebKit that keeps the frame itself, as (major << 16) | minor. */
#define WEBKIT_KEEPS_FRAMES ((2 << 16) | 54)
/* The VA decoders' buffer pool (gst-libs/gst/va/gstvapool.c). */
#define VA_POOL_TYPE "GstVaPool"
/* Frames kept on the sink: the last HELD_MIN always, an older one until HELD_FOR after it left the
 * screen, never more than HELD_MAX. HELD_MIN stays 2: held_frames_trim() goes by the frame two
 * after the oldest, and with fewer the timer would find nothing to let go of, again and again. */
#define HELD_MIN 2
#define HELD_MAX 16
#define HELD_FOR (250 * GST_MSECOND)

#define NATTER_TYPE_CAM_FIX (natter_cam_fix_get_type ())
G_DECLARE_FINAL_TYPE (NatterCamFix, natter_cam_fix, NATTER, CAM_FIX, GstTracer)

struct _NatterCamFix
{
  GstTracer parent;
  /* WebKitWebAudioSrc's type, once one has joined a bin; 0 until then. WebKit registers it when
   * it makes the first one, after this tracer starts. Set once, before that element streams. */
  GType web_audio_src;
};

G_DEFINE_TYPE (NatterCamFix, natter_cam_fix, GST_TYPE_TRACER)

/* The name of the pipeline `object` is in (or is), if WebKit's capturer made it; else NULL.
 * Free with g_free. */
static gchar *
capture_pipeline_name (GstObject * object)
{
  GstObject *top = gst_object_ref (object), *parent;
  gchar *name = NULL;

  while ((parent = gst_object_get_parent (top)) != NULL) {
    gst_object_unref (top);
    top = parent;
  }
  if (GST_IS_PIPELINE (top)) {
    name = gst_object_get_name (top);
    if (name == NULL || strstr (name, CAPTURE_PIPELINE_MARK) == NULL)
      g_clear_pointer (&name, g_free);
  }
  gst_object_unref (top);
  return name;
}

static gboolean
is_factory (GstElement * element, const char * name)
{
  GstElementFactory *factory = gst_element_get_factory (element);

  return factory != NULL
      && g_strcmp0 (gst_plugin_feature_get_name (GST_PLUGIN_FEATURE (factory)), name) == 0;
}

static gboolean
is_videorate (GstElement * element)
{
  return is_factory (element, "videorate");
}

/* Gives one videorate the settings; quiet when it already has them. */
static void
fix_videorate (GstElement * videorate, const gchar * pipeline)
{
  GObjectClass *klass = G_OBJECT_GET_CLASS (videorate);
  gboolean skip = FALSE, drop = FALSE;
  guint64 period = 0;

  /* All three exist since GStreamer 1.16; Natter only loads this on 1.28 and newer. */
  if (!g_object_class_find_property (klass, "skip-to-first")
      || !g_object_class_find_property (klass, "drop-only")
      || !g_object_class_find_property (klass, "average-period"))
    return;
  g_object_get (videorate, "skip-to-first", &skip, "drop-only", &drop,
      "average-period", &period, NULL);
  if (skip && drop && period == 1)
    return;
  g_object_set (videorate, "skip-to-first", TRUE, "drop-only", TRUE,
      "average-period", (guint64) 1, NULL);
  GST_INFO_OBJECT (videorate, "in %s: set skip-to-first=true, drop-only=true, average-period=1 "
      "(were %s, %s, %" G_GUINT64_FORMAT ")", pipeline, skip ? "true" : "false",
      drop ? "true" : "false", period);
}

/* Every videorate inside `bin`, at any depth. */
static void
fix_videorates_in (GstBin * bin, const gchar * pipeline)
{
  GstIterator *it = gst_bin_iterate_recurse (bin);
  GValue item = G_VALUE_INIT;
  gboolean done = FALSE;

  while (!done) {
    switch (gst_iterator_next (it, &item)) {
      case GST_ITERATOR_OK:
        if (is_videorate (g_value_get_object (&item)))
          fix_videorate (g_value_get_object (&item), pipeline);
        g_value_reset (&item);
        break;
      case GST_ITERATOR_RESYNC:      /* the bin changed: start over (fixing again is a no-op) */
        gst_iterator_resync (it);
        break;
      default:                 /* GST_ITERATOR_DONE or GST_ITERATOR_ERROR */
        done = TRUE;
        break;
    }
  }
  g_value_unset (&item);
  gst_iterator_free (it);
}

/* Clears the gap marks on one buffer from WebKit's Web Audio source. Its data is silence anyway.
 * In place, as WebKit's own OpenMAX quirk did, even when the buffer isn't writable: a copy would
 * cost a buffer per block, and this hook can't hand one on. Nothing else holds these buffers here
 * (the appsrc passes on its only reference), and clearing GAP only takes away a hint that the
 * data may be skipped, so whoever else might hold one would still see the same silence. */
static inline void
clear_gap (GstPad * pad, GstBuffer * buffer)
{
  if (!GST_BUFFER_FLAG_IS_SET (buffer, GST_BUFFER_FLAG_GAP)
      && !GST_BUFFER_FLAG_IS_SET (buffer, GST_BUFFER_FLAG_DROPPABLE))
    return;
  GST_BUFFER_FLAG_UNSET (buffer, GST_BUFFER_FLAG_GAP);
  GST_BUFFER_FLAG_UNSET (buffer, GST_BUFFER_FLAG_DROPPABLE);
  GST_LOG_OBJECT (pad, "cleared gap and droppable on a silent buffer, pts %" GST_TIME_FORMAT,
      GST_TIME_ARGS (GST_BUFFER_PTS (buffer)));
}

/* Whether `pad` belongs to WebKit's Web Audio source: its only pad is its src ghost pad. Runs on
 * every push, so a pointer read and a compare. */
static inline gboolean
is_web_audio_src_pad (GObject * self, GstPad * pad)
{
  GstObject *parent = GST_OBJECT_PARENT (pad);

  return parent != NULL && G_OBJECT_TYPE (parent) == ((NatterCamFix *) self)->web_audio_src;
}

static void
pad_push_pre (GObject * self, GstClockTime ts, GstPad * pad, GstBuffer * buffer)
{
  if (G_LIKELY (!is_web_audio_src_pad (self, pad)) || buffer == NULL)
    return;
  clear_gap (pad, buffer);
}

static void
pad_push_list_pre (GObject * self, GstClockTime ts, GstPad * pad, GstBufferList * list)
{
  guint i, n;

  if (G_LIKELY (!is_web_audio_src_pad (self, pad)) || list == NULL)
    return;
  n = gst_buffer_list_length (list);
  for (i = 0; i < n; i++)
    clear_gap (pad, gst_buffer_list_get (list, i));
}

/* Notes WebKitWebAudioSrc's type the first time one joins a bin (AudioDestinationGStreamer adds
 * it to its pipeline before it streams). */
static void
note_web_audio_src (NatterCamFix * self, GstElement * element)
{
  if (G_LIKELY (self->web_audio_src != 0)
      || strcmp (G_OBJECT_TYPE_NAME (element), WEB_AUDIO_SRC_TYPE) != 0)
    return;
  self->web_audio_src = G_OBJECT_TYPE (element);
  GST_INFO_OBJECT (element, "found WebKit's Web Audio source: clearing its gap marks");
}

/* Blob video playback. Why: WhatsApp Web plays videos from blob: URLs. WebKitGTK's
 * MediaPlayerPrivateGStreamer disables on-disk download buffering on blob: URIs and falls back to
 * queue2's 2 MiB in-memory ring buffer. Because webkitwebsrc feeds a RAM-backed blob: faster than
 * qtdemux/h264parse consumes it, queue2 wraps its ring buffer on videos over 2 MiB and overwrites
 * unread bytes at the start of the stream, producing macroblock corruption and 0-1 FPS stalls
 * ("skipping leftover AVC data"). Keeping download=TRUE and ring-buffer-max-size=0 on
 * uridecodebin3/urisourcebin for blob: URIs lets GStreamer use downloadbuffer instead (the same
 * path WebKitGTK already uses for http:/https: videos, whose temp file is removed on close). */
static void
fix_blob_buffering (GObject * object)
{
  GObjectClass *klass = G_OBJECT_GET_CLASS (object);
  gboolean has_download = g_object_class_find_property (klass, "download") != NULL;
  gboolean has_ring = g_object_class_find_property (klass, "ring-buffer-max-size") != NULL;
  gchar *uri = NULL;
  gboolean download = TRUE;
  guint64 ring_size = 0;

  if (!g_object_class_find_property (klass, "uri") || (!has_download && !has_ring))
    return;
  g_object_get (object, "uri", &uri, NULL);
  if (uri == NULL || !g_str_has_prefix (uri, "blob:")) {
    g_free (uri);
    return;
  }
  g_free (uri);

  if (has_download)
    g_object_get (object, "download", &download, NULL);
  if (has_ring)
    g_object_get (object, "ring-buffer-max-size", &ring_size, NULL);
  if (download && ring_size == 0)
    return;

  if (has_download && !download && has_ring && ring_size > 0)
    g_object_set (object, "download", TRUE, "ring-buffer-max-size", (guint64) 0, NULL);
  else if (has_download && !download)
    g_object_set (object, "download", TRUE, NULL);
  else if (has_ring && ring_size > 0)
    g_object_set (object, "ring-buffer-max-size", (guint64) 0, NULL);

  GST_INFO_OBJECT (object, "blob: URI: kept download=true, ring-buffer-max-size=0 "
      "(were %s, %" G_GUINT64_FORMAT ")", download ? "true" : "false", ring_size);
}

static void
on_blob_buffering_notify (GObject * object, GParamSpec * pspec, gpointer user_data)
{
  (void) pspec;
  (void) user_data;
  fix_blob_buffering (object);
}

static void
watch_blob_buffering (GstElement * element)
{
  GObjectClass *klass;

  if (!is_factory (element, "urisourcebin") && !is_factory (element, "uridecodebin3"))
    return;
  klass = G_OBJECT_GET_CLASS (element);
  if (!g_object_class_find_property (klass, "uri"))
    return;
  if (g_signal_handler_find (element, G_SIGNAL_MATCH_FUNC, 0, 0, NULL,
          G_CALLBACK (on_blob_buffering_notify), NULL) != 0)
    return;
  g_signal_connect (element, "notify::uri", G_CALLBACK (on_blob_buffering_notify), NULL);
  if (g_object_class_find_property (klass, "download"))
    g_signal_connect (element, "notify::download", G_CALLBACK (on_blob_buffering_notify), NULL);
  if (g_object_class_find_property (klass, "ring-buffer-max-size"))
    g_signal_connect (element, "notify::ring-buffer-max-size",
        G_CALLBACK (on_blob_buffering_notify), NULL);
  fix_blob_buffering (G_OBJECT (element));
}

/* One structure of gldownload's sink caps. External-OES can't be mapped: while it is on offer, keep
 * 2D only (drop a structure that offers OES and no 2D). System memory, and caps already without
 * OES (a GStreamer with the upstream fix), are left alone. */
static gboolean
keep_mappable_target (GstCapsFeatures * features, GstStructure * s, gpointer data)
{
  const GValue *target;
  GValue oes = G_VALUE_INIT, two_d = G_VALUE_INIT;
  gboolean keep = TRUE;

  if (features == NULL || gst_caps_features_is_any (features)
      || !gst_caps_features_contains (features, GL_MEMORY))
    return TRUE;
  g_value_init (&two_d, G_TYPE_STRING);
  g_value_set_static_string (&two_d, "2D");
  target = gst_structure_get_value (s, "texture-target");
  if (target == NULL) {                         /* any target: OES included */
    gst_structure_set_value (s, "texture-target", &two_d);
  } else {
    g_value_init (&oes, G_TYPE_STRING);
    g_value_set_static_string (&oes, "external-oes");
    if (gst_value_can_intersect (target, &oes)) {
      if (gst_value_can_intersect (target, &two_d))
        gst_structure_set_value (s, "texture-target", &two_d);
      else
        keep = FALSE;
    }
    g_value_unset (&oes);
  }
  g_value_unset (&two_d);
  return keep;
}

/* After gldownload's sink pad has answered a caps query: the answer without external-OES. */
static GstPadProbeReturn
converter_download_caps (GstPad * pad, GstPadProbeInfo * info, gpointer data)
{
  GstQuery *query = GST_PAD_PROBE_INFO_QUERY (info);
  GstCaps *offered = NULL, *mappable;

  if (GST_QUERY_TYPE (query) != GST_QUERY_CAPS)
    return GST_PAD_PROBE_OK;
  gst_query_parse_caps_result (query, &offered);
  if (offered == NULL || gst_caps_is_any (offered) || gst_caps_is_empty (offered))
    return GST_PAD_PROBE_OK;
  mappable = gst_caps_copy (offered);
  gst_caps_filter_and_map_in_place (mappable, keep_mappable_target, NULL);
  if (!gst_caps_is_empty (mappable) && !gst_caps_is_equal (mappable, offered)) {
    GST_LOG_OBJECT (pad, "2D textures only: %" GST_PTR_FORMAT, mappable);
    gst_query_set_caps_result (query, mappable);
  }                                             /* else: as it was, never worse than today */
  gst_caps_unref (mappable);
  return GST_PAD_PROBE_OK;
}

/* A gldownload joining one of WebKit's converter pipelines (made named, then filled with
 * gst_bin_add_many) gets the probe for the life of that pipeline. */
static void
watch_converter_download (GstBin * bin, GstElement * element)
{
  gchar *name;
  GstPad *sink;

  if (!is_factory (element, "gldownload") || !GST_IS_PIPELINE (bin))
    return;
  name = gst_object_get_name (GST_OBJECT (bin));
  if (name != NULL && g_str_has_prefix (name, CONVERTER_PIPELINE_MARK)
      && (sink = gst_element_get_static_pad (element, "sink")) != NULL) {
    gst_pad_add_probe (sink, GST_PAD_PROBE_TYPE_QUERY_DOWNSTREAM | GST_PAD_PROBE_TYPE_PULL,
        converter_download_caps, NULL, NULL);
    gst_object_unref (sink);
    GST_INFO_OBJECT (element, "in %s: gldownload takes 2D textures only", name);
  }
  g_free (name);
}

typedef struct
{
  GstBuffer *buffer;
  GstClockTime came;            /* on the system clock */
} HeldFrame;

typedef struct
{
  gint refs;                    /* atomic: the probe's, and each timer's */
  GMutex lock;
  GQueue frames;                /* HeldFrame *, oldest first */
  gboolean dmabuf;              /* the sink's caps are DMA-BUF */
  GType source;                 /* the last frame's pool type (0: none), G_TYPE_NONE: not yet */
  gboolean gone;                /* the probe was removed */
  GstClock *clock;              /* the system clock: arrival times and the timer */
  GstClockID timer;             /* a pending trim, or NULL */
} HeldFrames;

static void
held_frame_free (gpointer data)
{
  HeldFrame *frame = data;

  gst_buffer_unref (frame->buffer);
  g_free (frame);
}

static HeldFrames *
held_frames_ref (HeldFrames * held)
{
  g_atomic_int_inc (&held->refs);
  return held;
}

static void
held_frames_unref (gpointer data)
{
  HeldFrames *held = data;

  if (!g_atomic_int_dec_and_test (&held->refs))
    return;
  g_queue_clear_full (&held->frames, held_frame_free);
  gst_object_unref (held->clock);
  g_mutex_clear (&held->lock);
  g_free (held);
}

/* Lets go of the oldest frames that are done with. With the lock held. A frame comes to the sink
 * before its time and waits there, so the newest is usually still to be shown: the oldest left the
 * screen when the one after it was shown, which was when the frame after that one came. */
static void
held_frames_trim (HeldFrames * held, GstClockTime now)
{
  HeldFrame *after_next;

  while (held->frames.length > HELD_MIN) {
    after_next = g_queue_peek_nth (&held->frames, 2);
    if (held->frames.length <= HELD_MAX
        && (after_next == NULL || now - after_next->came < HELD_FOR))
      break;
    held_frame_free (g_queue_pop_head (&held->frames));
  }
}

static gboolean held_frames_due (GstClock * clock, GstClockTime time, GstClockID id,
    gpointer data);

/* With the lock held: when more than HELD_MIN are kept and no timer is pending, a timer for
 * HELD_FOR after the newest came, when all but the last HELD_MIN are done with, so a video that
 * pauses or ends lets go of them too. While frames keep coming they trim as they come, and the
 * timer fires about four times a second. */
static void
held_frames_schedule (HeldFrames * held)
{
  HeldFrame *newest;

  if (held->timer != NULL || held->gone || held->frames.length <= HELD_MIN)
    return;
  newest = g_queue_peek_tail (&held->frames);
  held->timer = gst_clock_new_single_shot_id (held->clock, newest->came + HELD_FOR);
  /* The timer's reference on `held` goes with the timer (GStreamer calls held_frames_unref when
   * it frees it), whether it fires or is unscheduled. The system clock fails only when it can't
   * start its thread, after taking the timer's data: then our unref frees the timer and that. */
  if (gst_clock_id_wait_async (held->timer, held_frames_due, held_frames_ref (held),
          held_frames_unref) != GST_CLOCK_OK) {
    gst_clock_id_unref (held->timer);
    held->timer = NULL;
  }
}

/* On the system clock's thread. */
static gboolean
held_frames_due (GstClock * clock, GstClockTime time, GstClockID id, gpointer data)
{
  HeldFrames *held = data;

  g_mutex_lock (&held->lock);
  if (held->timer == id) {      /* else unscheduled since: the probe is gone */
    gst_clock_id_unref (held->timer);
    held->timer = NULL;
    held_frames_trim (held, gst_clock_get_time (clock));
    held_frames_schedule (held);
  }
  g_mutex_unlock (&held->lock);
  return TRUE;
}

/* The probe was removed (its pad is going): let go of everything. */
static void
held_frames_gone (gpointer data)
{
  HeldFrames *held = data;

  g_mutex_lock (&held->lock);
  held->gone = TRUE;
  if (held->timer != NULL) {
    gst_clock_id_unschedule (held->timer);
    gst_clock_id_unref (held->timer);
    held->timer = NULL;
  }
  g_queue_clear_full (&held->frames, held_frame_free);
  g_mutex_unlock (&held->lock);
  held_frames_unref (held);
}

/* Whether `buffer` comes from the VA decoders' pool, which makes a new surface whenever none is
 * free. Other decoders' DMA-BUF pools can be fixed in size (the V4L2 stateless ones on ARM
 * boards): there, keeping frames could leave the decoder waiting for a buffer that never comes. */
static gboolean
from_growing_pool (GstBuffer * buffer)
{
  return buffer->pool != NULL && strcmp (G_OBJECT_TYPE_NAME (buffer->pool), VA_POOL_TYPE) == 0;
}

/* A frame came: keep it if it's from the VA pool, and let go of the older ones done with. */
static void
held_frames_add (HeldFrames * held, GstPad * pad, GstBuffer * buffer, GstClockTime now)
{
  HeldFrame *frame;
  gboolean keep = from_growing_pool (buffer);
  GType source = buffer->pool != NULL ? G_OBJECT_TYPE (buffer->pool) : 0;

  if (source != held->source) {
    held->source = source;
    GST_INFO_OBJECT (pad, "frames from %s: %s", source != 0 ? g_type_name (source) : "no pool",
        keep ? "keeping each a little longer" : "keeping none");
  }
  if (keep) {
    frame = g_new (HeldFrame, 1);
    frame->buffer = gst_buffer_ref (buffer);
    frame->came = now;
    g_queue_push_tail (&held->frames, frame);
  }
  held_frames_trim (held, now);
  held_frames_schedule (held);
}

/* On the sink pad of the appsink in WebKit's GL video sink: buffers, buffer lists and caps. */
static GstPadProbeReturn
hold_frames (GstPad * pad, GstPadProbeInfo * info, gpointer data)
{
  HeldFrames *held = data;
  GstClockTime now = gst_clock_get_time (held->clock);
  GstBufferList *list;
  GstEvent *event;
  GstCaps *caps = NULL;
  GstCapsFeatures *features;
  gboolean dmabuf;
  guint i, n;

  g_mutex_lock (&held->lock);
  if (info->type & GST_PAD_PROBE_TYPE_EVENT_DOWNSTREAM) {
    event = GST_PAD_PROBE_INFO_EVENT (info);
    if (GST_EVENT_TYPE (event) == GST_EVENT_CAPS) {
      gst_event_parse_caps (event, &caps);
      features = caps != NULL && gst_caps_get_size (caps) > 0
          ? gst_caps_get_features (caps, 0) : NULL;
      dmabuf = features != NULL && gst_caps_features_contains (features, DMABUF_MEMORY);
      if (dmabuf != held->dmabuf)
        GST_INFO_OBJECT (pad, "%s: %" GST_PTR_FORMAT,
            dmabuf ? "DMA-BUF frames" : "not DMA-BUF: keeping none", caps);
      held->dmabuf = dmabuf;
      held->source = G_TYPE_NONE;
      if (!dmabuf)
        g_queue_clear_full (&held->frames, held_frame_free);
    }
  } else if (held->dmabuf && (info->type & GST_PAD_PROBE_TYPE_BUFFER)) {
    held_frames_add (held, pad, GST_PAD_PROBE_INFO_BUFFER (info), now);
  } else if (held->dmabuf && (info->type & GST_PAD_PROBE_TYPE_BUFFER_LIST)) {
    list = GST_PAD_PROBE_INFO_BUFFER_LIST (info);
    n = gst_buffer_list_length (list);
    for (i = 0; i < n; i++)
      held_frames_add (held, pad, gst_buffer_list_get (list, i), now);
  }
  g_mutex_unlock (&held->lock);
  return GST_PAD_PROBE_OK;
}

/* The version of the WebKit the tracer is in, as (major << 16) | minor, from WebKit's own
 * webkit_get_major_version() and webkit_get_minor_version(); 0 outside WebKit. */
static guint
webkit_version (void)
{
  static gsize found = 0;       /* the version + 1, once looked up */
  void *self;
  guint (*major) (void) = NULL, (*minor) (void) = NULL;
  gsize version = 0;

  if (g_once_init_enter (&found)) {
    if ((self = dlopen (NULL, RTLD_LAZY)) != NULL) {
      *(void **) &major = dlsym (self, "webkit_get_major_version");
      *(void **) &minor = dlsym (self, "webkit_get_minor_version");
      if (major != NULL && minor != NULL)
        version = (major () << 16) | minor ();
      dlclose (self);
    }
    if (version != 0)
      GST_INFO ("in WebKit %u.%u", (guint) (version >> 16), (guint) (version & 0xffff));
    g_once_init_leave (&found, version + 1);
  }
  return found - 1;
}

/* The appsink joining WebKit's GL video sink gets the probe for its life, before WebKit 2.54. */
static void
watch_video_sink (GstBin * bin, GstElement * element)
{
  HeldFrames *held;
  GstPad *sink;
  guint webkit;

  if (!is_factory (element, "appsink")
      || (strcmp (G_OBJECT_TYPE_NAME (bin), GL_VIDEO_SINK_TYPE) != 0
          && !is_factory (GST_ELEMENT (bin), GL_VIDEO_SINK_FACTORY)))
    return;
  if ((webkit = webkit_version ()) >= WEBKIT_KEEPS_FRAMES) {
    GST_INFO_OBJECT (element, "in WebKit %u.%u's GL video sink, which keeps its frames itself",
        webkit >> 16, webkit & 0xffff);
    return;
  }
  if ((sink = gst_element_get_static_pad (element, "sink")) == NULL)
    return;
  held = g_new0 (HeldFrames, 1);
  held->refs = 1;
  g_mutex_init (&held->lock);
  g_queue_init (&held->frames);
  held->source = G_TYPE_NONE;
  held->clock = gst_system_clock_obtain ();
  gst_pad_add_probe (sink, GST_PAD_PROBE_TYPE_BUFFER | GST_PAD_PROBE_TYPE_BUFFER_LIST
      | GST_PAD_PROBE_TYPE_EVENT_DOWNSTREAM, hold_frames, held, held_frames_gone);
  gst_object_unref (sink);
  GST_INFO_OBJECT (element, "in WebKit's GL video sink: keeping DMA-BUF frames until shown");
}

/* gst_bin_add() returned. WebKit builds its converter (videoconvert ! videorate) in a bin of its
 * own and adds that bin to the capture pipeline afterwards, so the videorate is usually found when
 * its bin joins the pipeline; one added straight into a capture pipeline is handled too. No lock
 * is held here. */
static void
bin_add_post (GObject * self, GstClockTime ts, GstBin * bin, GstElement * element,
    gboolean result)
{
  gchar *pipeline;

  if (!result || element == NULL)
    return;
  note_web_audio_src ((NatterCamFix *) self, element);
  watch_blob_buffering (element);
  watch_converter_download (bin, element);
  watch_video_sink (bin, element);
  pipeline = capture_pipeline_name (GST_OBJECT (bin));
  if (pipeline == NULL)
    return;
  if (GST_IS_BIN (element))
    fix_videorates_in (GST_BIN (element), pipeline);
  else if (is_videorate (element))
    fix_videorate (element, pipeline);
  g_free (pipeline);
}

static void
natter_cam_fix_class_init (NatterCamFixClass * klass)
{
}

static void
natter_cam_fix_init (NatterCamFix * self)
{
  gst_tracing_register_hook (GST_TRACER (self), "bin-add-post", G_CALLBACK (bin_add_post));
  gst_tracing_register_hook (GST_TRACER (self), "pad-push-pre", G_CALLBACK (pad_push_pre));
  gst_tracing_register_hook (GST_TRACER (self), "pad-push-list-pre",
      G_CALLBACK (pad_push_list_pre));
  GST_DEBUG ("watching for WebKit's camera videorate, Web Audio source, video readback "
      "gldownload and video sink");
}

static gboolean
plugin_init (GstPlugin * plugin)
{
  GST_DEBUG_CATEGORY_INIT (natter_cam_fix_debug, "nattercamfix", 0,
      "Natter: settings for WebKit's camera videorate, gap marks on its Web Audio, "
      "2D textures for its video readback, frames kept for its video sink");
  return gst_tracer_register (plugin, "nattercamfix", NATTER_TYPE_CAM_FIX);
}

GST_PLUGIN_DEFINE (GST_VERSION_MAJOR, GST_VERSION_MINOR, nattercamfix,
    "Natter: unfreezes WebKit's camera capture on GStreamer 1.28 and newer, stops its Web Audio "
    "clicking after silence, lets pages read back video drawn onto a canvas and keeps video "
    "frames until shown", plugin_init,
    NATTER_VERSION, "GPL", "Natter", "https://github.com/Officialbabs/natter")
