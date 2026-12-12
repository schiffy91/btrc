/* The ARIA mirror and the hidden textarea of WebAccessibility.h. The page
 * keeps their state in window.__btrcAria. */
#include "WebAccessibility.h"

#include <stdlib.h>

#ifdef __EMSCRIPTEN__
#include <emscripten.h>

EM_JS(void, btrcJsAriaInstallState, (void), {
	if (typeof window === "undefined" || window.__btrcAria) return;
	var roles = ["group", "button", "checkbox", "radio", "switch", "slider", "", "textbox", "link", "img", "list", "listitem",
		"heading", "tab", "tablist", "menuitem", "region", "progressbar", "dialog"];
	var commands = {
		"deleteBackward:": "Backspace", "deleteForward:": "Delete", "insertNewline:": "Enter", "insertTab:": "Tab",
		"moveLeft:": "ArrowLeft", "moveRight:": "ArrowRight", "moveUp:": "ArrowUp", "moveDown:": "ArrowDown",
		"moveToBeginningOfLine:": "Home", "moveToEndOfLine:": "End", "cancelOperation:": "Escape"
	};
	var a = {
		mirrors: Object.create(null),
		inputs: Object.create(null),
		next: 1,
		actions: [],
		texts: [],
		taken: null,
		read: null,
		roles: roles,
		commands: commands,
		wake: function() {
			if (window.__btrcWebDom && window.__btrcWebDom.pushEvent) window.__btrcWebDom.pushEvent(2, 0);
		},
		keyOf: function(lo, hi) { return (hi >>> 0) + ":" + (lo >>> 0); },
		/* UTF-8 bytes in the first `units` UTF-16 units of text. */
		bytes: function(text, units) { return lengthBytesUTF8(text.slice(0, units)); },
		takes: function(el, action) {
			if (el.getAttribute("aria-disabled") === "true") return false;
			var role = Number(el.dataset.btrcRole);
			if (action === 1) return [1, 2, 3, 4, 8, 11, 13, 15].indexOf(role) >= 0;
			if (action === 2 || action === 3) return role === 5;
			if (action === 4) return true;
			if (action === 5) return role === 18 || role === 0;
			return false;
		},
		queue: function(m, el, action) {
			if (m.syncing || !a.takes(el, action)) return false;
			a.actions.push({mirror: m.id, key: el.dataset.btrcKey, action: action});
			a.wake();
			return true;
		},
		bind: function(m, el) {
			el.addEventListener("click", function(ev) {
				ev.stopPropagation();
				a.queue(m, el, 1);
			});
			el.addEventListener("keydown", function(ev) {
				var action = 0;
				if (ev.key === "Enter" || ev.key === " ") action = 1;
				else if (ev.key === "ArrowUp" || ev.key === "ArrowRight") action = 2;
				else if (ev.key === "ArrowDown" || ev.key === "ArrowLeft") action = 3;
				else if (ev.key === "Escape") action = 5;
				if (action && a.takes(el, action)) {
					ev.preventDefault();
					ev.stopPropagation();
					a.queue(m, el, action);
				}
			});
			el.addEventListener("focus", function(ev) {
				ev.stopPropagation();
				a.queue(m, el, 4);
			});
		},
		place: function(m) {
			var canvas = m.element;
			m.root.style.left = canvas.offsetLeft + "px";
			m.root.style.top = canvas.offsetTop + "px";
			m.root.style.width = canvas.offsetWidth + "px";
			m.root.style.height = canvas.offsetHeight + "px";
		},
		ordered: function(m) { return Array.prototype.slice.call(m.root.querySelectorAll("[data-btrc-key]")); },
	};
	window.__btrcAria = a;
});

