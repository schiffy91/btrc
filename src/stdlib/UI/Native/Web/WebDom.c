/* Browser DOM and WebGPU <canvas> implementation for Library.UI.Native.Web.
 *
 * Compiled under Emscripten (__EMSCRIPTEN__), this file bridges directly to
 * live browser DOM nodes, event listeners, clipboard, dialogs and WebGPU
 * <canvas> elements via EM_JS and <emscripten/html5.h>. Compiled natively as
 * strict C11 for host tests, an in-memory registry provides deterministic DOM
 * and event behavior with zero browser or OS dependencies. */

#include "WebDom.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#ifdef __EMSCRIPTEN__
#include <emscripten.h>
#include <emscripten/html5.h>
#endif

#define BTRC_WEB_DOM_MAX_ELEMENTS 4096
#define BTRC_WEB_DOM_MAX_CHILDREN 256
#define BTRC_WEB_DOM_EVENT_QUEUE_CAPACITY 256
#define BTRC_WEB_DOM_TEXT_CAPACITY 1024
#define BTRC_WEB_DOM_SELECTOR_CAPACITY 64

typedef struct BtrcWebDomNode {
	bool active;
	int kind;
	int parentId;
	int childCount;
	int children[BTRC_WEB_DOM_MAX_CHILDREN];
	double x;
	double y;
	double width;
	double height;
	double scrollWidth;
	double scrollHeight;
	double scrollX;
	double scrollY;
	double value;
	double minimum;
	double maximum;
	double step;
	double fontSize;
	bool bold;
	bool visible;
	bool enabled;
	bool selected;
	bool centered;
	bool wrapping;
	bool secondary;
	bool bordered;
	bool transparent;
	bool capture;
	bool webgpuReady;
	bool hdr;
	bool monospacedDigits;
	bool hasTextColor;
	bool scrollBarHorizontal;
	bool scrollBarVertical;
	bool scrollBarAutoHide;
	int cursorKind;
	int buttonRole;
	int textAlignment;
	int textColor[4];
	int borderColor[4];
	double borderWidth;
	int pixelWidth;
	int pixelHeight;
	int selectedIndex;
	int optionCount;
	char text[BTRC_WEB_DOM_TEXT_CAPACITY];
	char placeholder[BTRC_WEB_DOM_TEXT_CAPACITY];
	char tooltip[BTRC_WEB_DOM_TEXT_CAPACITY];
	char accessibilityLabel[BTRC_WEB_DOM_TEXT_CAPACITY];
	char selector[BTRC_WEB_DOM_SELECTOR_CAPACITY];
} BtrcWebDomNode;

typedef struct BtrcWebDomEventRecord {
	int kind;
	int targetId;
	double x;
	double y;
	double deltaX;
	double deltaY;
	int button;
	int keyCode;
	int modifiers;
	double value;
	int intData;
	char text[BTRC_WEB_DOM_TEXT_CAPACITY];
} BtrcWebDomEventRecord;

typedef struct BtrcWebDomState {
	bool initialized;
	bool quitRequested;
	int nextElementId;
	int focusedElementId;
	int modifiers;
	double viewportWidth;
	double viewportHeight;
	double devicePixelRatio;
	char documentTitle[BTRC_WEB_DOM_TEXT_CAPACITY];
	char clipboard[BTRC_WEB_DOM_TEXT_CAPACITY];
	BtrcWebDomNode nodes[BTRC_WEB_DOM_MAX_ELEMENTS];
	BtrcWebDomEventRecord events[BTRC_WEB_DOM_EVENT_QUEUE_CAPACITY];
	int eventHead;
	int eventCount;
	BtrcWebDomEventRecord lastEvent;
} BtrcWebDomState;

static BtrcWebDomState gWebDomState;

static void btrcWebDomCopyString(char* dst, size_t capacity, const char* src) {
	if (capacity == 0) {
		return;
	}
	if (src == NULL) {
		dst[0] = '\0';
		return;
	}
	size_t length = strlen(src);
	if (length >= capacity) {
		length = capacity - 1;
	}
	memcpy(dst, src, length);
	dst[length] = '\0';
}

static BtrcWebDomNode* btrcWebDomNodeLookup(int elementId) {
	if (elementId <= 0 || elementId >= BTRC_WEB_DOM_MAX_ELEMENTS) {
		return NULL;
	}
	if (!gWebDomState.nodes[elementId].active) {
		return NULL;
	}
	return &gWebDomState.nodes[elementId];
}

static const char* btrcWebDomCursorCss(int cursorKind) {
	switch (cursorKind) {
	case BTRC_WEB_DOM_CURSOR_TEXT:
		return "text";
	case BTRC_WEB_DOM_CURSOR_POINTER:
		return "pointer";
	case BTRC_WEB_DOM_CURSOR_CROSSHAIR:
		return "crosshair";
	case BTRC_WEB_DOM_CURSOR_RESIZE_EW:
		return "ew-resize";
	case BTRC_WEB_DOM_CURSOR_RESIZE_NS:
		return "ns-resize";
	case BTRC_WEB_DOM_CURSOR_OPEN_HAND:
		return "grab";
	case BTRC_WEB_DOM_CURSOR_CLOSED_HAND:
		return "grabbing";
	case BTRC_WEB_DOM_CURSOR_RESIZE_NWSE:
		return "nwse-resize";
	case BTRC_WEB_DOM_CURSOR_RESIZE_NESW:
		return "nesw-resize";
	default:
		return "default";
	}
}

