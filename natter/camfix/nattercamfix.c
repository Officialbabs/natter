/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * nattercamfix: a GStreamer tracer with three fixes for WebKitGTK: it unfreezes the camera on
 * GStreamer >= 1.28, it stops Web Audio's sound clicking after silence on WebKit < 2.54.2, and it
 * lets a page read back the pixels of a video drawn onto a canvas.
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
  GST_DEBUG ("watching for WebKit's camera videorate, Web Audio source and video readback "
      "gldownload");
}

static gboolean
plugin_init (GstPlugin * plugin)
{
  GST_DEBUG_CATEGORY_INIT (natter_cam_fix_debug, "nattercamfix", 0,
      "Natter: settings for WebKit's camera videorate, gap marks on its Web Audio, "
      "2D textures for its video readback");
  return gst_tracer_register (plugin, "nattercamfix", NATTER_TYPE_CAM_FIX);
}

GST_PLUGIN_DEFINE (GST_VERSION_MAJOR, GST_VERSION_MINOR, nattercamfix,
    "Natter: unfreezes WebKit's camera capture on GStreamer 1.28 and newer, stops its Web Audio "
    "clicking after silence and lets pages read back video drawn onto a canvas", plugin_init,
    NATTER_VERSION, "GPL", "Natter", "https://github.com/Officialbabs/natter")