/* An element's role, name, text and states from its node. */
EM_JS(void, btrcJsAriaInstallAttributes, (void), {
	var a = window.__btrcAria;
	if (a.attributes) return;
	var roles = a.roles;
	a.attributes = function(el, n) {
		el.dataset.btrcRole = String(n.role);
		var role = roles[n.role] || "";
		if (role) el.setAttribute("role", role); else el.removeAttribute("role");
		var interactive = [1, 2, 3, 4, 5, 7, 8, 11, 13, 15].indexOf(n.role) >= 0;
		var disabled = (n.state & 1) !== 0;
		el.tabIndex = interactive && !disabled ? 0 : -1;
		if (disabled) el.setAttribute("aria-disabled", "true"); else el.removeAttribute("aria-disabled");
		if (n.hint) el.setAttribute("aria-description", n.hint); else el.removeAttribute("aria-description");
		var text = "";
		if (n.role === 6) {
			text = n.value || n.label;
			if (n.value && n.label) el.setAttribute("aria-label", n.label); else el.removeAttribute("aria-label");
		} else {
			if (n.label) el.setAttribute("aria-label", n.label); else el.removeAttribute("aria-label");
			if (n.role === 7) text = n.value;
		}
		var own = null;
		for (var c = el.firstChild; c; c = c.nextSibling) { if (c.nodeType === 3) { own = c; break; } }
		if (text) {
			if (!own) { own = document.createTextNode(""); el.insertBefore(own, el.firstChild); }
			if (own.data !== text) own.data = text;
		} else if (own) {
			el.removeChild(own);
		}
		var checkable = n.role === 2 || n.role === 3 || n.role === 4;
		var checked = (n.state & 16) ? "mixed" : ((n.state & 8) ? "true" : "false");
		if (checkable) el.setAttribute("aria-checked", checked); else el.removeAttribute("aria-checked");
		if (n.role === 1 && (n.state & 8)) el.setAttribute("aria-pressed", "true"); else el.removeAttribute("aria-pressed");
		if (n.state & 4) el.setAttribute("aria-selected", "true");
		else if (n.role === 13 || n.role === 11) el.setAttribute("aria-selected", "false");
		else el.removeAttribute("aria-selected");
		if (n.state & 32) el.setAttribute("aria-expanded", "true");
		else if (n.state & 64) el.setAttribute("aria-expanded", "false");
		else el.removeAttribute("aria-expanded");
		if (n.role === 12) el.setAttribute("aria-level", "2"); else el.removeAttribute("aria-level");
		if (n.role === 18) el.setAttribute("aria-modal", "true"); else el.removeAttribute("aria-modal");
		if (n.role === 5 || n.role === 17) {
			el.setAttribute("aria-valuemin", String(n.minimum));
			el.setAttribute("aria-valuemax", String(n.maximum));
			el.setAttribute("aria-valuenow", String(n.current));
			if (n.value) el.setAttribute("aria-valuetext", n.value); else el.removeAttribute("aria-valuetext");
		} else {
			["aria-valuemin", "aria-valuemax", "aria-valuenow", "aria-valuetext"].forEach(function(name) { el.removeAttribute(name); });
		}
	};
});

/* Brings the mirror to the pending nodes: creates, moves and removes
 * elements, and focuses the one the drawn view focuses. */
EM_JS(void, btrcJsAriaInstallCommit, (void), {
	var a = window.__btrcAria;
	if (a.commit) return;
	a.commit = function(m) {
		a.place(m);
		var keep = Object.create(null);
		var byKey = Object.create(null);
		m.pending.forEach(function(n) { byKey[n.key] = n; });
		var focus = null;
		m.syncing = true;
		m.pending.forEach(function(n) {
			var el = m.nodes[n.key];
			if (!el) {
				el = document.createElement("div");
				el.dataset.btrcKey = n.key;
				el.style.position = "absolute";
				el.style.boxSizing = "border-box";
				el.style.overflow = "hidden";
				el.style.whiteSpace = "nowrap";
				el.style.color = "transparent";
				a.bind(m, el);
				m.nodes[n.key] = el;
			}
			keep[n.key] = true;
			var parent = byKey[n.parent] ? m.nodes[n.parent] : m.root;
			var px = byKey[n.parent] ? byKey[n.parent].x : 0;
			var py = byKey[n.parent] ? byKey[n.parent].y : 0;
			if (el.parentNode !== parent || parent.lastElementChild !== el) parent.appendChild(el);
			el.style.left = (n.x - px) + "px";
			el.style.top = (n.y - py) + "px";
			el.style.width = n.width + "px";
			el.style.height = n.height + "px";
			a.attributes(el, n);
			if (n.state & 2) focus = el;
		});
		Object.keys(m.nodes).forEach(function(key) {
			if (keep[key]) return;
			var el = m.nodes[key];
			if (el.parentNode) el.parentNode.removeChild(el);
			delete m.nodes[key];
		});
		var active = document.activeElement;
		var mine = !active || active === document.body || active === m.element || m.root.contains(active);
		if (focus && mine && active !== focus) focus.focus({preventScroll: true});
		m.syncing = false;
		m.pending = [];
	};
});