#ifdef __EMSCRIPTEN__

EM_JS(void, btrcJsDomInit, (void), {
	if (typeof window === 'undefined' || typeof document === 'undefined') {
		return;
	}
	if (!window.__btrcWebDom) {
		window.__btrcWebDom = {
			nodes: Object.create(null),
			clipboard: '',
			modifiers: 0
		};
		window.addEventListener('resize', function() {
			if (typeof Module !== 'undefined' && Module._btrcWebDomNotifyResize) {
				Module._btrcWebDomNotifyResize(window.innerWidth || 0, window.innerHeight || 0, window.devicePixelRatio || 1.0);
			}
		});
		window.addEventListener('keydown', function(ev) {
			var mods = (ev.shiftKey ? 1 : 0) | (ev.ctrlKey ? 2 : 0) | (ev.altKey ? 4 : 0) | (ev.metaKey ? 8 : 0);
			window.__btrcWebDom.modifiers = mods;
		});
		window.addEventListener('keyup', function(ev) {
			var mods = (ev.shiftKey ? 1 : 0) | (ev.ctrlKey ? 2 : 0) | (ev.altKey ? 4 : 0) | (ev.metaKey ? 8 : 0);
			window.__btrcWebDom.modifiers = mods;
		});
	}
});

EM_JS(double, btrcJsViewportWidth, (void), {
	return (typeof window !== 'undefined' && window.innerWidth) ? window.innerWidth : 1280.0;
});

EM_JS(double, btrcJsViewportHeight, (void), {
	return (typeof window !== 'undefined' && window.innerHeight) ? window.innerHeight : 720.0;
});

EM_JS(double, btrcJsDevicePixelRatio, (void), {
	return (typeof window !== 'undefined' && window.devicePixelRatio) ? window.devicePixelRatio : 1.0;
});

EM_JS(void, btrcJsSetDocumentTitle, (const char* titlePtr), {
	if (typeof document !== 'undefined') {
		document.title = UTF8ToString(titlePtr);
	}
});

EM_JS(int, btrcJsModifierState, (void), {
	if (typeof window !== 'undefined' && window.__btrcWebDom) {
		return window.__btrcWebDom.modifiers | 0;
	}
	return 0;
});

EM_JS(void, btrcJsElementCreate, (int elementId, int kind, const char* textPtr, const char* selectorPtr), {
	if (typeof document === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var tag = 'div';
	if (kind === 3) tag = 'button';
	else if (kind === 4) tag = 'span';
	else if (kind === 5) tag = 'input';
	else if (kind === 6) tag = 'canvas';
	else if (kind === 7) tag = 'canvas';
	else if (kind === 8) tag = 'progress';
	else if (kind === 9) tag = 'meter';
	else if (kind === 10) tag = 'input';
	else if (kind === 11) tag = 'select';
	else if (kind === 12) tag = 'iframe';
	var el = document.createElement(tag);
	el.dataset.btrcId = String(elementId);
	el.style.boxSizing = 'border-box';
	if (kind === 5) {
		el.type = 'text';
		el.value = UTF8ToString(textPtr);
	} else if (kind === 10) {
		el.type = 'range';
	} else if (kind === 6) {
		var sel = UTF8ToString(selectorPtr);
		if (sel.length > 0 && sel.charAt(0) === '#') {
			el.id = sel.slice(1);
		}
	} else if (kind === 3 || kind === 4) {
		el.textContent = UTF8ToString(textPtr);
	}
	if (kind === 1) {
		el.style.position = 'relative';
		el.style.overflow = 'hidden';
	} else {
		el.style.position = 'absolute';
	}
	window.__btrcWebDom.nodes[elementId] = el;
});

EM_JS(void, btrcJsElementDestroy, (int elementId), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		if (el.parentNode) {
			el.parentNode.removeChild(el);
		}
		delete window.__btrcWebDom.nodes[elementId];
	}
});

EM_JS(void, btrcJsElementMountRoot, (int elementId, int visible), {
	if (typeof document === 'undefined' || !window.__btrcWebDom || !document.body) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	if (visible) {
		if (!el.parentNode) {
			document.body.appendChild(el);
		}
		el.style.display = '';
	} else {
		el.style.display = 'none';
	}
});

EM_JS(void, btrcJsElementInsertChild, (int parentId, int childId, int index), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var parent = window.__btrcWebDom.nodes[parentId];
	var child = window.__btrcWebDom.nodes[childId];
	if (!parent || !child) {
		return;
	}
	if (index < 0 || index >= parent.children.length) {
		parent.appendChild(child);
	} else {
		parent.insertBefore(child, parent.children[index]);
	}
});

EM_JS(void, btrcJsElementRemoveChild, (int parentId, int childId), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var parent = window.__btrcWebDom.nodes[parentId];
	var child = window.__btrcWebDom.nodes[childId];
	if (parent && child && child.parentNode === parent) {
		parent.removeChild(child);
	}
});

EM_JS(void, btrcJsElementSetRect, (int elementId, double x, double y, double w, double h), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	el.style.left = x + 'px';
	el.style.top = y + 'px';
	el.style.width = w + 'px';
	el.style.height = h + 'px';
});

EM_JS(void, btrcJsElementSetVisible, (int elementId, int visible), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.visibility = visible ? 'visible' : 'hidden';
	}
});

EM_JS(void, btrcJsElementSetEnabled, (int elementId, int enabled), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.disabled = !enabled;
		el.style.pointerEvents = enabled ? '' : 'none';
	}
});

