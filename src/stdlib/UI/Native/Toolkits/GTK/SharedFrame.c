/* Shared frame views of the GTK toolkit (SharedFrame.h): frames another
 * process renders, received as dma-bufs over the BTF1 datagram socket
 * (Linux/DmaBufReceiver.h) and shown as GDK dma-buf textures in a picture
 * inside a GtkGraphicsOffload, which hands them to the compositor on a
 * subsurface of their own when it can and composes them with GTK's
 * renderer when it cannot. */
#include "Gtk.h"
#include <errno.h>
#include <endian.h>
#include <linux/dma-buf.h>
#include <poll.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wpedantic"
#include <glib-unix.h>
#pragma GCC diagnostic pop
/* The receiver's own code, compiled here so that it stays inside the module. */
#pragma GCC visibility push(hidden)
#include "../../Linux/DmaBufReceiver.c"
#pragma GCC visibility pop

enum { HELD_LIMIT = 2 };

typedef struct Frame {
	unsigned int id;
	BtrcShimControl* control;
	GtkWidget* picture;
	BtrcDmaBufReceiver* receiver;
	guint watch;
	bool announcing;
	unsigned int window;
	unsigned int announcements;
	BtrcDmaBufFrame held[HELD_LIMIT];
	int heldCount;
	int width;
	int height;
} Frame;

static void queueWake(Frame* frame) {
	if (frame->window == 0 || frame->announcements == 0) { return; }
	BtrcShimEvent event = {0};
	event.type = BTRC_SHIM_EVENT_CONTROL_ACTIVATED;
	event.window = frame->window;
	event.control = frame->id;
	btrcGtkPush(&event, NULL);
}

static gboolean onReadable(gint descriptor, GIOCondition condition, gpointer data);

static void unwatch(Frame* frame) {
	if (frame->watch != 0) {
		g_source_remove(frame->watch);
		frame->watch = 0;
	}
}

/* Read ahead for the handler: count each valid datagram once and hold its
 * frame. With the hold full the socket is left alone, so the kernel's queue
 * fills and the producer's send fails until a frame is presented. */
static void collect(Frame* frame) {
	if (!frame->announcing || frame->receiver == NULL) { return; }
	for (int refused = 0; frame->heldCount < HELD_LIMIT && refused < 64;) {
		int taken = btrcDmaBufTake(frame->receiver, &frame->held[frame->heldCount]);
		if (taken == 0) { break; }
		if (taken < 0) {
			refused++;
			continue;
		}
		frame->heldCount++;
		frame->announcements++;
	}
	if (frame->heldCount < HELD_LIMIT && frame->watch == 0) { frame->watch = g_unix_fd_add(btrcDmaBufDescriptor(frame->receiver), G_IO_IN, onReadable, frame); }
	else if (frame->heldCount >= HELD_LIMIT) { unwatch(frame); }
}

static gboolean onReadable(gint descriptor, GIOCondition condition, gpointer data) {
	Frame* frame = data;
	(void)descriptor;
	(void)condition;
	frame->watch = 0;
	collect(frame);
	queueWake(frame);
	return G_SOURCE_REMOVE;
}

static void releaseFrame(gpointer data) {
	BtrcDmaBufFrame* packet = data;
	btrcDmaBufRelease(packet);
	g_free(packet);
}

/* GDK borrows the descriptors until the last reference to the texture goes. */
static bool show(Frame* frame, BtrcDmaBufFrame* packet) {
	const BtrcDmaBufHeader* header = &packet->header;
	GdkDisplay* display = gtk_widget_get_display(frame->picture);
	GdkDmabufTextureBuilder* builder = gdk_dmabuf_texture_builder_new();
	gdk_dmabuf_texture_builder_set_display(builder, display);
	gdk_dmabuf_texture_builder_set_width(builder, header->width);
	gdk_dmabuf_texture_builder_set_height(builder, header->height);
	gdk_dmabuf_texture_builder_set_fourcc(builder, header->fourcc);
	gdk_dmabuf_texture_builder_set_modifier(builder, header->modifier);
	gdk_dmabuf_texture_builder_set_n_planes(builder, header->planes);
	for (uint32_t plane = 0; plane < header->planes && plane < 4; plane++) {
		gdk_dmabuf_texture_builder_set_fd(builder, plane, packet->fd[plane]);
		gdk_dmabuf_texture_builder_set_stride(builder, plane, header->plane[plane].stride);
		gdk_dmabuf_texture_builder_set_offset(builder, plane, header->plane[plane].offset);
	}
	BtrcDmaBufFrame* owner = g_memdup2(packet, sizeof *packet);
	for (int plane = 0; plane < 4; plane++) { packet->fd[plane] = -1; }
	GError* error = NULL;
	GdkTexture* texture = gdk_dmabuf_texture_builder_build(builder, releaseFrame, owner, &error);
	g_object_unref(builder);
	if (texture == NULL) {
		btrcGtkFail(error != NULL ? error->message : "GDK cannot import the frame");
		g_clear_error(&error);
		releaseFrame(owner);
		return false;
	}
	gtk_picture_set_paintable(GTK_PICTURE(frame->picture), GDK_PAINTABLE(texture));
	g_object_unref(texture);
	frame->width = (int)header->width;
	frame->height = (int)header->height;
	return true;
}

