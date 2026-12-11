#include "WebDomCanvas2D.h"
#include "WebDom.h"
#include "../Canvas2DList.h"

#include <stdlib.h>
#include <string.h>

#ifdef __EMSCRIPTEN__
#include <emscripten.h>
#endif

typedef struct CanvasView {
	int element;
	/* Being received, then checked. On the web the page has its own copy and this one is emptied. */
	BtrcCanvasList* list;
	int shown;
} CanvasView;

static CanvasView views[BTRC_WEB_DOM_CANVAS2D_VIEW_LIMIT];

static CanvasView* viewOf(int elementId) {
	if (elementId <= 0) { return NULL; }
	for (int index = 0; index < BTRC_WEB_DOM_CANVAS2D_VIEW_LIMIT; index++) {
		if (views[index].element == elementId) { return &views[index]; }
	}
	return NULL;
}

#ifdef __EMSCRIPTEN__

/* The page's side: one record for each canvas view, the walk over a checked
 * drawing, and the watchers that redraw when size or pixel ratio change. */
EM_JS(int, btrcJsCanvas2DInstall, (void), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return 0;
	var w = window.__btrcWebDom;
	if (w.canvas2d) return 1;
	w.canvas2d = Object.create(null);
	var rgba = function(n, i) {
		return "rgba(" + Math.round(n[i]) + "," + Math.round(n[i + 1]) + "," + Math.round(n[i + 2]) + "," + (n[i + 3] / 255) + ")";
	};
	w.canvas2dReplay = function(ctx, numbers, images) {
		var n = numbers;
		var i = 0;
		var depth = 0;
		var k;
		/* Each of these leaves the shape as the context's current path. */
		var box = function(rounded) {
			var x = n[i], y = n[i + 1], bw = n[i + 2], bh = n[i + 3];
			i += 4;
			var r = 0;
			if (rounded) r = Math.min(n[i++], Math.min(bw, bh) / 2);
			ctx.beginPath();
			if (r > 0) {
				ctx.moveTo(x + r, y);
				ctx.arcTo(x + bw, y, x + bw, y + bh, r);
				ctx.arcTo(x + bw, y + bh, x, y + bh, r);
				ctx.arcTo(x, y + bh, x, y, r);
				ctx.arcTo(x, y, x + bw, y, r);
				ctx.closePath();
			} else {
				ctx.rect(x, y, bw, bh);
			}
		};
		var path = function() {
			var end = n[i] + i + 1;
			i += 1;
			ctx.beginPath();
			while (i < end) {
				var step = n[i++];
				if (step === 0) { ctx.moveTo(n[i], n[i + 1]); i += 2; }
				else if (step === 1) { ctx.lineTo(n[i], n[i + 1]); i += 2; }
				else if (step === 2) { ctx.quadraticCurveTo(n[i], n[i + 1], n[i + 2], n[i + 3]); i += 4; }
				else if (step === 3) { ctx.bezierCurveTo(n[i], n[i + 1], n[i + 2], n[i + 3], n[i + 4], n[i + 5]); i += 6; }
				else { ctx.closePath(); }
			}
		};
		var stops = function(gradient) {
			var count = n[i++];
			for (k = 0; k < count; k++) {
				gradient.addColorStop(n[i], rgba(n, i + 1));
				i += 5;
			}
			return gradient;
		};
		ctx.lineJoin = "round";
		ctx.lineCap = "round";
		ctx.lineWidth = 1;
		ctx.fillStyle = "rgba(0,0,0,1)";
		ctx.strokeStyle = "rgba(0,0,0,1)";
		ctx.imageSmoothingEnabled = true;
		ctx.textAlign = "left";
		while (i < n.length) {
			switch (n[i++]) {
			case 1: ctx.save(); depth++; break;
			case 2: ctx.restore(); depth--; break;
			case 3: ctx.transform(n[i], n[i + 1], n[i + 2], n[i + 3], n[i + 4], n[i + 5]); i += 6; break;
			case 4: box(false); ctx.clip(); break;
			case 5: box(true); ctx.clip(); break;
			case 6: path(); ctx.clip(); break;
			case 7: ctx.fillStyle = rgba(n, i); i += 4; break;
			case 8: i += 4; ctx.fillStyle = stops(ctx.createLinearGradient(n[i - 4], n[i - 3], n[i - 2], n[i - 1])); break;
			case 9: i += 3; ctx.fillStyle = stops(ctx.createRadialGradient(n[i - 3], n[i - 2], 0, n[i - 3], n[i - 2], n[i - 1])); break;
			case 10: ctx.strokeStyle = rgba(n, i); i += 4; break;
			case 11: ctx.lineWidth = n[i++]; break;
			case 12: box(false); ctx.fill(); break;
			case 13: box(false); ctx.stroke(); break;
			case 14: box(true); ctx.fill(); break;
			case 15: box(true); ctx.stroke(); break;
			case 16: path(); ctx.fill(); break;
			case 17: path(); ctx.stroke(); break;
			case 18: {
				var tx = n[i], ty = n[i + 1], size = n[i + 2], weight = n[i + 3], length = n[i + 4];
				i += 5;
				var bytes = new Uint8Array(length);
				for (k = 0; k < length; k++) bytes[k] = n[i + k];
				i += length;
				if (length === 0) break;
				var text = new TextDecoder("utf-8").decode(bytes);
				ctx.font = weight + " " + size + "px system-ui";
				var ascent = ctx.measureText(text).fontBoundingBoxAscent;
				if (typeof ascent === "number" && isFinite(ascent)) {
					ctx.textBaseline = "alphabetic";
					ctx.fillText(text, tx, ty + ascent);
				} else {
					/* A browser that does not report the font's ascent puts the top of the em box on the line's top. */
					ctx.textBaseline = "top";
					ctx.fillText(text, tx, ty);
				}
				break;
			}
			case 19: {
				var image = images[n[i]];
				if (n[i + 3] > 0 && n[i + 4] > 0) ctx.drawImage(image, n[i + 1], n[i + 2], n[i + 3], n[i + 4]);
				i += 5;
				break;
			}
			default:
				/* The list was checked before it came here. An unknown code means this walk and the check disagree. */
				throw new Error("btrc canvas: unknown command " + n[i - 1]);
			}
		}
		while (depth-- > 0) ctx.restore();
	};
	w.canvas2dDraw = function(elementId) {
		var state = w.canvas2d[elementId];
		var el = w.nodes[elementId];
		if (!state || !el || el.tagName !== "CANVAS") return;
		var rect = el.getBoundingClientRect ? el.getBoundingClientRect() : null;
		var cssW = rect && rect.width > 0 ? rect.width : (parseFloat(el.style.width) || 0);
		var cssH = rect && rect.height > 0 ? rect.height : (parseFloat(el.style.height) || 0);
		var dpr = window.devicePixelRatio > 0 ? window.devicePixelRatio : 1;
		state.cssW = cssW;
		state.cssH = cssH;
		state.dpr = dpr;
		var pixelW = Math.max(1, Math.round(cssW * dpr));
		var pixelH = Math.max(1, Math.round(cssH * dpr));
		/* Setting either size clears the backing store, also when the value is the one it had. */
		el.width = pixelW;
		el.height = pixelH;
		var ctx = el.getContext("2d");
		if (!ctx || cssW <= 0 || cssH <= 0) return;
		ctx.setTransform(pixelW / cssW, 0, 0, pixelH / cssH, 0, 0);
		w.canvas2dReplay(ctx, state.numbers, state.images);
		ctx.setTransform(1, 0, 0, 1, 0, 0);
	};
	w.canvas2dRedrawChanged = function() {
		var dpr = window.devicePixelRatio > 0 ? window.devicePixelRatio : 1;
		for (var key in w.canvas2d) {
			var state = w.canvas2d[key];
			var el = w.nodes[key];
			if (!el) continue;
			var rect = el.getBoundingClientRect ? el.getBoundingClientRect() : null;
			var cssW = rect && rect.width > 0 ? rect.width : (parseFloat(el.style.width) || 0);
			var cssH = rect && rect.height > 0 ? rect.height : (parseFloat(el.style.height) || 0);
			if (state.dpr !== dpr || state.cssW !== cssW || state.cssH !== cssH) w.canvas2dDraw(key);
		}
	};
	if (typeof ResizeObserver !== "undefined") {
		w.canvas2dObserver = new ResizeObserver(function() { w.canvas2dRedrawChanged(); });
	}
	/* A change of zoom or a move to another display changes the pixel ratio and resizes the window. */
	window.addEventListener("resize", function() { w.canvas2dRedrawChanged(); });
	return 1;
});

