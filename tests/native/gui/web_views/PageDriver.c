/* Drives the Web provider's frame and canvas views under node, against
 * FakePage.js. It runs the EM_JS bodies of WebDomFrame.c and
 * WebDomCanvas2D.c with WebDom.c's own page state, and checks what the
 * stand-in page recorded. No browser is involved and nothing is drawn. */
#include "WebDom.h"
#include "WebDomCanvas2D.h"
#include "WebDomFrame.h"

#include <emscripten.h>
#include <stdio.h>
#include <string.h>

#define CHECK(condition) \
	do { \
		if (!(condition)) { \
			printf("FAILED line %d: %s\n", __LINE__, #condition); \
			return 1; \
		} \
	} while (0)

/* One message event. kind 0 is a VideoFrame, 1 an ImageBitmap, 2 a plain
 * object. Returns the reply's `accepted` (1 or 0), -1 for no reply and -2
 * for a reply that names another address. */
EM_JS(int, pageDeliver, (const char* addressPtr, int kind, int width, int height, int sameOrigin), {
	var address = UTF8ToString(addressPtr);
	var frame = kind === 0 ? new VideoFrame(width, height) : kind === 1 ? new ImageBitmap(width, height) : {};
	var reply = null;
	__page.dispatch("message", {
		data: { btrcFrame: address, frame: frame },
		origin: sameOrigin ? window.location.origin : "https://elsewhere.example",
		source: { postMessage: function(message) { reply = message; } }
	});
	if (!reply) return -1;
	if (reply.btrcFrameReply !== address) return -2;
	return reply.accepted ? 1 : 0;
});

EM_JS(int, pageClosedFrames, (void), { return __page.closedFrames; });

EM_JS(int, pageElementWidth, (int elementId), { return window.__btrcWebDom.nodes[elementId].width; });

EM_JS(int, pageElementHeight, (int elementId), { return window.__btrcWebDom.nodes[elementId].height; });

EM_JS(int, pageLogLength, (int elementId), {
	var log = window.__btrcWebDom.nodes[elementId].log;
	return log ? log.length : 0;
});

/* Whether the element's context log from `start` on is exactly `expected`, one entry to a line. */
EM_JS(int, pageLogIs, (int elementId, int start, const char* expectedPtr), {
	var log = (window.__btrcWebDom.nodes[elementId].log || []).slice(start);
	var expected = UTF8ToString(expectedPtr).split("\n").filter(function(line) { return line.length > 0; });
	for (var index = 0; index < Math.max(log.length, expected.length); index++) {
		if (log[index] !== expected[index]) {
			console.log("log entry " + index + " is " + log[index] + ", expected " + expected[index]);
			return 0;
		}
	}
	return 1;
});

EM_JS(void, pageResized, (void), { __page.resized(); });

EM_JS(void, pageSetPixelRatio, (double ratio), {
	window.devicePixelRatio = ratio;
	__page.dispatch("resize", {});
});

EM_JS(int, pageObservedCount, (void), { return __page.observedCount(); });

/* Take events until the queue is empty; how many were frame wakes for the element. */
static int frameWakes(int elementId) {
	int wakes = 0;
	for (int kind = btrcWebDomPollEvent(); kind != BTRC_WEB_DOM_EVENT_NONE; kind = btrcWebDomPollEvent()) {
		if (kind == BTRC_WEB_DOM_EVENT_FRAME_AVAILABLE && btrcWebDomEventTarget() == elementId) { wakes++; }
	}
	return wakes;
}

static const double DRAWING[] = {
	7, 200, 30, 30, 255,
	14, 8, 8, 100, 60, 12,
	1,
	3, 1, 0, 0, 1, 10, 20,
	4, 0, 0, 50, 50,
	8, 0, 0, 50, 0, 2, 0, 255, 0, 0, 255, 1, 0, 0, 255, 255,
	12, 0, 0, 50, 50,
	2,
	7, 200, 30, 30, 255,
	10, 0, 0, 0, 255,
	11, 3,
	17, 11, 0, 10, 10, 3, 20, 0, 30, 40, 40, 10, 4,
	9, 50, 50, 20, 2, 0, 0, 200, 0, 255, 1, 230, 230, 0, 255,
	16, 6, 0, 1, 1, 1, 5, 5,
	18, 8, 80, 18, 600, 5, 'R', 'e', 'a', 'd', 'y',
	19, 0, 120, 8, 40, 40,
	19, 0, 0, 0, 0, 0,
	15, 1, 2, 3, 4, 0,
	1,
	6, 0,
};

static const char* const REPLAYED =
	"lineJoin=round\nlineCap=round\nlineWidth=1\nfillStyle=rgba(0,0,0,1)\nstrokeStyle=rgba(0,0,0,1)\n"
	"imageSmoothingEnabled=true\ntextAlign=left\n"
	"fillStyle=rgba(200,30,30,1)\n"
	"beginPath()\nmoveTo(20,8)\narcTo(108,8,108,68,12)\narcTo(108,68,8,68,12)\narcTo(8,68,8,8,12)\narcTo(8,8,108,8,12)\nclosePath()\nfill()\n"
	"save()\ntransform(1,0,0,1,10,20)\n"
	"beginPath()\nrect(0,0,50,50)\nclip()\n"
	"createLinearGradient(0,0,50,0)\naddColorStop(0,rgba(255,0,0,1))\naddColorStop(1,rgba(0,0,255,1))\nfillStyle=#\n"
	"beginPath()\nrect(0,0,50,50)\nfill()\n"
	"restore()\n"
	"fillStyle=rgba(200,30,30,1)\nstrokeStyle=rgba(0,0,0,1)\nlineWidth=3\n"
	"beginPath()\nmoveTo(10,10)\nbezierCurveTo(20,0,30,40,40,10)\nclosePath()\nstroke()\n"
	"createRadialGradient(50,50,0,50,50,20)\naddColorStop(0,rgba(0,200,0,1))\naddColorStop(1,rgba(230,230,0,1))\nfillStyle=#\n"
	"beginPath()\nmoveTo(1,1)\nlineTo(5,5)\nfill()\n"
	"font=600 18px system-ui\nmeasureText(Ready)\ntextBaseline=alphabetic\nfillText(Ready,8,94)\n"
	"drawImage(#,120,8,40,40)\n"
	"beginPath()\nrect(1,2,3,4)\nstroke()\n"
	"save()\n"
	"beginPath()\nclip()\n"
	"restore()\n"
	"setTransform(1,0,0,1,0,0)\n";

static const char* const EMPTIED =
	"setTransform(3,0,0,3,0,0)\n"
	"lineJoin=round\nlineCap=round\nlineWidth=1\nfillStyle=rgba(0,0,0,1)\nstrokeStyle=rgba(0,0,0,1)\n"
	"imageSmoothingEnabled=true\ntextAlign=left\n"
	"setTransform(1,0,0,1,0,0)\n";

static int checkCanvas(void) {
	static const unsigned char tile[16] = {30, 160, 60, 255, 30, 160, 60, 255, 30, 160, 60, 255, 30, 160, 60, 128};
	char expected[4096];
	int canvas = btrcWebDomCanvas2DCreate();
	CHECK(canvas > 0 && pageObservedCount() == 1);
	btrcWebDomElementSetRect(canvas, 0.0, 0.0, 200.0, 100.0);
	btrcWebDomCanvas2DBegin(canvas);
	btrcWebDomCanvas2DImage(canvas, tile, 2, 2);
	for (size_t index = 0; index < sizeof DRAWING / sizeof DRAWING[0]; index++) { btrcWebDomCanvas2DNumber(canvas, DRAWING[index]); }
	CHECK(btrcWebDomCanvas2DEnd(canvas));
	/* 200 by 100 CSS pixels at a pixel ratio of 2. */
	CHECK(pageElementWidth(canvas) == 400 && pageElementHeight(canvas) == 200);
	snprintf(expected, sizeof expected, "setTransform(2,0,0,2,0,0)\n%s", REPLAYED);
	CHECK(pageLogIs(canvas, 0, expected));
	int once = pageLogLength(canvas);

	/* Nothing changed: an observer callback draws nothing. */
	pageResized();
	CHECK(pageLogLength(canvas) == once);

	/* A new size redraws from the page's copy; this program sends nothing again. */
	btrcWebDomElementSetRect(canvas, 0.0, 0.0, 100.0, 50.0);
	pageResized();
	CHECK(pageElementWidth(canvas) == 200 && pageElementHeight(canvas) == 100);
	CHECK(pageLogIs(canvas, once, expected));

	/* So does a new pixel ratio. */
	pageSetPixelRatio(3.0);
	CHECK(pageElementWidth(canvas) == 300 && pageElementHeight(canvas) == 150);
	snprintf(expected, sizeof expected, "setTransform(3,0,0,3,0,0)\n%s", REPLAYED);
	CHECK(pageLogIs(canvas, once * 2, expected));

	/* An empty drawing clears the element and replays nothing. */
	btrcWebDomCanvas2DBegin(canvas);
	CHECK(btrcWebDomCanvas2DEnd(canvas));
	CHECK(pageLogIs(canvas, once * 3, EMPTIED));

	/* A malformed drawing is refused and the element is left empty. */
	int before = pageLogLength(canvas);
	btrcWebDomCanvas2DBegin(canvas);
	btrcWebDomCanvas2DNumber(canvas, 12.0);
	btrcWebDomCanvas2DNumber(canvas, 1.0);
	CHECK(!btrcWebDomCanvas2DEnd(canvas));
	CHECK(pageLogIs(canvas, before, EMPTIED));

	btrcWebDomCanvas2DRelease(canvas);
	CHECK(pageObservedCount() == 0);
	btrcWebDomElementDestroy(canvas);
	return 0;
}

static int checkFrames(void) {
	char address[64];
	int view = btrcWebDomFrameCreate();
	CHECK(view > 0);
	btrcWebDomElementSetRect(view, 0.0, 0.0, 320.0, 160.0);
	CHECK(!btrcWebDomFramePresent(view));
	const char* listened = btrcWebDomFrameListen(view);
	CHECK(listened != NULL && strncmp(listened, "btrc-frame-", 11) == 0 && strlen(listened) == 43);
	snprintf(address, sizeof address, "%s", listened);

	/* Another origin gets no answer; a wrong address and a thing that is no frame get a refusal. */
	CHECK(pageDeliver(address, 0, 64, 16, 0) == -1 && pageClosedFrames() == 1);
	CHECK(pageDeliver("btrc-frame-00000000000000000000000000000000", 0, 64, 16, 1) == 0 && pageClosedFrames() == 2);
	CHECK(pageDeliver(address, 2, 64, 16, 1) == 0 && pageClosedFrames() == 2);
	CHECK(pageDeliver(address, 0, 20000, 16, 1) == 0 && pageClosedFrames() == 3);

	/* Two frames wait; the third is refused and closed. */
	CHECK(pageDeliver(address, 0, 64, 16, 1) == 1);
	CHECK(pageDeliver(address, 1, 66, 18, 1) == 1);
	CHECK(pageDeliver(address, 0, 68, 16, 1) == 0 && pageClosedFrames() == 4);
	CHECK(frameWakes(view) == 0 && !btrcWebDomFrameTakeAnnouncement(view));

	/* Announcing counts the two that wait and wakes the application once. */
	btrcWebDomFrameAnnounce(view, true);
	CHECK(frameWakes(view) == 1);
	CHECK(btrcWebDomFrameTakeAnnouncement(view) && btrcWebDomFrameTakeAnnouncement(view) && !btrcWebDomFrameTakeAnnouncement(view));

	/* Presenting draws the oldest at its own size and closes it. */
	CHECK(btrcWebDomFramePresent(view) && btrcWebDomFrameWidth(view) == 64 && btrcWebDomFrameHeight(view) == 16);
	CHECK(pageElementWidth(view) == 64 && pageElementHeight(view) == 16 && pageClosedFrames() == 5);
	CHECK(pageLogIs(view, 0, "clearRect(0,0,64,16)\ndrawImage(#,0,0,64,16)\n"));
	CHECK(btrcWebDomFramePresent(view) && btrcWebDomFrameWidth(view) == 66 && btrcWebDomFrameHeight(view) == 18);
	CHECK(pageElementWidth(view) == 66 && pageElementHeight(view) == 18 && pageClosedFrames() == 6);
	CHECK(!btrcWebDomFramePresent(view));

	/* Each accepted frame is one wake and one announcement. */
	CHECK(pageDeliver(address, 0, 70, 16, 1) == 1);
	CHECK(frameWakes(view) == 1 && btrcWebDomFrameTakeAnnouncement(view) && !btrcWebDomFrameTakeAnnouncement(view));

	/* A new session closes what waited and refuses the old address. */
	listened = btrcWebDomFrameListen(view);
	CHECK(listened != NULL && strcmp(listened, address) != 0 && pageClosedFrames() == 7);
	CHECK(pageDeliver(address, 0, 70, 16, 1) == 0 && pageClosedFrames() == 8);
	snprintf(address, sizeof address, "%s", listened);
	CHECK(pageDeliver(address, 1, 72, 16, 1) == 1);

	/* Disconnecting closes the waiting frame and clears the picture. */
	btrcWebDomFrameDisconnect(view);
	CHECK(pageClosedFrames() == 9 && pageElementWidth(view) == 1 && btrcWebDomFrameWidth(view) == 0);
	CHECK(pageDeliver(address, 0, 72, 16, 1) == 0 && pageClosedFrames() == 10);

	listened = btrcWebDomFrameListen(view);
	CHECK(listened != NULL);
	snprintf(address, sizeof address, "%s", listened);
	CHECK(pageDeliver(address, 0, 74, 16, 1) == 1);
	btrcWebDomFrameRelease(view);
	CHECK(pageClosedFrames() == 11);
	CHECK(pageDeliver(address, 0, 74, 16, 1) == 0 && pageClosedFrames() == 12);
	btrcWebDomElementDestroy(view);
	return 0;
}

int main(void) {
	CHECK(btrcWebDomInit());
	if (checkCanvas() != 0 || checkFrames() != 0) { return 1; }
	printf("WEB_PAGE_OK\n");
	return 0;
}