static void btrcJsAriaInstall(void) {
	btrcJsAriaInstallState();
	btrcJsAriaInstallAttributes();
	btrcJsAriaInstallCommit();
}

EM_JS(int, btrcJsAriaOpen, (int elementId), {
	var a = window.__btrcAria;
	var canvas = document.querySelector("[data-btrc-id='" + elementId + "']");
	if (!a || !canvas || !canvas.parentNode) return 0;
	var root = document.createElement("div");
	root.dataset.btrcAria = "mirror";
	root.style.position = "absolute";
	root.style.pointerEvents = "none";
	root.style.opacity = "0";
	root.style.overflow = "visible";
	var polite = document.createElement("div");
	polite.setAttribute("aria-live", "polite");
	var assertive = document.createElement("div");
	assertive.setAttribute("aria-live", "assertive");
	[polite, assertive].forEach(function(live) {
		live.style.position = "absolute";
		live.style.width = "1px";
		live.style.height = "1px";
		live.style.overflow = "hidden";
		root.appendChild(live);
	});
	canvas.parentNode.insertBefore(root, canvas.nextSibling);
	var id = a.next++;
	a.mirrors[id] = {id: id, element: canvas, root: root, polite: polite, assertive: assertive, nodes: Object.create(null), pending: [], syncing: false};
	a.place(a.mirrors[id]);
	return id;
});

EM_JS(void, btrcJsAriaBegin, (int mirror), {
	var m = window.__btrcAria && window.__btrcAria.mirrors[mirror];
	if (m) m.pending = [];
});

EM_JS(void, btrcJsAriaAdd, (int mirror, int keyLo, int keyHi, int parentLo, int parentHi, int role, const char *label, const char *value, const char *hint,
	double x, double y, double width, double height, int state, double minimum, double maximum, double current), {
	var a = window.__btrcAria;
	var m = a && a.mirrors[mirror];
	if (!m) return;
	m.pending.push({key: a.keyOf(keyLo, keyHi), parent: parentHi === -1 && parentLo === -1 ? "" : a.keyOf(parentLo, parentHi), role: role,
		label: UTF8ToString(label), value: UTF8ToString(value), hint: UTF8ToString(hint), x: x, y: y, width: width, height: height,
		state: state, minimum: minimum, maximum: maximum, current: current});
});

EM_JS(void, btrcJsAriaCommit, (int mirror), {
	var a = window.__btrcAria;
	var m = a && a.mirrors[mirror];
	if (m) a.commit(m);
});

EM_JS(void, btrcJsAriaAnnounce, (int mirror, const char *text, int assertive), {
	var m = window.__btrcAria && window.__btrcAria.mirrors[mirror];
	if (!m) return;
	var live = assertive ? m.assertive : m.polite;
	live.textContent = UTF8ToString(text);
});

EM_JS(void, btrcJsAriaClose, (int mirror), {
	var a = window.__btrcAria;
	var m = a && a.mirrors[mirror];
	if (!m) return;
	if (m.root.parentNode) m.root.parentNode.removeChild(m.root);
	delete a.mirrors[mirror];
	a.actions = a.actions.filter(function(item) { return item.mirror !== mirror; });
});

EM_JS(int, btrcJsAriaCount, (int mirror), {
	var a = window.__btrcAria;
	var m = a && a.mirrors[mirror];
	return m ? a.ordered(m).length : 0;
});