EM_JS(void, btrcJsElementSetCursor, (int elementId, const char* cssPtr), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.cursor = UTF8ToString(cssPtr);
	}
});

EM_JS(void, btrcJsElementSetFont, (int elementId, double sizePoints, int bold), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.fontSize = sizePoints + 'pt';
		el.style.fontWeight = bold ? '700' : '400';
	}
});

EM_JS(void, btrcJsElementSetText, (int elementId, int kind, const char* textPtr), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	var text = UTF8ToString(textPtr);
	if (kind === 5) {
		el.value = text;
	} else {
		el.textContent = text;
	}
});

EM_JS(void, btrcJsElementSetPlaceholder, (int elementId, const char* textPtr), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.placeholder = UTF8ToString(textPtr);
	}
});

EM_JS(void, btrcJsElementSetTooltip, (int elementId, const char* textPtr), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.title = UTF8ToString(textPtr);
	}
});

EM_JS(void, btrcJsElementSetAccessibilityLabel, (int elementId, const char* labelPtr), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	var label = UTF8ToString(labelPtr);
	if (label.length > 0) {
		el.setAttribute('aria-label', label);
	} else {
		el.removeAttribute('aria-label');
	}
});

EM_JS(void, btrcJsElementFocus, (int elementId), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el && typeof el.focus === 'function') {
		el.focus();
	}
});

EM_JS(void, btrcJsElementSetButtonRole, (int elementId, int role), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	el.dataset.btrcRole = role === 1 ? 'primary' : (role === 2 ? 'destructive' : (role === 3 ? 'subtle' : 'default'));
	el.style.overflow = 'hidden';
	el.style.textOverflow = 'ellipsis';
	el.style.whiteSpace = 'nowrap';
});

EM_JS(void, btrcJsElementSetMonospacedDigits, (int elementId, int enabled), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.fontVariantNumeric = enabled ? 'tabular-nums' : '';
	}
});

EM_JS(void, btrcJsElementSetTextColor, (int elementId, int custom, int r, int g, int b, int a), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.color = custom ? ('rgba(' + r + ',' + g + ',' + b + ',' + (a / 255.0) + ')') : '';
	}
});

EM_JS(void, btrcJsElementSetAlignment, (int elementId, int alignment), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.textAlign = alignment === 1 ? 'center' : (alignment === 2 ? 'right' : 'left');
	}
});

EM_JS(void, btrcJsElementSetPanelBorder, (int elementId, int r, int g, int b, int a, double width), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	if (width > 0.0) {
		el.style.border = width + 'px solid rgba(' + r + ',' + g + ',' + b + ',' + (a / 255.0) + ')';
	} else {
		el.style.border = 'none';
	}
});

EM_JS(void, btrcJsElementSetScrollBars, (int elementId, int horizontal, int vertical, int autoHide), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	el.style.overflowX = horizontal ? (autoHide ? 'auto' : 'scroll') : 'hidden';
	el.style.overflowY = vertical ? (autoHide ? 'auto' : 'scroll') : 'hidden';
});

EM_JS(void, btrcJsElementSetFlexLayout, (int elementId, int vertical, double spacing, int alignment), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	el.style.display = 'flex';
	el.style.flexDirection = vertical ? 'column' : 'row';
	el.style.gap = spacing + 'px';
	el.style.alignItems = alignment === 1 ? 'center' : (alignment === 2 ? 'flex-end' : 'flex-start');
});

EM_JS(void, btrcJsElementSetPadding, (int elementId, double top, double right, double bottom, double left), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.padding = top + 'px ' + right + 'px ' + bottom + 'px ' + left + 'px';
	}
});

EM_JS(void, btrcJsElementSetPanelStyle, (int elementId, int r, int g, int b, int a, double radius, int appearance), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	el.style.backgroundColor = 'rgba(' + r + ',' + g + ',' + b + ',' + (a / 255.0) + ')';
	el.style.borderRadius = radius + 'px';
	el.style.colorScheme = appearance === 1 ? 'dark' : (appearance === 0 ? 'light' : '');
});

EM_JS(void, btrcJsElementSetGridLayout, (int elementId, int cols, int rows, double colGap, double rowGap), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	el.style.display = 'grid';
	el.style.gridTemplateColumns = 'repeat(' + cols + ', auto)';
	el.style.gridTemplateRows = 'repeat(' + rows + ', auto)';
	el.style.columnGap = colGap + 'px';
	el.style.rowGap = rowGap + 'px';
});

EM_JS(void, btrcJsElementSetScrollOffset, (int elementId, double x, double y), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.overflow = 'auto';
		el.scrollLeft = x;
		el.scrollTop = y;
	}
});

EM_JS(void, btrcJsElementSetRange, (int elementId, double minVal, double maxVal, double stepVal), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.min = String(minVal);
		el.max = String(maxVal);
		el.step = stepVal > 0 ? String(stepVal) : 'any';
	}
});

EM_JS(void, btrcJsElementSetValue, (int elementId, double value), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.value = String(value);
	}
});

EM_JS(void, btrcJsElementClearOptions, (int elementId), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.innerHTML = '';
	}
});

EM_JS(void, btrcJsElementAddOption, (int elementId, const char* keyPtr, const char* titlePtr, int enabled), {
	if (typeof document === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	var opt = document.createElement('option');
	opt.value = UTF8ToString(keyPtr);
	opt.textContent = UTF8ToString(titlePtr);
	opt.disabled = !enabled;
	el.appendChild(opt);
});

EM_JS(void, btrcJsElementSetSelectedIndex, (int elementId, int index), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.selectedIndex = index;
	}
});