EM_JS(void, btrcJsCanvas2DOpen, (int elementId), {
	if (typeof window === "undefined" || !window.__btrcWebDom || !window.__btrcWebDom.canvas2d) return;
	var w = window.__btrcWebDom;
	w.canvas2d[elementId] = { numbers: new Float64Array(0), images: [], cssW: -1, cssH: -1, dpr: 0 };
	var el = w.nodes[elementId];
	if (el && w.canvas2dObserver) w.canvas2dObserver.observe(el);
});

EM_JS(void, btrcJsCanvas2DClose, (int elementId), {
	if (typeof window === "undefined" || !window.__btrcWebDom || !window.__btrcWebDom.canvas2d) return;
	var w = window.__btrcWebDom;
	var el = w.nodes[elementId];
	if (el && w.canvas2dObserver) w.canvas2dObserver.unobserve(el);
	delete w.canvas2d[elementId];
});

/* Replace the page's copy of the drawing's numbers and forget its images. */
EM_JS(void, btrcJsCanvas2DSetNumbers, (int elementId, const double* numbers, int count), {
	var state = window.__btrcWebDom.canvas2d[elementId];
	if (!state) return;
	state.numbers = count > 0 ? new Float64Array(HEAPU8.buffer, numbers, count).slice() : new Float64Array(0);
	state.images = [];
});