EM_JS(int, btrcJsAriaRead, (int mirror, int index), {
	var a = window.__btrcAria;
	var m = a && a.mirrors[mirror];
	var el = m ? a.ordered(m)[index] : null;
	if (!el) return 0;
	var role = el.getAttribute("role") || "text";
	var own = "";
	for (var c = el.firstChild; c; c = c.nextSibling) { if (c.nodeType === 3) own += c.data; }
	var value = own;
	if (el.hasAttribute("aria-valuenow")) value = el.getAttribute("aria-valuenow");
	else if (el.hasAttribute("aria-checked")) value = {"true": "1", "false": "0", "mixed": "2"}[el.getAttribute("aria-checked")];
	var depth = 0;
	for (var p = el.parentNode; p && p !== m.root; p = p.parentNode) { if (p.dataset && p.dataset.btrcKey) depth++; }
	var box = el.getBoundingClientRect();
	var origin = m.root.getBoundingClientRect();
	a.read = {role: role, label: el.getAttribute("aria-label") || own, value: value, depth: depth,
		enabled: el.getAttribute("aria-disabled") !== "true", focused: document.activeElement === el,
		x: box.left - origin.left, y: box.top - origin.top, width: box.width, height: box.height};
	return 1;
});

EM_JS(char *, btrcJsAriaReadText, (int field), {
	var r = window.__btrcAria.read;
	return stringToNewUTF8(String(field === 0 ? r.role : field === 1 ? r.label : r.value));
});

EM_JS(double, btrcJsAriaReadNumber, (int field), {
	var r = window.__btrcAria.read;
	return [r.depth, r.enabled ? 1 : 0, r.focused ? 1 : 0, r.x, r.y, r.width, r.height][field];
});

EM_JS(int, btrcJsAriaPerform, (int mirror, int index, int action), {
	var a = window.__btrcAria;
	var m = a && a.mirrors[mirror];
	var el = m ? a.ordered(m)[index] : null;
	if (!el || !a.takes(el, action)) return 0;
	var before = a.actions.length;
	if (action === 1) el.click();
	else if (action === 4) el.focus({preventScroll: true});
	else {
		var key = action === 2 ? "ArrowUp" : action === 3 ? "ArrowDown" : "Escape";
		el.dispatchEvent(new KeyboardEvent("keydown", {key: key, bubbles: true, cancelable: true}));
	}
	if (action === 4 && document.activeElement === el && a.actions.length === before) a.queue(m, el, 4);
	return a.actions.length > before ? 1 : 0;
});

EM_JS(int, btrcJsAriaHit, (int mirror, double x, double y), {
	var a = window.__btrcAria;
	var m = a && a.mirrors[mirror];
	if (!m) return -1;
	var origin = m.root.getBoundingClientRect();
	var found = -1;
	a.ordered(m).forEach(function(el, index) {
		var box = el.getBoundingClientRect();
		var left = box.left - origin.left, top = box.top - origin.top;
		if (x >= left && y >= top && x < left + box.width && y < top + box.height) found = index;
	});
	return found;
});

EM_JS(int, btrcJsAriaKeyPart, (int mirror, int index, int high), {
	var a = window.__btrcAria;
	var m = a && a.mirrors[mirror];
	var el = m ? a.ordered(m)[index] : null;
	if (!el) return -1;
	var parts = el.dataset.btrcKey.split(":");
	return Number(parts[high ? 0 : 1]) | 0;
});

EM_JS(int, btrcJsAriaTake, (void), {
	var a = window.__btrcAria;
	if (!a || !a.actions.length) return 0;
	var item = a.actions.shift();
	var parts = item.key.split(":");
	a.taken = {mirror: item.mirror, hi: Number(parts[0]) | 0, lo: Number(parts[1]) | 0};
	return item.action;
});

EM_JS(int, btrcJsAriaTaken, (int field), {
	var t = window.__btrcAria.taken;
	return field === 0 ? t.mirror : field === 1 ? t.lo : t.hi;
});

