#include "WebDomFrame.h"
#include "WebDom.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef __EMSCRIPTEN__
#include <emscripten.h>
#endif

enum { ADDRESS_CAPACITY = 48, SIDE_LIMIT = 16384, PIXEL_LIMIT = 35389440 };

typedef struct FrameSize {
	int width;
	int height;
#ifndef __EMSCRIPTEN__
	unsigned int rgba;
#endif
} FrameSize;

typedef struct FrameView {
	int element;
	char address[ADDRESS_CAPACITY];
	/* The waiting frames, oldest first. The page keeps the frames themselves in the same order. */
	FrameSize held[BTRC_WEB_DOM_FRAME_HELD_LIMIT];
	int heldCount;
	int width;
	int height;
	bool announcing;
	unsigned int announcements;
	/* An announcement was counted while the event queue was full. */
	bool wakeOwed;
} FrameView;

static FrameView views[BTRC_WEB_DOM_FRAME_VIEW_LIMIT];

static FrameView* viewOf(int elementId) {
	if (elementId <= 0) { return NULL; }
	for (int index = 0; index < BTRC_WEB_DOM_FRAME_VIEW_LIMIT; index++) {
		if (views[index].element == elementId) { return &views[index]; }
	}
	return NULL;
}

#ifdef __EMSCRIPTEN__

/* One listener for the page. It finds the view through
 * btrcWebDomFrameOfferFromJs and keeps the frames the views accepted. */
EM_JS(int, btrcJsFrameInstall, (void), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return 0;
	var w = window.__btrcWebDom;
	if (w.frameHeld) return 1;
	w.frameHeld = Object.create(null);
	w.frameSize = function(frame) {
		if (typeof VideoFrame !== "undefined" && frame instanceof VideoFrame) return [frame.displayWidth, frame.displayHeight];
		if (typeof ImageBitmap !== "undefined" && frame instanceof ImageBitmap) return [frame.width, frame.height];
		return null;
	};
	w.frameDrop = function(elementId) {
		var held = w.frameHeld[elementId];
		if (!held) return;
		for (var i = 0; i < held.length; i++) held[i].close();
		delete w.frameHeld[elementId];
	};
	window.addEventListener("message", function(ev) {
		var data = ev.data;
		if (!data || typeof data !== "object" || typeof data.btrcFrame !== "string") return;
		var size = w.frameSize(data.frame);
		var own = ev.origin === window.location.origin;
		var elementId = 0;
		if (size && data.btrcFrame.length < 48 && typeof Module !== "undefined" && Module._btrcWebDomFrameOfferFromJs) {
			w.writeScratch(data.btrcFrame, false);
			elementId = Module._btrcWebDomFrameOfferFromJs(own ? 1 : 0, size[0], size[1]);
		}
		if (elementId > 0) {
			if (!w.frameHeld[elementId]) w.frameHeld[elementId] = [];
			w.frameHeld[elementId].push(data.frame);
		} else if (size) {
			data.frame.close();
		}
		if (own && ev.source && typeof ev.source.postMessage === "function") {
			try {
				ev.source.postMessage({ btrcFrameReply: data.btrcFrame, accepted: elementId > 0 }, ev.origin);
			} catch (e) {
				/* A source that takes no target origin (a port) gets the same answer without one. */
				try { ev.source.postMessage({ btrcFrameReply: data.btrcFrame, accepted: elementId > 0 }); } catch (e2) {}
			}
		}
	});
	return 1;
});

/* 32 lowercase hex digits of secure randomness into `out`, or 0. */
EM_JS(int, btrcJsFrameRandomHex, (char* out), {
	if (typeof crypto === "undefined" || !crypto.getRandomValues) return 0;
	var bytes = new Uint8Array(16);
	crypto.getRandomValues(bytes);
	var digits = "0123456789abcdef";
	for (var i = 0; i < 16; i++) {
		HEAPU8[out + i * 2] = digits.charCodeAt(bytes[i] >> 4);
		HEAPU8[out + i * 2 + 1] = digits.charCodeAt(bytes[i] & 15);
	}
	HEAPU8[out + 32] = 0;
	return 1;
});

