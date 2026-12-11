#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "AndroidShimPrivate.h"
#include "../SharedFrameLayout.h"
#include "../Shim/SharedFrame.h"
#include <android/hardware_buffer.h>
#include <android/hardware_buffer_jni.h>
#include <errno.h>
#include <poll.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/epoll.h>
#include <sys/eventfd.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

typedef struct {
	int listener, peer;
	int producer, width, height;
	char address[48];
	/* Announcing. A watcher thread sleeps in `watch` on the socket the next
	 * frame arrives on, armed for one report. It only queues a wake: the
	 * application thread accepts, checks the sender, counts the frame and
	 * arms the next socket. `counted` says the connection in `peer` holds a
	 * frame that has been announced and not presented. */
	int watch, stop;
	pthread_t watcher;
	bool watching, announcing, counted;
	unsigned int id, announcements;
	atomic_uint window;
} BtrcAndroidFrame;

static void closeSocket(int *fd) {
	if (*fd >= 0) { close(*fd); *fd = -1; }
}

static void pushWake(BtrcAndroidFrame *frame) {
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = BTRC_SHIM_EVENT_CONTROL_ACTIVATED;
	event.window = atomic_load(&frame->window);
	event.control = frame->id;
	btrcAndroidPush(&event, NULL);
}

static void *watchFrames(void *data) {
	BtrcAndroidFrame *frame = data;
	for (;;) {
		struct epoll_event event;
		int count = epoll_wait(frame->watch, &event, 1, -1);
		if (count < 0 && errno == EINTR) { continue; }
		if (count <= 0 || event.data.u32 == 0) { return NULL; }
		pushWake(frame);
	}
}

static void stopWatching(BtrcAndroidFrame *frame) {
	if (!frame->watching) { return; }
	uint64_t one = 1;
	while (write(frame->stop, &one, sizeof one) < 0 && errno == EINTR) { }
	pthread_join(frame->watcher, NULL);
	closeSocket(&frame->watch);
	closeSocket(&frame->stop);
	frame->watching = false;
}

/* Arm the socket the next frame arrives on for one report. */
static void arm(BtrcAndroidFrame *frame) {
	if (!frame->watching || frame->counted) { return; }
	int fd = frame->peer >= 0 ? frame->peer : frame->listener;
	if (fd < 0) { return; }
	struct epoll_event event = {.events = EPOLLIN | EPOLLRDHUP | EPOLLONESHOT, .data.u32 = 1};
	if (epoll_ctl(frame->watch, EPOLL_CTL_MOD, fd, &event) && errno == ENOENT) { epoll_ctl(frame->watch, EPOLL_CTL_ADD, fd, &event); }
}

static void startWatching(BtrcAndroidFrame *frame) {
	if (frame->watching || !frame->announcing || frame->listener < 0) { return; }
	frame->watch = epoll_create1(EPOLL_CLOEXEC);
	frame->stop = eventfd(0, EFD_CLOEXEC);
	struct epoll_event event = {.events = EPOLLIN, .data.u32 = 0};
	if (frame->watch < 0 || frame->stop < 0 || epoll_ctl(frame->watch, EPOLL_CTL_ADD, frame->stop, &event) ||
	    pthread_create(&frame->watcher, NULL, watchFrames, frame)) {
		closeSocket(&frame->watch);
		closeSocket(&frame->stop);
		return;
	}
	frame->watching = true;
}

static void releaseFrame(void *data) {
	BtrcAndroidFrame *frame = data;
	stopWatching(frame);
	closeSocket(&frame->peer);
	closeSocket(&frame->listener);
	free(frame);
}

const char *btrcShimFrameTransport(void) { return "ahardwarebuffer"; }

BtrcShimControl *btrcShimFrameCreate(unsigned int id) {
	BtrcAndroidFrame *frame = calloc(1, sizeof *frame);
	if (!frame) { return NULL; }
	frame->listener = frame->peer = frame->watch = frame->stop = -1;
	frame->id = id;
	atomic_init(&frame->window, 0u);
	/* FRAME in Shim.java. */
	BtrcShimControl *control = btrcAndroidControlNew(12, id, "", "", false);
	if (!control) { free(frame); return NULL; }
	control->extension = frame;
	control->release = releaseFrame;
	return control;
}

void btrcShimFrameDisconnect(BtrcShimControl *control) {
	BtrcAndroidFrame *frame = control->extension;
	stopWatching(frame);
	frame->counted = false;
	frame->announcements = 0;
	closeSocket(&frame->peer);
	closeSocket(&frame->listener);
	frame->address[0] = '\0';
	frame->producer = 0;
	if (frame->width) { btrcShimPictureSet(control, NULL, 0, 0); }
	frame->width = frame->height = 0;
}

const char *btrcShimFrameListen(BtrcShimControl *control, int producer) {
	btrcShimFrameDisconnect(control);
	if (producer <= 0) { return NULL; }
	BtrcAndroidFrame *frame = control->extension;
	struct sockaddr_un address = {.sun_family = AF_UNIX};
	char *name = address.sun_path + 1; /* Abstract namespace, no file to remove. */
	memcpy(name, "btrc-frame-", 11);
	unsigned char nonce[16];
	arc4random_buf(nonce, sizeof nonce);
	const char hex[] = "0123456789abcdef";
	for (size_t i = 0; i < sizeof nonce; ++i) {
		name[11 + 2 * i] = hex[nonce[i] >> 4];
		name[12 + 2 * i] = hex[nonce[i] & 15];
	}
	size_t length = strlen(name);
	int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
	if (fd < 0) { return NULL; }
	if (bind(fd, (struct sockaddr *)&address, offsetof(struct sockaddr_un, sun_path) + 1 + length) ||
	    listen(fd, 4)) { close(fd); return NULL; }
	frame->listener = fd;
	frame->producer = producer;
	memcpy(frame->address, name, length + 1);
	startWatching(frame);
	arm(frame);
	return frame->address;
}

