/* Shared frame views of the Qt toolkit (SharedFrame.h): frames another
 * process renders, received as dma-bufs over the BTF1 datagram socket
 * (Linux/DmaBufReceiver.h). Qt Widgets cannot show a dma-buf as it is, so
 * a frame in a linear 32-bit layout is mapped and copied into an image the
 * widget paints, between the kernel's read fences. A frame in any other
 * layout is refused. */
#include "Qt.h"
#include <QtCore/QSocketNotifier>
#include <QtGui/QPainter>
#include <linux/dma-buf.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <endian.h>
#include <poll.h>
#include <stdio.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
/* The receiver's own code, compiled here so that it stays inside the module;
 * the system's headers come first, so their functions keep their visibility. */
#pragma GCC visibility push(hidden)
#include "../../Linux/DmaBufReceiver.c"
#pragma GCC visibility pop

namespace {

constexpr int heldLimit = 2;

/* DRM's four-character codes for the 32-bit layouts Qt has images for. */
constexpr uint32_t fourcc(char a, char b, char c, char d) { return (uint32_t)a | (uint32_t)b << 8 | (uint32_t)c << 16 | (uint32_t)d << 24; }

QImage::Format formatOf(uint32_t code) {
	if (code == fourcc('A', 'R', '2', '4')) { return QImage::Format_ARGB32_Premultiplied; }
	if (code == fourcc('X', 'R', '2', '4')) { return QImage::Format_RGB32; }
	if (code == fourcc('A', 'B', '2', '4')) { return QImage::Format_RGBA8888_Premultiplied; }
	if (code == fourcc('X', 'B', '2', '4')) { return QImage::Format_RGBX8888; }
	return QImage::Format_Invalid;
}

class Frame : public QWidget {
public:
	Frame() {
		setAttribute(Qt::WA_TransparentForMouseEvents);
		setAttribute(Qt::WA_NoSystemBackground);
	}
	~Frame() override { disconnectFrames(); }

	unsigned int id = 0;
	BtrcDmaBufReceiver* receiver = nullptr;
	QSocketNotifier* notifier = nullptr;
	bool announcing = false;
	unsigned int window = 0;
	unsigned int announcements = 0;
	BtrcDmaBufFrame held[heldLimit] = {};
	int heldCount = 0;
	QImage shown;

	void queueWake() {
		if (window == 0 || announcements == 0) { return; }
		BtrcShimEvent event = {};
		event.type = BTRC_SHIM_EVENT_CONTROL_ACTIVATED;
		event.window = window;
		event.control = id;
		btrcQtPush(event);
	}

	/* Read ahead for the handler: count each valid datagram once and hold
	 * its frame. With the hold full the socket is left alone, so the
	 * kernel's queue fills and the producer's send fails until a frame is
	 * presented. */
	void collect() {
		if (!announcing || receiver == nullptr) { return; }
		for (int refused = 0; heldCount < heldLimit && refused < 64;) {
			int taken = btrcDmaBufTake(receiver, &held[heldCount]);
			if (taken == 0) { break; }
			if (taken < 0) {
				refused++;
				continue;
			}
			heldCount++;
			announcements++;
		}
		if (notifier != nullptr) { notifier->setEnabled(heldCount < heldLimit); }
	}

	void disconnectFrames() {
		delete notifier;
		notifier = nullptr;
		if (receiver != nullptr) {
			btrcDmaBufDisconnect(receiver);
			receiver = nullptr;
		}
		while (heldCount > 0) { btrcDmaBufRelease(&held[--heldCount]); }
		announcements = 0;
		shown = QImage();
		update();
	}