static void disconnect(Frame* frame) {
	unwatch(frame);
	if (frame->receiver != NULL) {
		btrcDmaBufDisconnect(frame->receiver);
		frame->receiver = NULL;
	}
	while (frame->heldCount > 0) { btrcDmaBufRelease(&frame->held[--frame->heldCount]); }
	frame->announcements = 0;
	gtk_picture_set_paintable(GTK_PICTURE(frame->picture), NULL);
	frame->width = 0;
	frame->height = 0;
}

static void release(void* state) {
	Frame* frame = state;
	disconnect(frame);
	free(frame);
}

static const char* transport(void) { return "dmabuf"; }

static BtrcShimControl* create(unsigned int id) {
	Frame* frame = calloc(1, sizeof *frame);
	if (frame == NULL) { return NULL; }
	frame->id = id;
	frame->picture = gtk_picture_new();
	gtk_picture_set_content_fit(GTK_PICTURE(frame->picture), GTK_CONTENT_FIT_CONTAIN);
	gtk_picture_set_can_shrink(GTK_PICTURE(frame->picture), TRUE);
	gtk_widget_set_can_target(frame->picture, FALSE);
	GtkWidget* offload = gtk_graphics_offload_new(frame->picture);
	gtk_widget_set_can_target(offload, FALSE);
	frame->control = btrcGtkControlNew(id, offload);
	if (frame->control == NULL) {
		free(frame);
		return NULL;
	}
	btrcGtkControlOnDestroy(frame->control, release, frame);
	return frame->control;
}

static const char* listenFor(BtrcShimControl* control, int producerPid) {
	Frame* frame = btrcGtkControlState(control);
	if (frame == NULL) { return NULL; }
	disconnect(frame);
	frame->receiver = btrcDmaBufListen(producerPid);
	if (frame->receiver == NULL) { return NULL; }
	collect(frame);
	return btrcDmaBufAddress(frame->receiver);
}

static void frameDisconnect(BtrcShimControl* control) {
	Frame* frame = btrcGtkControlState(control);
	if (frame != NULL) { disconnect(frame); }
}

/* A frame the handler was told about is shown before a newer one. While
 * announcing, every frame passes through the hold so each is counted. */
static bool present(BtrcShimControl* control) {
	Frame* frame = btrcGtkControlState(control);
	if (frame == NULL || frame->receiver == NULL) { return false; }
	BtrcDmaBufFrame packet;
	collect(frame);
	if (frame->heldCount > 0) {
		packet = frame->held[0];
		frame->heldCount--;
		for (int index = 0; index < frame->heldCount; index++) { frame->held[index] = frame->held[index + 1]; }
		collect(frame);
	} else if (frame->announcing || btrcDmaBufTake(frame->receiver, &packet) != 1) {
		return false;
	}
	bool shown = show(frame, &packet);
	btrcDmaBufRelease(&packet);
	queueWake(frame);
	return shown;
}

static void announce(BtrcShimControl* control, bool announcing, unsigned int window) {
	Frame* frame = btrcGtkControlState(control);
	if (frame == NULL) { return; }
	frame->window = announcing ? window : 0;
	if (announcing != frame->announcing) {
		frame->announcing = announcing;
		if (!announcing) {
			frame->announcements = 0;
			unwatch(frame);
			return;
		}
	}
	collect(frame);
	queueWake(frame);
}

static bool takeAnnouncement(BtrcShimControl* control) {
	Frame* frame = btrcGtkControlState(control);
	if (frame == NULL) { return false; }
	collect(frame);
	if (frame->announcements == 0) { return false; }
	frame->announcements--;
	return true;
}

static int width(BtrcShimControl* control) {
	Frame* frame = btrcGtkControlState(control);
	return frame == NULL ? 0 : frame->width;
}

static int height(BtrcShimControl* control) {
	Frame* frame = btrcGtkControlState(control);
	return frame == NULL ? 0 : frame->height;
}

const BtrcShimSharedFrameFamily btrcGtkSharedFrameFamily = {
	.size = sizeof(BtrcShimSharedFrameFamily),
	.frameTransport = transport,
	.frameCreate = create,
	.frameListen = listenFor,
	.frameDisconnect = frameDisconnect,
	.framePresent = present,
	.frameAnnounce = announce,
	.frameTakeAnnouncement = takeAnnouncement,
	.frameWidth = width,
	.frameHeight = height,
};