/* Take the next connection: 1 when it is the producer's, 0 when none waits,
 * -1 when one waited and was refused. */
static int acceptProducer(BtrcAndroidFrame *frame) {
	frame->peer = accept4(frame->listener, NULL, NULL, SOCK_NONBLOCK | SOCK_CLOEXEC);
	if (frame->peer < 0) { return errno == EAGAIN || errno == EWOULDBLOCK ? 0 : -1; }
	struct ucred credentials;
	socklen_t size = sizeof credentials;
	if (getsockopt(frame->peer, SOL_SOCKET, SO_PEERCRED, &credentials, &size) ||
	    size != sizeof credentials || credentials.pid != frame->producer) {
		closeSocket(&frame->peer);
		return -1;
	}
	return 1;
}

/* Application thread. Count the frame that waits, once, then arm the socket
 * the next one arrives on. A connection that closed without sending, or came
 * from another process, is dropped and the next one is looked at. */
static void look(BtrcAndroidFrame *frame) {
	if (!frame->announcing || frame->listener < 0) { return; }
	for (int tries = 0; !frame->counted && tries < 8; tries++) {
		if (frame->peer < 0) {
			int taken = acceptProducer(frame);
			if (taken == 0) { break; }
			if (taken < 0) { continue; }
		}
		struct pollfd ready = {.fd = frame->peer, .events = POLLIN};
		int state = poll(&ready, 1, 0);
		if (state > 0 && (ready.revents & POLLIN)) { frame->counted = true; frame->announcements++; }
		else if (state > 0) { closeSocket(&frame->peer); }
		else { break; }
	}
	arm(frame);
}

static bool presentBuffer(BtrcShimControl *control, AHardwareBuffer *buffer) {
	AHardwareBuffer_Desc desc;
	AHardwareBuffer_describe(buffer, &desc);
	/* AHardwareBuffer owns the allocation. Its descriptor reports stride in pixels. */
	uint64_t strideBytes = (uint64_t)desc.stride * 4;
	if (!btrcSharedFrameDimensions(desc.width, desc.height) ||
	    (desc.stride && !btrcSharedFrameStorage(desc.width, desc.height, strideBytes, BTRC_SHARED_FRAME_MAX_BYTES)) ||
	    desc.layers != 1 ||
	    desc.format != AHARDWAREBUFFER_FORMAT_R8G8B8A8_UNORM ||
	    !(desc.usage & AHARDWAREBUFFER_USAGE_GPU_SAMPLED_IMAGE) ||
	    (desc.usage & AHARDWAREBUFFER_USAGE_PROTECTED_CONTENT)) { return false; }
	JNIEnv *env = btrcAndroidEnv();
	jobject handle = AHardwareBuffer_toHardwareBuffer(env, buffer);
	if (btrcAndroidFailed(env) || !handle) { return false; }
	jclass shim = btrcAndroidShimClass();
	jmethodID method = btrcAndroidMethod(env, shim, "sharedFrameSet", "(ILandroid/hardware/HardwareBuffer;)Z");
	jboolean shown = (*env)->CallStaticBooleanMethod(env, shim, method, (jint)control->handle, handle);
	(*env)->DeleteLocalRef(env, handle);
	if (btrcAndroidFailed(env) || !shown) { return false; }
	BtrcAndroidFrame *frame = control->extension;
	frame->width = (int)desc.width;
	frame->height = (int)desc.height;
	return true;
}

bool btrcShimFramePresent(BtrcShimControl *control) {
	BtrcAndroidFrame *frame = control->extension;
	if (frame->listener < 0) { return false; }
	if (frame->peer < 0 && acceptProducer(frame) <= 0) { return false; }
	/* A producer opens one connection per completed buffer. A nonblocking
	 * sequence-packet socket keeps the NDK's handle and ancillary FDs together. */
	struct pollfd ready = {.fd = frame->peer, .events = POLLIN};
	if (poll(&ready, 1, 0) <= 0) { return false; }
	AHardwareBuffer *buffer = NULL;
	int received = (ready.revents & POLLIN) ? AHardwareBuffer_recvHandleFromUnixSocket(frame->peer, &buffer) : -1;
	closeSocket(&frame->peer);
	frame->counted = false;
	bool accepted = false;
	if (!received && buffer) {
		accepted = presentBuffer(control, buffer);
		AHardwareBuffer_release(buffer);
	}
	look(frame);
	if (frame->announcements) { pushWake(frame); }
	return accepted;
}

void btrcShimFrameAnnounce(BtrcShimControl *control, bool announcing, unsigned int window) {
	BtrcAndroidFrame *frame = control->extension;
	atomic_store(&frame->window, announcing ? window : 0u);
	if (announcing != frame->announcing) {
		frame->announcing = announcing;
		if (!announcing) { stopWatching(frame); frame->counted = false; frame->announcements = 0; return; }
		startWatching(frame);
	}
	look(frame);
	if (frame->announcements) { pushWake(frame); }
}

bool btrcShimFrameTakeAnnouncement(BtrcShimControl *control) {
	BtrcAndroidFrame *frame = control->extension;
	look(frame);
	if (!frame->announcements) { return false; }
	frame->announcements--;
	return true;
}

int btrcShimFrameWidth(BtrcShimControl *control) { return ((BtrcAndroidFrame *)control->extension)->width; }
int btrcShimFrameHeight(BtrcShimControl *control) { return ((BtrcAndroidFrame *)control->extension)->height; }