EM_JS(void, btrcJsFrameDrop, (int elementId, int clearPicture), {
	if (typeof window === "undefined" || !window.__btrcWebDom || !window.__btrcWebDom.frameHeld) return;
	var w = window.__btrcWebDom;
	w.frameDrop(elementId);
	var el = w.nodes[elementId];
	if (clearPicture && el && el.tagName === "CANVAS") {
		el.width = 1;
		el.height = 1;
		var ctx = el.getContext("2d");
		if (ctx) ctx.clearRect(0, 0, 1, 1);
	}
});

EM_JS(int, btrcJsFramePresent, (int elementId), {
	if (typeof window === "undefined" || !window.__btrcWebDom || !window.__btrcWebDom.frameHeld) return 0;
	var w = window.__btrcWebDom;
	var held = w.frameHeld[elementId];
	if (!held || held.length === 0) return 0;
	var frame = held.shift();
	var size = w.frameSize(frame);
	var el = w.nodes[elementId];
	var drawn = 0;
	if (size && el && el.tagName === "CANVAS") {
		if (el.width !== size[0]) el.width = size[0];
		if (el.height !== size[1]) el.height = size[1];
		el.style.objectFit = "contain";
		var ctx = el.getContext("2d");
		if (ctx) {
			try {
				ctx.clearRect(0, 0, size[0], size[1]);
				ctx.drawImage(frame, 0, 0, size[0], size[1]);
				drawn = 1;
			} catch (e) {}
		}
	}
	frame.close();
	return drawn;
});

/* Ask again for the wake the full event queue turned away. */
EM_JS(void, btrcJsFrameWakeLater, (int elementId), {
	if (typeof window === "undefined" || typeof Module === "undefined") return;
	window.setTimeout(function() { Module._btrcWebDomFrameWakeFromJs(elementId); }, 4);
});

#else

static int openFrames;

#endif

static void wake(FrameView* view) {
	view->wakeOwed = !btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_FRAME_AVAILABLE, view->element, 0.0, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, 0, "");
#ifdef __EMSCRIPTEN__
	if (view->wakeOwed) { btrcJsFrameWakeLater(view->element); }
#endif
}

/* The decision for one message: the element of the view that takes the
 * frame, or 0. The caller keeps an accepted frame and closes a refused one. */
static int offer(const char* address, bool sameOrigin, FrameSize size) {
	if (!sameOrigin || address == NULL || address[0] == '\0') { return 0; }
	if (size.width <= 0 || size.height <= 0 || size.width > SIDE_LIMIT || size.height > SIDE_LIMIT || (long long)size.width * (long long)size.height > PIXEL_LIMIT) { return 0; }
	for (int index = 0; index < BTRC_WEB_DOM_FRAME_VIEW_LIMIT; index++) {
		FrameView* view = &views[index];
		if (view->element == 0 || strcmp(view->address, address) != 0) { continue; }
		if (view->heldCount == BTRC_WEB_DOM_FRAME_HELD_LIMIT) { return 0; }
		view->held[view->heldCount++] = size;
		if (view->announcing) {
			view->announcements++;
			wake(view);
		}
		return view->element;
	}
	return 0;
}

#ifdef __EMSCRIPTEN__

char* btrcWebDomJsScratchPtr(void);

EMSCRIPTEN_KEEPALIVE int btrcWebDomFrameOfferFromJs(int sameOrigin, int width, int height) {
	return offer(btrcWebDomJsScratchPtr(), sameOrigin != 0, (FrameSize){width, height});
}

EMSCRIPTEN_KEEPALIVE void btrcWebDomFrameWakeFromJs(int elementId) {
	FrameView* view = viewOf(elementId);
	if (view != NULL && view->wakeOwed) { wake(view); }
}

#endif

/* Close what waits. The page's frames and this count go together. */
static void drop(FrameView* view, bool clearPicture) {
#ifdef __EMSCRIPTEN__
	btrcJsFrameDrop(view->element, clearPicture ? 1 : 0);
#else
	openFrames -= view->heldCount;
	if (clearPicture) { btrcWebDomElementSetImageRGBA(view->element, 0, 0, NULL); }
#endif
	view->heldCount = 0;
	view->announcements = 0;
	view->wakeOwed = false;
	if (clearPicture) {
		view->width = 0;
		view->height = 0;
	}
}

