/* A stand-in for the browser, for running the Web provider's page code under
 * node. It draws nothing: elements keep the properties set on them, every 2D
 * context logs the calls and property writes it receives, frames count their
 * close() calls, and __page lets the driver fire the events a page would. */
(function() {
	var page = { listeners: Object.create(null), observers: [], closedFrames: 0, lastReply: null };

	var show = function(value) {
		if (typeof value === "number" || typeof value === "boolean" || typeof value === "string") return String(value);
		return "#";
	};

	var makeContext = function(element) {
		var log = element.log = [];
		var values = Object.create(null);
		return new Proxy({}, {
			get: function(target, name) {
				if (typeof name !== "string") return undefined;
				if (name in values) return values[name];
				return function() {
					log.push(name + "(" + Array.prototype.map.call(arguments, show).join(",") + ")");
					if (name === "measureText") return { width: 40, fontBoundingBoxAscent: 14 };
					if (name === "createLinearGradient" || name === "createRadialGradient") {
						return { addColorStop: function(offset, color) { log.push("addColorStop(" + offset + "," + color + ")"); } };
					}
					return undefined;
				};
			},
			set: function(target, name, value) {
				values[name] = value;
				log.push(name + "=" + show(value));
				return true;
			}
		});
	};

	var makeElement = function(tag) {
		var style = {};
		style.setProperty = function(name, value) { style[name] = value; };
		style.removeProperty = function(name) { delete style[name]; };
		var element = {
			tagName: String(tag).toUpperCase(),
			nodeType: 1,
			style: style,
			dataset: {},
			children: [],
			parentNode: null,
			width: 300,
			height: 150,
			textContent: "",
			className: "",
			addEventListener: function() {},
			removeEventListener: function() {},
			setAttribute: function() {},
			removeAttribute: function() {},
			appendChild: function(child) { child.parentNode = element; element.children.push(child); return child; },
			insertBefore: function(child) { child.parentNode = element; element.children.push(child); return child; },
			removeChild: function(child) {
				var at = element.children.indexOf(child);
				if (at >= 0) element.children.splice(at, 1);
				child.parentNode = null;
				return child;
			},
			getContext: function() {
				if (!element.context) element.context = makeContext(element);
				return element.context;
			},
			getBoundingClientRect: function() {
				return { left: 0, top: 0, width: parseFloat(style.width) || 0, height: parseFloat(style.height) || 0 };
			}
		};
		return element;
	};

	var body = makeElement("body");
	globalThis.document = {
		body: body,
		head: makeElement("head"),
		documentElement: makeElement("html"),
		createElement: makeElement,
		getElementById: function() { return null; },
		addEventListener: function() {},
		removeEventListener: function() {}
	};

	globalThis.window = {
		location: { origin: "https://app.example" },
		devicePixelRatio: 2,
		innerWidth: 800,
		innerHeight: 600,
		addEventListener: function(type, listener) {
			if (!page.listeners[type]) page.listeners[type] = [];
			page.listeners[type].push(listener);
		},
		removeEventListener: function() {},
		setTimeout: function(callback, delay) { return setTimeout(callback, delay); },
		clearTimeout: function(id) { clearTimeout(id); },
		getComputedStyle: function(element) { return element.style; },
		matchMedia: function() { return { matches: false, addEventListener: function() {}, addListener: function() {} }; }
	};

	var Frame = function(width, height) {
		this.closed = false;
		this.close = function() {
			if (this.closed) throw new Error("frame closed twice");
			this.closed = true;
			page.closedFrames++;
		};
	};
	globalThis.VideoFrame = function(width, height) {
		Frame.call(this);
		this.displayWidth = width;
		this.displayHeight = height;
	};
	globalThis.ImageBitmap = function(width, height) {
		Frame.call(this);
		this.width = width;
		this.height = height;
	};
	globalThis.ImageData = function(data, width, height) {
		this.data = data;
		this.width = width;
		this.height = height;
	};
	globalThis.ResizeObserver = function(callback) {
		this.callback = callback;
		this.observed = [];
		this.observe = function(element) { if (this.observed.indexOf(element) < 0) this.observed.push(element); };
		this.unobserve = function(element) {
			var at = this.observed.indexOf(element);
			if (at >= 0) this.observed.splice(at, 1);
		};
		page.observers.push(this);
	};

	/* Fire an event of the window at its listeners, as the browser would. */
	page.dispatch = function(type, event) {
		var listeners = page.listeners[type] || [];
		for (var index = 0; index < listeners.length; index++) listeners[index](event);
	};
	/* Report a size change of every observed element. */
	page.resized = function() {
		for (var index = 0; index < page.observers.length; index++) {
			if (page.observers[index].observed.length > 0) page.observers[index].callback([]);
		}
	};
	page.observedCount = function() {
		var count = 0;
		for (var index = 0; index < page.observers.length; index++) count += page.observers[index].observed.length;
		return count;
	};
	globalThis.__page = page;
})();