/* Append one image of the drawing: a canvas holding its pixels, which keeps straight alpha as it is. */
EM_JS(int, btrcJsCanvas2DAddImage, (int elementId, const unsigned char* pixels, int width, int height), {
	var state = window.__btrcWebDom.canvas2d[elementId];
	if (!state) return 0;
	var holder = document.createElement("canvas");
	holder.width = width;
	holder.height = height;
	var ctx = holder.getContext("2d");
	if (!ctx) return 0;
	var copy = new Uint8ClampedArray(HEAPU8.subarray(pixels, pixels + width * height * 4));
	ctx.putImageData(new ImageData(copy, width, height), 0, 0);
	state.images.push(holder);
	return 1;
});

EM_JS(void, btrcJsCanvas2DDraw, (int elementId), {
	window.__btrcWebDom.canvas2dDraw(elementId);
});

#endif

/* Hand a checked (or emptied) list to the page and draw it. */
static bool show(CanvasView* view) {
	view->shown++;
#ifdef __EMSCRIPTEN__
	bool complete = true;
	btrcJsCanvas2DSetNumbers(view->element, view->list->numbers, view->list->count);
	for (int index = 0; index < view->list->imageCount; index++) {
		const BtrcCanvasImage* image = &view->list->images[index];
		if (!btrcJsCanvas2DAddImage(view->element, image->pixels, image->width, image->height)) { complete = false; }
	}
	if (!complete) { btrcJsCanvas2DSetNumbers(view->element, NULL, 0); }
	btrcJsCanvas2DDraw(view->element);
	/* The page has its copy. */
	btrcCanvasListReset(view->list);
	return complete;
#else
	return true;
#endif
}

int btrcWebDomCanvas2DCreate(void) {
	CanvasView* slot = NULL;
	for (int index = 0; index < BTRC_WEB_DOM_CANVAS2D_VIEW_LIMIT && slot == NULL; index++) {
		if (views[index].element == 0) { slot = &views[index]; }
	}
	if (slot == NULL) { return 0; }
#ifdef __EMSCRIPTEN__
	if (!btrcJsCanvas2DInstall()) { return 0; }
#endif
	BtrcCanvasList* list = calloc(1, sizeof *list);
	if (list == NULL) { return 0; }
	int elementId = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_IMAGE, "");
	if (elementId <= 0) { free(list); return 0; }
	/* An application that shut down with a view still open left its slot behind, and element numbers start over. */
	CanvasView* stale = viewOf(elementId);
	if (stale != NULL) {
		btrcCanvasListReset(stale->list);
		free(stale->list);
		slot = stale;
	}
	slot->element = elementId;
	slot->list = list;
	slot->shown = 0;
#ifdef __EMSCRIPTEN__
	btrcJsCanvas2DOpen(elementId);
#endif
	return elementId;
}

void btrcWebDomCanvas2DRelease(int elementId) {
	CanvasView* view = viewOf(elementId);
	if (view == NULL) { return; }
#ifdef __EMSCRIPTEN__
	btrcJsCanvas2DClose(elementId);
#endif
	btrcCanvasListReset(view->list);
	free(view->list);
	memset(view, 0, sizeof *view);
}

void btrcWebDomCanvas2DBegin(int elementId) {
	CanvasView* view = viewOf(elementId);
	if (view != NULL) { btrcCanvasListReset(view->list); }
}

void btrcWebDomCanvas2DNumber(int elementId, double value) {
	CanvasView* view = viewOf(elementId);
	if (view != NULL) { btrcCanvasListNumber(view->list, value); }
}

void btrcWebDomCanvas2DImage(int elementId, const unsigned char* rgba, int width, int height) {
	CanvasView* view = viewOf(elementId);
	if (view != NULL) { btrcCanvasListImage(view->list, rgba, width, height); }
}

bool btrcWebDomCanvas2DEnd(int elementId) {
	CanvasView* view = viewOf(elementId);
	if (view == NULL) { return false; }
	/* A refused list comes back empty, and the empty drawing is what the element then shows. */
	bool accepted = btrcCanvasListCheck(view->list);
	if (!accepted) { (void)btrcCanvasListCheck(view->list); }
	return show(view) && accepted;
}

#ifndef __EMSCRIPTEN__

int btrcWebDomCanvas2DTestNumberCount(int elementId) {
	CanvasView* view = viewOf(elementId);
	return view == NULL || !view->list->checked ? -1 : view->list->count;
}

double btrcWebDomCanvas2DTestNumber(int elementId, int index) {
	CanvasView* view = viewOf(elementId);
	return view == NULL || !view->list->checked || index < 0 || index >= view->list->count ? 0.0 : view->list->numbers[index];
}

int btrcWebDomCanvas2DTestImageCount(int elementId) {
	CanvasView* view = viewOf(elementId);
	return view == NULL || !view->list->checked ? -1 : view->list->imageCount;
}

int btrcWebDomCanvas2DTestShownCount(int elementId) {
	CanvasView* view = viewOf(elementId);
	return view == NULL ? -1 : view->shown;
}

#endif