EM_JS(void, btrcJsElementSetIframeSrcDoc, (int elementId, const char* htmlPtr), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.setAttribute('sandbox', 'allow-scripts');
		el.srcdoc = UTF8ToString(htmlPtr);
	}
});

EM_JS(void, btrcJsElementPostIframeMessage, (int elementId, const char* jsonPtr), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el && el.contentWindow) {
		el.contentWindow.postMessage(UTF8ToString(jsonPtr), '*');
	}
});

EM_JS(void, btrcJsClipboardWrite, (const char* textPtr), {
	var text = UTF8ToString(textPtr);
	if (typeof window !== 'undefined' && window.__btrcWebDom) {
		window.__btrcWebDom.clipboard = text;
	}
	if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
		navigator.clipboard.writeText(text).catch(function() {});
	}
});

EM_JS(void, btrcJsAlert, (const char* titlePtr, const char* msgPtr), {
	if (typeof window !== 'undefined' && typeof window.alert === 'function') {
		var title = UTF8ToString(titlePtr);
		var message = UTF8ToString(msgPtr);
		window.alert(title ? (title + '\n\n' + message) : message);
	}
});

EM_JS(int, btrcJsConfirm, (const char* titlePtr, const char* msgPtr), {
	if (typeof window !== 'undefined' && typeof window.confirm === 'function') {
		var title = UTF8ToString(titlePtr);
		var message = UTF8ToString(msgPtr);
		return window.confirm(title ? (title + '\n\n' + message) : message) ? 0 : 1;
	}
	return -1;
});

EM_JS(int, btrcJsCanvasConfigureWebGPU, (int elementId, int pixelWidth, int pixelHeight, int hdr), {
	if (typeof window === 'undefined' || !window.__btrcWebDom) {
		return 0;
	}
	var canvas = window.__btrcWebDom.nodes[elementId];
	if (!canvas) {
		return 0;
	}
	canvas.width = pixelWidth > 0 ? pixelWidth : 1;
	canvas.height = pixelHeight > 0 ? pixelHeight : 1;
	if (typeof navigator === 'undefined' || !navigator.gpu) {
		return 0;
	}
	var ctx = canvas.getContext('webgpu');
	if (!ctx) {
		return 0;
	}
	canvas.dataset.btrcWebgpuHdr = hdr ? '1' : '0';
	return 1;
});

EM_JS(int, btrcJsCanvasSupportsHDR, (void), {
	if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
		return window.matchMedia('(dynamic-range: high)').matches ? 1 : 0;
	}
	return 0;
});

EMSCRIPTEN_KEEPALIVE void btrcWebDomNotifyResize(double width, double height, double dpr) {
	gWebDomState.viewportWidth = width > 0.0 ? width : 1.0;
	gWebDomState.viewportHeight = height > 0.0 ? height : 1.0;
	gWebDomState.devicePixelRatio = dpr > 0.0 ? dpr : 1.0;
	btrcWebDomPushEvent(
		BTRC_WEB_DOM_EVENT_RESIZE,
		0,
		gWebDomState.viewportWidth,
		gWebDomState.viewportHeight,
		gWebDomState.devicePixelRatio,
		0.0,
		0,
		0,
		gWebDomState.modifiers,
		0.0,
		0,
		""
	);
}

#endif /* __EMSCRIPTEN__ */

bool btrcWebDomInit(void) {
	if (!gWebDomState.initialized) {
		memset(&gWebDomState, 0, sizeof(gWebDomState));
		gWebDomState.initialized = true;
		gWebDomState.nextElementId = 1;
		gWebDomState.viewportWidth = 1280.0;
		gWebDomState.viewportHeight = 720.0;
		gWebDomState.devicePixelRatio = 1.0;
#ifdef __EMSCRIPTEN__
		btrcJsDomInit();
		gWebDomState.viewportWidth = btrcJsViewportWidth();
		gWebDomState.viewportHeight = btrcJsViewportHeight();
		gWebDomState.devicePixelRatio = btrcJsDevicePixelRatio();
#endif
	}
	return true;
}

void btrcWebDomShutdown(void) {
#ifdef __EMSCRIPTEN__
	for (int id = 1; id < BTRC_WEB_DOM_MAX_ELEMENTS; id++) {
		if (gWebDomState.nodes[id].active) {
			btrcJsElementDestroy(id);
		}
	}
#endif
	memset(&gWebDomState, 0, sizeof(gWebDomState));
}

bool btrcWebDomIsInitialized(void) {
	return gWebDomState.initialized;
}

double btrcWebDomViewportWidth(void) {
#ifdef __EMSCRIPTEN__
	if (gWebDomState.initialized) {
		gWebDomState.viewportWidth = btrcJsViewportWidth();
	}
#endif
	return gWebDomState.viewportWidth > 0.0 ? gWebDomState.viewportWidth : 1280.0;
}

double btrcWebDomViewportHeight(void) {
#ifdef __EMSCRIPTEN__
	if (gWebDomState.initialized) {
		gWebDomState.viewportHeight = btrcJsViewportHeight();
	}
#endif
	return gWebDomState.viewportHeight > 0.0 ? gWebDomState.viewportHeight : 720.0;
}