int btrcWebDomFrameCreate(void) {
	FrameView* slot = NULL;
	for (int index = 0; index < BTRC_WEB_DOM_FRAME_VIEW_LIMIT && slot == NULL; index++) {
		if (views[index].element == 0) { slot = &views[index]; }
	}
	if (slot == NULL) { return 0; }
	int elementId = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_IMAGE, "");
	if (elementId <= 0) { return 0; }
	/* An application that shut down with a view still open left its slot behind, and element numbers start over. */
	FrameView* stale = viewOf(elementId);
	if (stale != NULL) {
		drop(stale, false);
		slot = stale;
	}
	memset(slot, 0, sizeof *slot);
	slot->element = elementId;
	return elementId;
}

void btrcWebDomFrameRelease(int elementId) {
	FrameView* view = viewOf(elementId);
	if (view == NULL) { return; }
	drop(view, true);
	memset(view, 0, sizeof *view);
}

const char* btrcWebDomFrameListen(int elementId) {
	FrameView* view = viewOf(elementId);
	if (view == NULL) { return NULL; }
	drop(view, true);
	view->address[0] = '\0';
#ifdef __EMSCRIPTEN__
	char digits[33];
	if (!btrcJsFrameInstall() || !btrcJsFrameRandomHex(digits)) { return NULL; }
	snprintf(view->address, sizeof view->address, "btrc-frame-%s", digits);
#else
	static unsigned int sessions;
	snprintf(view->address, sizeof view->address, "btrc-frame-host-%u", ++sessions);
#endif
	return view->address;
}

void btrcWebDomFrameDisconnect(int elementId) {
	FrameView* view = viewOf(elementId);
	if (view == NULL) { return; }
	drop(view, true);
	view->address[0] = '\0';
}

bool btrcWebDomFramePresent(int elementId) {
	FrameView* view = viewOf(elementId);
	if (view == NULL || view->heldCount == 0) { return false; }
	FrameSize frame = view->held[0];
	for (int index = 1; index < view->heldCount; index++) { view->held[index - 1] = view->held[index]; }
	view->heldCount--;
#ifdef __EMSCRIPTEN__
	bool drawn = btrcJsFramePresent(elementId) != 0;
#else
	openFrames--;
	bool drawn = false;
	unsigned char* pixels = malloc((size_t)frame.width * (size_t)frame.height * 4u);
	if (pixels != NULL) {
		for (size_t at = 0; at < (size_t)frame.width * (size_t)frame.height; at++) {
			pixels[at * 4 + 0] = (unsigned char)(frame.rgba >> 24);
			pixels[at * 4 + 1] = (unsigned char)(frame.rgba >> 16);
			pixels[at * 4 + 2] = (unsigned char)(frame.rgba >> 8);
			pixels[at * 4 + 3] = (unsigned char)frame.rgba;
		}
		btrcWebDomElementSetImageRGBA(elementId, frame.width, frame.height, pixels);
		free(pixels);
		drawn = true;
	}
#endif
	if (drawn) {
		view->width = frame.width;
		view->height = frame.height;
	}
	if (view->wakeOwed) { wake(view); }
	return drawn;
}

void btrcWebDomFrameAnnounce(int elementId, bool announcing) {
	FrameView* view = viewOf(elementId);
	if (view == NULL || view->announcing == announcing) { return; }
	view->announcing = announcing;
	view->announcements = 0;
	view->wakeOwed = false;
	/* Frames that arrived before anyone listened are announced now, in order. */
	if (announcing && view->heldCount > 0) {
		view->announcements = (unsigned int)view->heldCount;
		wake(view);
	}
}

bool btrcWebDomFrameTakeAnnouncement(int elementId) {
	FrameView* view = viewOf(elementId);
	if (view == NULL || view->announcements == 0) { return false; }
	view->announcements--;
	return true;
}

int btrcWebDomFrameWidth(int elementId) {
	FrameView* view = viewOf(elementId);
	return view == NULL ? 0 : view->width;
}

int btrcWebDomFrameHeight(int elementId) {
	FrameView* view = viewOf(elementId);
	return view == NULL ? 0 : view->height;
}

#ifndef __EMSCRIPTEN__

bool btrcWebDomFrameTestDeliver(const char* address, bool sameOrigin, int width, int height, unsigned int rgba) {
	/* The message event owns its frame: an accepted one stays open, a refused one is closed at once. */
	bool accepted = offer(address, sameOrigin, (FrameSize){width, height, rgba}) > 0;
	if (accepted) { openFrames++; }
	return accepted;
}

int btrcWebDomFrameTestOpenFrames(void) { return openFrames; }

#endif
