#include "WebDomMaterial.h"
#include "WebDom.h"

#include <string.h>

#ifdef __EMSCRIPTEN__
#include <emscripten.h>
#endif

typedef struct MaterialView {
	int element;
	double blur;
	int tint[4];
	double radius;
} MaterialView;

static MaterialView views[BTRC_WEB_DOM_MATERIAL_VIEW_LIMIT];

/* The blur for each MaterialViewKind, in CSS pixels: window, sidebar, bar,
 * popover, sheet. The ones that blend behind the window show the page
 * behind the application's element. */
static const double blurs[5] = {30.0, 24.0, 20.0, 28.0, 30.0};

static MaterialView* viewOf(int elementId) {
	if (elementId <= 0) { return NULL; }
	for (int index = 0; index < BTRC_WEB_DOM_MATERIAL_VIEW_LIMIT; index++) {
		if (views[index].element == elementId) { return &views[index]; }
	}
	return NULL;
}

#ifdef __EMSCRIPTEN__

EM_JS(int, btrcJsMaterialSupported, (void), {
	if (typeof CSS === "undefined" || !CSS.supports) return 0;
	return CSS.supports("backdrop-filter", "blur(1px)") || CSS.supports("-webkit-backdrop-filter", "blur(1px)") ? 1 : 0;
});

EM_JS(void, btrcJsMaterialStyle, (int elementId, double blur, int r, int g, int b, int a, double radius), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) return;
	var filter = "blur(" + blur + "px) saturate(180%)";
	el.style.backdropFilter = filter;
	el.style.webkitBackdropFilter = filter;
	el.style.backgroundColor = "rgba(" + r + "," + g + "," + b + "," + (a / 255.0) + ")";
	el.style.borderRadius = radius + "px";
	el.style.pointerEvents = "none";
	el.dataset.btrcMaterial = "1";
});

#endif

static void apply(const MaterialView* view) {
#ifdef __EMSCRIPTEN__
	btrcJsMaterialStyle(view->element, view->blur, view->tint[0], view->tint[1], view->tint[2], view->tint[3], view->radius);
#else
	(void)view;
#endif
}

const char* btrcWebDomMaterialLimitation(void) {
#ifdef __EMSCRIPTEN__
	if (!btrcJsMaterialSupported()) { return "the browser does not support CSS backdrop-filter"; }
#endif
	return NULL;
}

int btrcWebDomMaterialCreate(int kind) {
	if (kind < 0 || kind > 4) { return 0; }
	MaterialView* slot = NULL;
	for (int index = 0; index < BTRC_WEB_DOM_MATERIAL_VIEW_LIMIT && slot == NULL; index++) {
		if (views[index].element == 0) { slot = &views[index]; }
	}
	if (slot == NULL) { return 0; }
	int elementId = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_CONTAINER, "");
	if (elementId <= 0) { return 0; }
	/* An application that shut down with a view still open left its slot behind, and element numbers start over. */
	MaterialView* stale = viewOf(elementId);
	if (stale != NULL) {
		memset(stale, 0, sizeof *stale);
		slot = stale;
	}
	slot->element = elementId;
	slot->blur = blurs[kind];
	apply(slot);
	return elementId;
}

void btrcWebDomMaterialRelease(int elementId) {
	MaterialView* view = viewOf(elementId);
	if (view != NULL) { memset(view, 0, sizeof *view); }
}

static int channel(int value) { return value < 0 ? 0 : (value > 255 ? 255 : value); }

void btrcWebDomMaterialSetTint(int elementId, int red, int green, int blue, int alpha) {
	MaterialView* view = viewOf(elementId);
	if (view == NULL) { return; }
	view->tint[0] = channel(red);
	view->tint[1] = channel(green);
	view->tint[2] = channel(blue);
	view->tint[3] = channel(alpha);
	apply(view);
}

void btrcWebDomMaterialSetCornerRadius(int elementId, double radius) {
	MaterialView* view = viewOf(elementId);
	if (view == NULL) { return; }
	view->radius = radius > 0.0 ? radius : 0.0;
	apply(view);
}

double btrcWebDomMaterialTestBlur(int elementId) {
	const MaterialView* view = viewOf(elementId);
	return view == NULL ? -1.0 : view->blur;
}

int btrcWebDomMaterialTestTintAlpha(int elementId) {
	const MaterialView* view = viewOf(elementId);
	return view == NULL ? -1 : view->tint[3];
}

double btrcWebDomMaterialTestCornerRadius(int elementId) {
	const MaterialView* view = viewOf(elementId);
	return view == NULL ? -1.0 : view->radius;
}