double btrcWebDomDevicePixelRatio(void) {
#ifdef __EMSCRIPTEN__
	if (gWebDomState.initialized) {
		gWebDomState.devicePixelRatio = btrcJsDevicePixelRatio();
	}
#endif
	return gWebDomState.devicePixelRatio > 0.0 ? gWebDomState.devicePixelRatio : 1.0;
}

void btrcWebDomSetDocumentTitle(const char* title) {
	btrcWebDomCopyString(gWebDomState.documentTitle, sizeof(gWebDomState.documentTitle), title);
#ifdef __EMSCRIPTEN__
	btrcJsSetDocumentTitle(gWebDomState.documentTitle);
#endif
}

const char* btrcWebDomDocumentTitle(void) {
	return gWebDomState.documentTitle;
}

uint64_t btrcWebDomMonotonicNowNs(void) {
#ifdef __EMSCRIPTEN__
	double ms = emscripten_get_now();
	return ms > 0.0 ? (uint64_t)(ms * 1000000.0) : 0ULL;
#else
	struct timespec ts;
	if (timespec_get(&ts, TIME_UTC) != TIME_UTC) {
		return 0ULL;
	}
	return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
#endif
}

int btrcWebDomModifierState(void) {
#ifdef __EMSCRIPTEN__
	if (gWebDomState.initialized) {
		gWebDomState.modifiers = btrcJsModifierState();
	}
#endif
	return gWebDomState.modifiers;
}

bool btrcWebDomRequestWake(void) {
	if (!gWebDomState.initialized) {
		return false;
	}
	return btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_WAKE, 0, 0.0, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, 0, "");
}

void btrcWebDomRequestQuit(void) {
	gWebDomState.quitRequested = true;
	(void)btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_QUIT, 0, 0.0, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, 0, "");
}

bool btrcWebDomQuitRequested(void) {
	return gWebDomState.quitRequested;
}

int btrcWebDomElementCreate(int kind, const char* text) {
	if (!gWebDomState.initialized) {
		btrcWebDomInit();
	}
	int id = 0;
	for (int probe = 0; probe < BTRC_WEB_DOM_MAX_ELEMENTS - 1; probe++) {
		int candidate = ((gWebDomState.nextElementId - 1 + probe) % (BTRC_WEB_DOM_MAX_ELEMENTS - 1)) + 1;
		if (!gWebDomState.nodes[candidate].active) {
			id = candidate;
			gWebDomState.nextElementId = (candidate % (BTRC_WEB_DOM_MAX_ELEMENTS - 1)) + 1;
			break;
		}
	}
	if (id == 0) {
		return 0;
	}
	BtrcWebDomNode* node = &gWebDomState.nodes[id];
	memset(node, 0, sizeof(*node));
	node->active = true;
	node->kind = kind;
	node->visible = true;
	node->enabled = true;
	node->bordered = true;
	node->scrollBarHorizontal = true;
	node->scrollBarVertical = true;
	node->scrollBarAutoHide = true;
	node->fontSize = 14.0;
	node->selectedIndex = -1;
	btrcWebDomCopyString(node->text, sizeof(node->text), text);
	if (kind == BTRC_WEB_DOM_ELEMENT_CANVAS) {
		snprintf(node->selector, sizeof(node->selector), "#btrc-gpu-canvas-%d", id);
	}
#ifdef __EMSCRIPTEN__
	btrcJsElementCreate(id, kind, node->text, node->selector);
#endif
	return id;
}

void btrcWebDomElementDestroy(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	if (node->parentId > 0) {
		btrcWebDomElementRemoveChild(node->parentId, elementId);
	}
	for (int i = 0; i < node->childCount; i++) {
		BtrcWebDomNode* child = btrcWebDomNodeLookup(node->children[i]);
		if (child != NULL && child->parentId == elementId) {
			child->parentId = 0;
		}
	}
#ifdef __EMSCRIPTEN__
	btrcJsElementDestroy(elementId);
#endif
	memset(node, 0, sizeof(*node));
}

bool btrcWebDomElementExists(int elementId) {
	return btrcWebDomNodeLookup(elementId) != NULL;
}

void btrcWebDomElementMountRoot(int elementId, bool visible) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->visible = visible;
#ifdef __EMSCRIPTEN__
	btrcJsElementMountRoot(elementId, visible ? 1 : 0);
#endif
}

void btrcWebDomElementAppendChild(int parentId, int childId) {
	BtrcWebDomNode* parent = btrcWebDomNodeLookup(parentId);
	if (parent == NULL) {
		return;
	}
	btrcWebDomElementInsertBefore(parentId, childId, parent->childCount);
}

void btrcWebDomElementInsertBefore(int parentId, int childId, int index) {
	BtrcWebDomNode* parent = btrcWebDomNodeLookup(parentId);
	BtrcWebDomNode* child = btrcWebDomNodeLookup(childId);
	if (parent == NULL || child == NULL || parentId == childId) {
		return;
	}
	if (child->parentId > 0) {
		btrcWebDomElementRemoveChild(child->parentId, childId);
	}
	if (parent->childCount >= BTRC_WEB_DOM_MAX_CHILDREN) {
		return;
	}
	int clamped = index;
	if (clamped < 0) {
		clamped = 0;
	}
	if (clamped > parent->childCount) {
		clamped = parent->childCount;
	}
	for (int i = parent->childCount; i > clamped; i--) {
		parent->children[i] = parent->children[i - 1];
	}
	parent->children[clamped] = childId;
	parent->childCount++;
	child->parentId = parentId;
#ifdef __EMSCRIPTEN__
	btrcJsElementInsertChild(parentId, childId, clamped);
#endif
}