EM_JS(int, btrcJsTextOpen, (int elementId), {
	var a = window.__btrcAria;
	var canvas = document.querySelector("[data-btrc-id='" + elementId + "']");
	if (!a || !canvas || !canvas.parentNode) return 0;
	var area = document.createElement("textarea");
	area.dataset.btrcTextInput = "caret";
	area.setAttribute("autocomplete", "off");
	area.setAttribute("autocorrect", "off");
	area.setAttribute("autocapitalize", "off");
	area.setAttribute("spellcheck", "false");
	area.setAttribute("aria-label", "Text input");
	area.style.position = "absolute";
	area.style.opacity = "0";
	area.style.padding = "0";
	area.style.border = "0";
	area.style.margin = "0";
	area.style.resize = "none";
	area.style.overflow = "hidden";
	area.style.width = "1px";
	area.style.height = "1px";
	area.style.left = canvas.offsetLeft + "px";
	area.style.top = canvas.offsetTop + "px";
	canvas.parentNode.insertBefore(area, canvas.nextSibling);
	var id = a.next++;
	var t = {id: id, element: canvas, area: area, composing: false, selection: null};
	a.inputs[id] = t;
	var report = function(kind, text, start, length) {
		a.texts.push({input: id, kind: kind, text: text, start: start, length: length});
		a.wake();
	};
	area.addEventListener("compositionstart", function() { t.composing = true; });
	area.addEventListener("compositionupdate", function(ev) {
		var data = ev.data || "";
		var selection = t.selection || {start: a.bytes(data, data.length), length: 0};
		t.selection = null;
		report(2, data, selection.start, selection.length);
	});
	area.addEventListener("compositionend", function(ev) {
		t.composing = false;
		report(2, "", 0, 0);
		if (ev.data) report(1, ev.data, 0, 0);
		area.value = "";
	});
	area.addEventListener("input", function(ev) {
		if (ev.isComposing || t.composing || ev.inputType === "insertCompositionText") return;
		if (ev.inputType === "insertLineBreak" || ev.inputType === "insertParagraph") report(3, "insertNewline:", 0, 0);
		else if (ev.inputType === "deleteContentBackward") report(3, "deleteBackward:", 0, 0);
		else if (ev.inputType === "deleteContentForward") report(3, "deleteForward:", 0, 0);
		else if (ev.data) report(1, ev.data, 0, 0);
		area.value = "";
	});
	area.addEventListener("keydown", function(ev) {
		if (ev.isComposing || t.composing) return;
		var name = "";
		var word = ev.altKey || ev.ctrlKey;
		if (ev.key === "Backspace") name = word ? "deleteWordBackward:" : "deleteBackward:";
		else if (ev.key === "Delete") name = "deleteForward:";
		else if (ev.key === "Enter") name = "insertNewline:";
		else if (ev.key === "Tab") name = ev.shiftKey ? "insertBacktab:" : "insertTab:";
		else if (ev.key === "Escape") name = "cancelOperation:";
		else if (ev.key === "ArrowLeft") name = ev.shiftKey ? "moveLeftAndModifySelection:" : word ? "moveWordLeft:" : "moveLeft:";
		else if (ev.key === "ArrowRight") name = ev.shiftKey ? "moveRightAndModifySelection:" : word ? "moveWordRight:" : "moveRight:";
		else if (ev.key === "ArrowUp") name = "moveUp:";
		else if (ev.key === "ArrowDown") name = "moveDown:";
		else if (ev.key === "Home") name = "moveToBeginningOfLine:";
		else if (ev.key === "End") name = "moveToEndOfLine:";
		else if ((ev.metaKey || ev.ctrlKey) && (ev.key === "a" || ev.key === "A")) name = "selectAll:";
		if (!name) return;
		ev.preventDefault();
		report(3, name, 0, 0);
	});
	return id;
});

EM_JS(int, btrcJsTextActivate, (int input, int active), {
	var t = window.__btrcAria && window.__btrcAria.inputs[input];
	if (!t) return 0;
	if (active) {
		t.area.focus({preventScroll: true});
		return document.activeElement === t.area ? 1 : 0;
	}
	if (t.composing) {
		t.composing = false;
		window.__btrcAria.texts.push({input: input, kind: 2, text: "", start: 0, length: 0});
	}
	t.area.value = "";
	if (document.activeElement === t.area) t.area.blur();
	return 1;
});