	/* A copy of the frame, read between the kernel's fences. */
	bool show(const BtrcDmaBufFrame& packet) {
		const BtrcDmaBufHeader& header = packet.header;
		QImage::Format format = formatOf(header.fourcc);
		if (format == QImage::Format_Invalid || header.modifier != 0 || header.planes != 1) {
			btrcQtFail("the Qt toolkit shows shared frames in linear 32-bit layouts only");
			return false;
		}
		size_t length = (size_t)header.plane[0].offset + (size_t)header.plane[0].stride * header.height;
		void* mapped = mmap(nullptr, length, PROT_READ, MAP_SHARED, packet.fd[0], 0);
		if (mapped == MAP_FAILED) {
			btrcQtFail("the shared frame cannot be mapped");
			return false;
		}
		struct dma_buf_sync sync = {DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ};
		(void)ioctl(packet.fd[0], DMA_BUF_IOCTL_SYNC, &sync);
		const uchar* rows = static_cast<const uchar*>(mapped) + header.plane[0].offset;
		shown = QImage(rows, (int)header.width, (int)header.height, (qsizetype)header.plane[0].stride, format).copy();
		sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
		(void)ioctl(packet.fd[0], DMA_BUF_IOCTL_SYNC, &sync);
		munmap(mapped, length);
		update();
		return true;
	}

protected:
	void paintEvent(QPaintEvent* event) override {
		(void)event;
		if (shown.isNull() || width() <= 0 || height() <= 0) { return; }
		QSizeF size = QSizeF(shown.size()).scaled(QSizeF(this->size()), Qt::KeepAspectRatio);
		QPainter painter(this);
		painter.setRenderHint(QPainter::SmoothPixmapTransform);
		painter.drawImage(QRectF(QPointF((width() - size.width()) / 2.0, (height() - size.height()) / 2.0), size), shown);
	}
};

Frame* frameOf(BtrcShimControl* control) { return static_cast<Frame*>(btrcQtControlState(control)); }

const char* transport() { return "dmabuf"; }

BtrcShimControl* create(unsigned int id) {
	auto* frame = new Frame;
	frame->id = id;
	BtrcShimControl* control = btrcQtControlNew(id, frame);
	btrcQtControlOnDestroy(control, nullptr, frame);
	return control;
}

const char* listenFor(BtrcShimControl* control, int producerPid) {
	Frame* frame = frameOf(control);
	frame->disconnectFrames();
	frame->receiver = btrcDmaBufListen(producerPid);
	if (frame->receiver == nullptr) { return nullptr; }
	frame->notifier = new QSocketNotifier((qintptr)btrcDmaBufDescriptor(frame->receiver), QSocketNotifier::Read, frame);
	QObject::connect(frame->notifier, &QSocketNotifier::activated, frame, [frame] {
		frame->collect();
		frame->queueWake();
	});
	frame->collect();
	return btrcDmaBufAddress(frame->receiver);
}

void frameDisconnect(BtrcShimControl* control) { frameOf(control)->disconnectFrames(); }

/* A frame the handler was told about is shown before a newer one. While
 * announcing, every frame passes through the hold so each is counted. */
bool present(BtrcShimControl* control) {
	Frame* frame = frameOf(control);
	if (frame->receiver == nullptr) { return false; }
	BtrcDmaBufFrame packet;
	frame->collect();
	if (frame->heldCount > 0) {
		packet = frame->held[0];
		frame->heldCount--;
		for (int index = 0; index < frame->heldCount; index++) { frame->held[index] = frame->held[index + 1]; }
		frame->collect();
	} else if (frame->announcing || btrcDmaBufTake(frame->receiver, &packet) != 1) {
		return false;
	}
	bool shown = frame->show(packet);
	btrcDmaBufRelease(&packet);
	frame->queueWake();
	return shown;
}

void announce(BtrcShimControl* control, bool announcing, unsigned int window) {
	Frame* frame = frameOf(control);
	frame->window = announcing ? window : 0;
	if (announcing != frame->announcing) {
		frame->announcing = announcing;
		if (!announcing) {
			frame->announcements = 0;
			return;
		}
	}
	frame->collect();
	frame->queueWake();
}

bool takeAnnouncement(BtrcShimControl* control) {
	Frame* frame = frameOf(control);
	frame->collect();
	if (frame->announcements == 0) { return false; }
	frame->announcements--;
	return true;
}

int width(BtrcShimControl* control) { return frameOf(control)->shown.width(); }

int height(BtrcShimControl* control) { return frameOf(control)->shown.height(); }

} // namespace

const BtrcShimSharedFrameFamily btrcQtSharedFrameFamily = {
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