void btrcWebDomElementRemoveChild(int parentId, int childId) {
	BtrcWebDomNode* parent = btrcWebDomNodeLookup(parentId);
	BtrcWebDomNode* child = btrcWebDomNodeLookup(childId);
	if (parent == NULL) {
		return;
	}
	int found = -1;
	for (int i = 0; i < parent->childCount; i++) {
		if (parent->children[i] == childId) {
			found = i;
			break;
		}
	}
	if (found >= 0) {
		for (int i = found; i + 1 < parent->childCount; i++) {
			parent->children[i] = parent->children[i + 1];
		}
		parent->childCount--;
		parent->children[parent->childCount] = 0;
	}
	if (child != NULL && child->parentId == parentId) {
		child->parentId = 0;
	}
#ifdef __EMSCRIPTEN__
	btrcJsElementRemoveChild(parentId, childId);
#endif
}

int btrcWebDomElementChildCount(int parentId) {
	BtrcWebDomNode* parent = btrcWebDomNodeLookup(parentId);
	return parent != NULL ? parent->childCount : 0;
}

void btrcWebDomElementSetRect(int elementId, double x, double y, double width, double height) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->x = x;
	node->y = y;
	node->width = width > 0.0 ? width : 0.0;
	node->height = height > 0.0 ? height : 0.0;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetRect(elementId, node->x, node->y, node->width, node->height);
#endif
}

void btrcWebDomElementSetVisible(int elementId, bool visible) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->visible = visible;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetVisible(elementId, visible ? 1 : 0);
#endif
}

void btrcWebDomElementSetEnabled(int elementId, bool enabled) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->enabled = enabled;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetEnabled(elementId, enabled ? 1 : 0);
#endif
}

void btrcWebDomElementSetCursor(int elementId, int cursorKind) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->cursorKind = cursorKind;
	const char* css = btrcWebDomCursorCss(cursorKind);
	(void)css;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetCursor(elementId, css);
#endif
}

void btrcWebDomElementSetFont(int elementId, double sizePoints, bool bold) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->fontSize = sizePoints;
	node->bold = bold;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetFont(elementId, sizePoints, bold ? 1 : 0);
#endif
}

void btrcWebDomElementSetText(int elementId, const char* text) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	btrcWebDomCopyString(node->text, sizeof(node->text), text);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetText(elementId, node->kind, node->text);
#endif
}

const char* btrcWebDomElementText(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->text : "";
}

void btrcWebDomElementSetPlaceholder(int elementId, const char* placeholder) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	btrcWebDomCopyString(node->placeholder, sizeof(node->placeholder), placeholder);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetPlaceholder(elementId, node->placeholder);
#endif
}

void btrcWebDomElementSetTooltip(int elementId, const char* tooltip) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	btrcWebDomCopyString(node->tooltip, sizeof(node->tooltip), tooltip);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetTooltip(elementId, node->tooltip);
#endif
}

void btrcWebDomElementSetAccessibilityLabel(int elementId, const char* label) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	btrcWebDomCopyString(node->accessibilityLabel, sizeof(node->accessibilityLabel), label);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetAccessibilityLabel(elementId, node->accessibilityLabel);
#endif
}

void btrcWebDomElementFocus(int elementId) {
	if (btrcWebDomNodeLookup(elementId) == NULL) {
		return;
	}
	gWebDomState.focusedElementId = elementId;
#ifdef __EMSCRIPTEN__
	btrcJsElementFocus(elementId);
#endif
}

void btrcWebDomElementSetButtonRole(int elementId, int role) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->buttonRole = (role >= 0 && role <= 3) ? role : 0;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetButtonRole(elementId, node->buttonRole);
#endif
}

void btrcWebDomElementSetMonospacedDigits(int elementId, bool enabled) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->monospacedDigits = enabled;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetMonospacedDigits(elementId, enabled ? 1 : 0);
#endif
}

void btrcWebDomElementSetTextColor(int elementId, bool custom, int red, int green, int blue, int alpha) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->hasTextColor = custom;
	node->textColor[0] = red;
	node->textColor[1] = green;
	node->textColor[2] = blue;
	node->textColor[3] = alpha;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetTextColor(elementId, custom ? 1 : 0, red, green, blue, alpha);
#endif
}

void btrcWebDomElementSetAlignment(int elementId, int alignment) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->textAlignment = (alignment >= 0 && alignment <= 2) ? alignment : 0;
	node->centered = node->textAlignment == 1;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetAlignment(elementId, node->textAlignment);
#endif
}

void btrcWebDomElementSetSelected(int elementId, bool selected) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node != NULL) {
		node->selected = selected;
	}
}

void btrcWebDomElementSetCentered(int elementId, bool centered) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node != NULL) {
		node->centered = centered;
	}
}

void btrcWebDomElementSetWrapping(int elementId, bool wrapping) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node != NULL) {
		node->wrapping = wrapping;
	}
}

void btrcWebDomElementSetSecondary(int elementId, bool secondary) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node != NULL) {
		node->secondary = secondary;
	}
}

void btrcWebDomElementSetBordered(int elementId, bool bordered) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node != NULL) {
		node->bordered = bordered;
	}
}

void btrcWebDomElementSetTransparent(int elementId, bool transparent) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node != NULL) {
		node->transparent = transparent;
	}
}