EM_JS(int, btrcJsTextIsActive, (int input), {
	var t = window.__btrcAria && window.__btrcAria.inputs[input];
	return t && document.activeElement === t.area ? 1 : 0;
});

EM_JS(void, btrcJsTextSetCaret, (int input, double x, double y, double width, double height), {
	var t = window.__btrcAria && window.__btrcAria.inputs[input];
	if (!t) return;
	t.area.style.left = (t.element.offsetLeft + x) + "px";
	t.area.style.top = (t.element.offsetTop + y) + "px";
	t.area.style.width = Math.max(1, width) + "px";
	t.area.style.height = Math.max(1, height) + "px";
	t.area.style.fontSize = Math.max(1, height) + "px";
	t.area.style.lineHeight = Math.max(1, height) + "px";
});

EM_JS(void, btrcJsTextClose, (int input), {
	var a = window.__btrcAria;
	var t = a && a.inputs[input];
	if (!t) return;
	if (t.area.parentNode) t.area.parentNode.removeChild(t.area);
	delete a.inputs[input];
	a.texts = a.texts.filter(function(item) { return item.input !== input; });
});

EM_JS(int, btrcJsTextDeliver, (int input, int kind, const char *text, int start, int length, int keyCode), {
	var a = window.__btrcAria;
	var t = a && a.inputs[input];
	if (!t) return 0;
	var data = UTF8ToString(text);
	var area = t.area;
	var before = a.texts.length;
	if (kind === 1) {
		area.value = data;
		area.dispatchEvent(new InputEvent("input", {inputType: "insertText", data: data, bubbles: true}));
	} else if (kind === 2) {
		if (data) {
			if (!t.composing) area.dispatchEvent(new CompositionEvent("compositionstart", {data: "", bubbles: true}));
			t.selection = {start: start, length: length};
			area.value = data;
			area.dispatchEvent(new CompositionEvent("compositionupdate", {data: data, bubbles: true}));
		} else {
			if (!t.composing) return 0;
			area.dispatchEvent(new CompositionEvent("compositionend", {data: "", bubbles: true}));
		}
	} else if (kind === 3) {
		var key = a.commands[data];
		if (!key) return 0;
		area.dispatchEvent(new KeyboardEvent("keydown", {key: key, bubbles: true, cancelable: true}));
	} else {
		var down = new KeyboardEvent("keydown", {key: data, keyCode: keyCode, bubbles: true, cancelable: true});
		var typed = area.dispatchEvent(down);
		if (typed && data.length > 0 && data.charCodeAt(0) >= 32 && !t.composing) {
			area.value = data;
			area.dispatchEvent(new InputEvent("input", {inputType: "insertText", data: data, bubbles: true}));
		}
		area.dispatchEvent(new KeyboardEvent("keyup", {key: data, keyCode: keyCode, bubbles: true}));
	}
	return a.texts.length > before ? 1 : 0;
});

EM_JS(double, btrcJsTextCaret, (int input, int component), {
	var t = window.__btrcAria && window.__btrcAria.inputs[input];
	if (!t) return 0;
	var box = t.area.getBoundingClientRect();
	return [box.left + window.scrollX, box.top + window.scrollY, box.width, box.height][component];
});

EM_JS(int, btrcJsTextTake, (void), {
	var a = window.__btrcAria;
	if (!a || !a.texts.length) return 0;
	a.taken = a.texts.shift();
	return a.taken.kind;
});

EM_JS(int, btrcJsTextTaken, (int field), {
	var t = window.__btrcAria.taken;
	return field === 0 ? t.input : field === 1 ? t.start : t.length;
});

EM_JS(char *, btrcJsTextTakenText, (void), { return stringToNewUTF8(window.__btrcAria.taken.text); });

#else

/* Off the web nothing mirrors the tree: the host build links the same
 * bridge and every request finds no browser. */
