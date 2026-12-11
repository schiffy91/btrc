/* The browser's appearance settings: see Appearance.h.
 *
 * Each reading asks `window.matchMedia` or, for the accent, a hidden
 * element whose `color` is the CSS `AccentColor` system colour. The watch
 * listens for `change` on the four media queries and counts the events; the
 * provider reads the count from `poll`, so the program decides when a change
 * is acted on and JavaScript never calls back into the program.
 *
 * Strict C11 under emcc: an EM_JS block expands to whole declarations, so
 * none is followed by a semicolon, and its JavaScript is a macro argument,
 * so its parentheses outside string literals must balance. */
#ifndef __EMSCRIPTEN__
#error "Web/Appearance.c reads the browser's media features and builds only with Emscripten"
#endif

#include "Appearance.h"

#include <emscripten.h>

EM_JS(int, btrcWebAppearanceMatches, (int feature), {
	if (typeof window === "undefined" || typeof window.matchMedia !== "function") { return 0; }
	var queries = ["(prefers-color-scheme: dark)", "(prefers-contrast: more)", "(forced-colors: active)", "(prefers-reduced-transparency: reduce)"];
	return window.matchMedia(queries[feature]).matches ? 1 : 0;
})

EM_JS(unsigned int, btrcWebAppearanceAccentProbe, (void), {
	if (typeof document === "undefined" || !document.documentElement || typeof getComputedStyle !== "function") { return 0; }
	if (typeof CSS === "undefined" || typeof CSS.supports !== "function" || !CSS.supports("color", "AccentColor")) { return 0; }
	var probe = document.createElement("span");
	probe.style.display = "none";
	probe.style.color = "AccentColor";
	document.documentElement.appendChild(probe);
	var text = getComputedStyle(probe).color;
	probe.remove();
	var parts = text.indexOf("rgb") === 0 ? text.match(/[0-9.]+/g) : null;
	if (!parts || parts.length < 3) { return 0; }
	var channel = function (value) { return Math.max(0, Math.min(255, Math.round(parseFloat(value)))); };
	return ((channel(parts[0]) << 24) | (channel(parts[1]) << 16) | (channel(parts[2]) << 8) | 255) >>> 0;
})

EM_JS(void, btrcWebAppearanceListen, (int add), {
	if (typeof window === "undefined" || typeof window.matchMedia !== "function") { return; }
	var state = Module.btrcAppearance;
	if (!state) {
		state = Module.btrcAppearance = { changes: 0, watchers: 0, lists: [] };
		state.counted = function () { state.changes = (state.changes + 1) >>> 0; };
	}
	if (add) {
		state.watchers++;
		if (state.watchers !== 1) { return; }
		["(prefers-color-scheme: dark)", "(prefers-contrast: more)", "(forced-colors: active)", "(prefers-reduced-transparency: reduce)"].forEach(function (query) {
			var list = window.matchMedia(query);
			list.addEventListener("change", state.counted);
			state.lists.push(list);
		});
		return;
	}
	if (state.watchers === 0) { return; }
	state.watchers--;
	if (state.watchers !== 0) { return; }
	state.lists.forEach(function (list) { list.removeEventListener("change", state.counted); });
	state.lists = [];
})

EM_JS(unsigned int, btrcWebAppearanceCount, (void), {
	return Module.btrcAppearance ? Module.btrcAppearance.changes : 0;
})

bool btrcWebAppearanceDark(void) {
    return btrcWebAppearanceMatches(0) != 0;
}

uint32_t btrcWebAppearanceAccent(void) {
    return (uint32_t)btrcWebAppearanceAccentProbe();
}

bool btrcWebAppearanceHighContrast(void) {
    return btrcWebAppearanceMatches(1) != 0 || btrcWebAppearanceMatches(2) != 0;
}

bool btrcWebAppearanceReducedTransparency(void) {
    return btrcWebAppearanceMatches(3) != 0;
}

void btrcWebAppearanceWatch(void) {
    btrcWebAppearanceListen(1);
}

void btrcWebAppearanceUnwatch(void) {
    btrcWebAppearanceListen(0);
}

uint32_t btrcWebAppearanceChanges(void) {
    return (uint32_t)btrcWebAppearanceCount();
}