void btrcWebDomElementSetFlexLayout(int elementId, bool vertical, double spacing, int alignment) {
	if (btrcWebDomNodeLookup(elementId) == NULL) {
		return;
	}
#ifdef __EMSCRIPTEN__
	btrcJsElementSetFlexLayout(elementId, vertical ? 1 : 0, spacing, alignment);
#else
	(void)vertical;
	(void)spacing;
	(void)alignment;
#endif
}

void btrcWebDomElementSetPadding(int elementId, double top, double right, double bottom, double left) {
	if (btrcWebDomNodeLookup(elementId) == NULL) {
		return;
	}
#ifdef __EMSCRIPTEN__
	btrcJsElementSetPadding(elementId, top, right, bottom, left);
#else
	(void)top;
	(void)right;
	(void)bottom;
	(void)left;
#endif
}

void btrcWebDomElementSetPanelStyle(int elementId, int red, int green, int blue, int alpha, double radius, int appearance) {
	if (btrcWebDomNodeLookup(elementId) == NULL) {
		return;
	}
#ifdef __EMSCRIPTEN__
	btrcJsElementSetPanelStyle(elementId, red, green, blue, alpha, radius, appearance);
#else
	(void)red;
	(void)green;
	(void)blue;
	(void)alpha;
	(void)radius;
	(void)appearance;
#endif
}

void btrcWebDomElementSetPanelBorder(int elementId, int red, int green, int blue, int alpha, double width) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->borderColor[0] = red;
	node->borderColor[1] = green;
	node->borderColor[2] = blue;
	node->borderColor[3] = alpha;
	node->borderWidth = width > 0.0 ? width : 0.0;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetPanelBorder(elementId, red, green, blue, alpha, node->borderWidth);
#endif
}

void btrcWebDomElementSetGridLayout(int elementId, int columns, int rows, double columnSpacing, double rowSpacing) {
	if (btrcWebDomNodeLookup(elementId) == NULL) {
		return;
	}
#ifdef __EMSCRIPTEN__
	btrcJsElementSetGridLayout(elementId, columns, rows, columnSpacing, rowSpacing);
#else
	(void)columns;
	(void)rows;
	(void)columnSpacing;
	(void)rowSpacing;
#endif
}

void btrcWebDomElementSetScrollSize(int elementId, double width, double height) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->scrollWidth = width > 0.0 ? width : 0.0;
	node->scrollHeight = height > 0.0 ? height : 0.0;
}

void btrcWebDomElementSetScrollOffset(int elementId, double x, double y) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->scrollX = x > 0.0 ? x : 0.0;
	node->scrollY = y > 0.0 ? y : 0.0;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetScrollOffset(elementId, node->scrollX, node->scrollY);
#endif
}

void btrcWebDomElementSetScrollBars(int elementId, bool horizontal, bool vertical, bool autoHide) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->scrollBarHorizontal = horizontal;
	node->scrollBarVertical = vertical;
	node->scrollBarAutoHide = autoHide;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetScrollBars(elementId, horizontal ? 1 : 0, vertical ? 1 : 0, autoHide ? 1 : 0);
#endif
}

void btrcWebDomElementSetRange(int elementId, double minimum, double maximum, double step) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->minimum = minimum;
	node->maximum = maximum;
	node->step = step;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetRange(elementId, minimum, maximum, step);
#endif
}

void btrcWebDomElementSetValue(int elementId, double value) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->value = value;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetValue(elementId, value);
#endif
}

void btrcWebDomElementClearOptions(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->optionCount = 0;
	node->selectedIndex = -1;
#ifdef __EMSCRIPTEN__
	btrcJsElementClearOptions(elementId);
#endif
}

void btrcWebDomElementAddOption(int elementId, const char* key, const char* title, bool enabled) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->optionCount++;
#ifdef __EMSCRIPTEN__
	btrcJsElementAddOption(elementId, key != NULL ? key : "", title != NULL ? title : "", enabled ? 1 : 0);
#else
	(void)key;
	(void)title;
	(void)enabled;
#endif
}

void btrcWebDomElementSetSelectedIndex(int elementId, int index) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->selectedIndex = index;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetSelectedIndex(elementId, index);
#endif
}

void btrcWebDomElementSetImageRGBA(int elementId, int width, int height, const unsigned char* pixels) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->pixelWidth = width > 0 ? width : 0;
	node->pixelHeight = height > 0 ? height : 0;
	(void)pixels;
}

void btrcWebDomElementSetIframeSrcDoc(int elementId, const char* htmlDocument) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	btrcWebDomCopyString(node->text, sizeof(node->text), htmlDocument);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetIframeSrcDoc(elementId, node->text);
#endif
}

void btrcWebDomElementPostIframeMessage(int elementId, const char* json) {
	if (btrcWebDomNodeLookup(elementId) == NULL) {
		return;
	}
#ifdef __EMSCRIPTEN__
	btrcJsElementPostIframeMessage(elementId, json != NULL ? json : "null");
#else
	(void)json;
#endif
}

bool btrcWebDomClipboardWrite(const char* text) {
	btrcWebDomCopyString(gWebDomState.clipboard, sizeof(gWebDomState.clipboard), text);
#ifdef __EMSCRIPTEN__
	btrcJsClipboardWrite(gWebDomState.clipboard);
#endif
	return true;
}

const char* btrcWebDomClipboardRead(void) {
	return gWebDomState.clipboard;
}