static int btrcJsAriaOpen(int elementId) { (void)elementId; return 0; }
static void btrcJsAriaBegin(int mirror) { (void)mirror; }
static void btrcJsAriaAdd(int mirror, int keyLo, int keyHi, int parentLo, int parentHi, int role, const char *label, const char *value, const char *hint, double x, double y, double width, double height, int state, double minimum, double maximum, double current) { (void)mirror; (void)keyLo; (void)keyHi; (void)parentLo; (void)parentHi; (void)role; (void)label; (void)value; (void)hint; (void)x; (void)y; (void)width; (void)height; (void)state; (void)minimum; (void)maximum; (void)current; }
static void btrcJsAriaCommit(int mirror) { (void)mirror; }
static void btrcJsAriaAnnounce(int mirror, const char *text, int assertive) { (void)mirror; (void)text; (void)assertive; }
static void btrcJsAriaClose(int mirror) { (void)mirror; }
static int btrcJsAriaCount(int mirror) { (void)mirror; return 0; }
static int btrcJsAriaRead(int mirror, int index) { (void)mirror; (void)index; return 0; }
static char *btrcJsAriaReadText(int field) { (void)field; return NULL; }
static double btrcJsAriaReadNumber(int field) { (void)field; return 0.0; }
static int btrcJsAriaPerform(int mirror, int index, int action) { (void)mirror; (void)index; (void)action; return 0; }
static int btrcJsAriaHit(int mirror, double x, double y) { (void)mirror; (void)x; (void)y; return -1; }
static int btrcJsAriaKeyPart(int mirror, int index, int high) { (void)mirror; (void)index; (void)high; return 0; }
static int btrcJsAriaTake(void) { return 0; }
static int btrcJsAriaTaken(int field) { (void)field; return 0; }
static int btrcJsTextOpen(int elementId) { (void)elementId; return 0; }
static int btrcJsTextActivate(int input, int active) { (void)input; (void)active; return 0; }
static int btrcJsTextIsActive(int input) { (void)input; return 0; }
static void btrcJsTextSetCaret(int input, double x, double y, double width, double height) { (void)input; (void)x; (void)y; (void)width; (void)height; }
static void btrcJsTextClose(int input) { (void)input; }
static int btrcJsTextDeliver(int input, int kind, const char *text, int start, int length, int keyCode) { (void)input; (void)kind; (void)text; (void)start; (void)length; (void)keyCode; return 0; }
static double btrcJsTextCaret(int input, int component) { (void)input; (void)component; return 0.0; }
static int btrcJsTextTake(void) { return 0; }
static int btrcJsTextTaken(int field) { (void)field; return 0; }
static char *btrcJsTextTakenText(void) { return NULL; }
static void btrcJsAriaInstall(void) {}

#endif

static char *readRole = NULL, *readLabel = NULL, *readValue = NULL, *takenText = NULL;

static void keep(char **slot, char *text) {
	free(*slot);
	*slot = text;
}

static unsigned int low(long long value) { return (unsigned int)((unsigned long long)value & 0xffffffffu); }
static unsigned int high(long long value) { return (unsigned int)((unsigned long long)value >> 32); }
static long long joined(int lo, int hi) { return (long long)(((unsigned long long)(unsigned int)hi << 32) | (unsigned int)lo); }

int btrcWebAccessibilityOpen(int elementId) {
	btrcJsAriaInstall();
	return btrcJsAriaOpen(elementId);
}

void btrcWebAccessibilityBegin(int mirror) { btrcJsAriaBegin(mirror); }

void btrcWebAccessibilityAdd(int mirror, long long key, long long parent, int role, const char *label, const char *value, const char *hint,
	double x, double y, double width, double height, unsigned int state, double minimum, double maximum, double current) {
	btrcJsAriaAdd(mirror, (int)low(key), (int)high(key), (int)low(parent), (int)high(parent), role, label, value, hint, x, y, width, height, (int)state,
		minimum, maximum, current);
}

void btrcWebAccessibilityCommit(int mirror) { btrcJsAriaCommit(mirror); }
void btrcWebAccessibilityAnnounce(int mirror, const char *text, bool assertive) { btrcJsAriaAnnounce(mirror, text, assertive ? 1 : 0); }
void btrcWebAccessibilityClose(int mirror) { btrcJsAriaClose(mirror); }
int btrcWebAccessibilityExposedCount(int mirror) { return btrcJsAriaCount(mirror); }

bool btrcWebAccessibilityRead(int mirror, int index) {
	if (!btrcJsAriaRead(mirror, index)) { return false; }
	keep(&readRole, btrcJsAriaReadText(0));
	keep(&readLabel, btrcJsAriaReadText(1));
	keep(&readValue, btrcJsAriaReadText(2));
	return true;
}

const char *btrcWebAccessibilityReadRole(void) { return readRole ? readRole : ""; }
const char *btrcWebAccessibilityReadLabel(void) { return readLabel ? readLabel : ""; }
const char *btrcWebAccessibilityReadValue(void) { return readValue ? readValue : ""; }
int btrcWebAccessibilityReadDepth(void) { return (int)btrcJsAriaReadNumber(0); }
bool btrcWebAccessibilityReadEnabled(void) { return btrcJsAriaReadNumber(1) != 0.0; }
bool btrcWebAccessibilityReadFocused(void) { return btrcJsAriaReadNumber(2) != 0.0; }
double btrcWebAccessibilityReadX(void) { return btrcJsAriaReadNumber(3); }
double btrcWebAccessibilityReadY(void) { return btrcJsAriaReadNumber(4); }
double btrcWebAccessibilityReadWidth(void) { return btrcJsAriaReadNumber(5); }
double btrcWebAccessibilityReadHeight(void) { return btrcJsAriaReadNumber(6); }
bool btrcWebAccessibilityPerform(int mirror, int index, int action) { return btrcJsAriaPerform(mirror, index, action) != 0; }

long long btrcWebAccessibilityKeyAt(int mirror, double x, double y) {
	int index = btrcJsAriaHit(mirror, x, y);
	if (index < 0) { return -1; }
	return joined(btrcJsAriaKeyPart(mirror, index, 0), btrcJsAriaKeyPart(mirror, index, 1));
}

int btrcWebAccessibilityTakeAction(void) {
	btrcJsAriaInstall();
	return btrcJsAriaTake();
}

int btrcWebAccessibilityTakenMirror(void) { return btrcJsAriaTaken(0); }
long long btrcWebAccessibilityTakenKey(void) { return joined(btrcJsAriaTaken(1), btrcJsAriaTaken(2)); }

int btrcWebTextInputOpen(int elementId) {
	btrcJsAriaInstall();
	return btrcJsTextOpen(elementId);
}

bool btrcWebTextInputActivate(int input, bool active) { return btrcJsTextActivate(input, active ? 1 : 0) != 0; }
bool btrcWebTextInputIsActive(int input) { return btrcJsTextIsActive(input) != 0; }
void btrcWebTextInputSetCaret(int input, double x, double y, double width, double height) { btrcJsTextSetCaret(input, x, y, width, height); }
void btrcWebTextInputClose(int input) { btrcJsTextClose(input); }
bool btrcWebTextInputDeliverText(int input, const char *text) { return btrcJsTextDeliver(input, 1, text, 0, 0, 0) != 0; }

bool btrcWebTextInputDeliverComposition(int input, const char *text, int start, int length) {
	return btrcJsTextDeliver(input, 2, text, start, length, 0) != 0;
}

bool btrcWebTextInputDeliverCommand(int input, const char *name) { return btrcJsTextDeliver(input, 3, name, 0, 0, 0) != 0; }
bool btrcWebTextInputDeliverKey(int input, const char *characters, int keyCode) { return btrcJsTextDeliver(input, 4, characters, 0, 0, keyCode) != 0; }
double btrcWebTextInputCaret(int input, int component) { return btrcJsTextCaret(input, component); }

int btrcWebTextInputTake(void) {
	btrcJsAriaInstall();
	int kind = btrcJsTextTake();
	if (kind) { keep(&takenText, btrcJsTextTakenText()); }
	return kind;
}

int btrcWebTextInputTakenInput(void) { return btrcJsTextTaken(0); }
const char *btrcWebTextInputTakenText(void) { return takenText ? takenText : ""; }
int btrcWebTextInputTakenStart(void) { return btrcJsTextTaken(1); }
int btrcWebTextInputTakenLength(void) { return btrcJsTextTaken(2); }