void btrcWebDomAlert(const char* title, const char* message) {
#ifdef __EMSCRIPTEN__
	btrcJsAlert(title != NULL ? title : "", message != NULL ? message : "");
#else
	(void)title;
	(void)message;
#endif
}

int btrcWebDomConfirm(const char* title, const char* message) {
#ifdef __EMSCRIPTEN__
	return btrcJsConfirm(title != NULL ? title : "", message != NULL ? message : "");
#else
	(void)title;
	(void)message;
	return 0;
#endif
}

bool btrcWebDomPushEvent(
	int kind,
	int targetId,
	double x,
	double y,
	double deltaX,
	double deltaY,
	int button,
	int keyCode,
	int modifiers,
	double value,
	int intData,
	const char* text
) {
	if (gWebDomState.eventCount >= BTRC_WEB_DOM_EVENT_QUEUE_CAPACITY) {
		return false;
	}
	int slot = (gWebDomState.eventHead + gWebDomState.eventCount) % BTRC_WEB_DOM_EVENT_QUEUE_CAPACITY;
	BtrcWebDomEventRecord* record = &gWebDomState.events[slot];
	record->kind = kind;
	record->targetId = targetId;
	record->x = x;
	record->y = y;
	record->deltaX = deltaX;
	record->deltaY = deltaY;
	record->button = button;
	record->keyCode = keyCode;
	record->modifiers = modifiers;
	record->value = value;
	record->intData = intData;
	btrcWebDomCopyString(record->text, sizeof(record->text), text);
	gWebDomState.eventCount++;
	return true;
}

int btrcWebDomPollEvent(void) {
	if (gWebDomState.eventCount == 0) {
		memset(&gWebDomState.lastEvent, 0, sizeof(gWebDomState.lastEvent));
		return BTRC_WEB_DOM_EVENT_NONE;
	}
	gWebDomState.lastEvent = gWebDomState.events[gWebDomState.eventHead];
	gWebDomState.eventHead = (gWebDomState.eventHead + 1) % BTRC_WEB_DOM_EVENT_QUEUE_CAPACITY;
	gWebDomState.eventCount--;
	return gWebDomState.lastEvent.kind;
}

int btrcWebDomEventTarget(void) { return gWebDomState.lastEvent.targetId; }
double btrcWebDomEventX(void) { return gWebDomState.lastEvent.x; }
double btrcWebDomEventY(void) { return gWebDomState.lastEvent.y; }
double btrcWebDomEventDeltaX(void) { return gWebDomState.lastEvent.deltaX; }
double btrcWebDomEventDeltaY(void) { return gWebDomState.lastEvent.deltaY; }
int btrcWebDomEventButton(void) { return gWebDomState.lastEvent.button; }
int btrcWebDomEventKey(void) { return gWebDomState.lastEvent.keyCode; }
int btrcWebDomEventModifiers(void) { return gWebDomState.lastEvent.modifiers; }
double btrcWebDomEventValue(void) { return gWebDomState.lastEvent.value; }
int btrcWebDomEventIntData(void) { return gWebDomState.lastEvent.intData; }
const char* btrcWebDomEventText(void) { return gWebDomState.lastEvent.text; }

int btrcWebDomCanvasCreate(double width, double height, bool capture) {
	int id = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_CANVAS, "");
	BtrcWebDomNode* node = btrcWebDomNodeLookup(id);
	if (node == NULL) {
		return 0;
	}
	node->capture = capture;
	node->width = width > 0.0 ? width : 0.0;
	node->height = height > 0.0 ? height : 0.0;
	double dpr = btrcWebDomDevicePixelRatio();
	node->pixelWidth = (int)(node->width * dpr);
	node->pixelHeight = (int)(node->height * dpr);
	return id;
}

const char* btrcWebDomCanvasSelector(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->selector : "";
}

void btrcWebDomCanvasSetPixelSize(int elementId, int pixelWidth, int pixelHeight) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->pixelWidth = pixelWidth > 0 ? pixelWidth : 0;
	node->pixelHeight = pixelHeight > 0 ? pixelHeight : 0;
#ifdef __EMSCRIPTEN__
	(void)btrcJsCanvasConfigureWebGPU(elementId, node->pixelWidth, node->pixelHeight, node->hdr ? 1 : 0);
#endif
}

int btrcWebDomCanvasPixelWidth(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->pixelWidth : 0;
}

int btrcWebDomCanvasPixelHeight(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->pixelHeight : 0;
}

bool btrcWebDomCanvasConfigureWebGPU(int elementId, int pixelWidth, int pixelHeight, bool hdr) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL || node->kind != BTRC_WEB_DOM_ELEMENT_CANVAS) {
		return false;
	}
	node->pixelWidth = pixelWidth > 0 ? pixelWidth : 1;
	node->pixelHeight = pixelHeight > 0 ? pixelHeight : 1;
	node->hdr = hdr;
#ifdef __EMSCRIPTEN__
	node->webgpuReady = btrcJsCanvasConfigureWebGPU(elementId, node->pixelWidth, node->pixelHeight, hdr ? 1 : 0) != 0;
#else
	node->webgpuReady = true;
#endif
	return node->webgpuReady;
}

bool btrcWebDomCanvasIsWebGPUReady(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL && node->webgpuReady;
}

bool btrcWebDomCanvasSupportsHDR(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return false;
	}
#ifdef __EMSCRIPTEN__
	return btrcJsCanvasSupportsHDR() != 0;
#else
	return node->hdr;
#endif
}
