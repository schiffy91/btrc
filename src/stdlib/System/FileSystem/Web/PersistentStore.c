/* The browser's storage behind the page's in-memory files (PersistentStore.h).
 *
 * Module.btrcStore keeps the registered roots and the storage. Each saved
 * entry is named by its absolute path: in OPFS as nested directories and
 * files, in IndexedDB as one record a path in the store "entries" of the
 * database "btrc-files", {dir: true} or {dir: false, data: bytes}. A file
 * is written again only when its inode, size or modification time changed
 * since it was last saved or restored. */

#include "PersistentStore.h"

#include <emscripten.h>
#include <stddef.h>

/* The store's state, path helpers and the choice of storage. */
EM_JS(void, btrcJsStoreInstallCore, (void), {
	if (Module.btrcStore) return;
	var S = {roots: [], backend: "", ops: null, stamps: Object.create(null)};
	Module.btrcStore = S;
	S.segments = function(path) { return path.split("/").filter(function(part) { return part.length > 0; }); };
	S.under = function(path) {
		return S.roots.some(function(root) { return path === root || path.indexOf(root + "/") === 0; });
	};
	S.parent = function(path) { var cut = path.lastIndexOf("/"); return cut <= 0 ? "/" : path.slice(0, cut); };
	S.stamp = function(path) { var stat = FS.stat(path); return stat.ino + ":" + stat.size + ":" + (+stat.mtime); };
	S.forget = function(path) {
		for (var key in S.stamps) {
			if (key === path || key.indexOf(path + "/") === 0) delete S.stamps[key];
		}
	};
	S.open = async function() {
		if (S.backend) return S.backend;
		var writable = typeof FileSystemFileHandle !== "undefined" && "createWritable" in FileSystemFileHandle.prototype;
		try {
			if (writable && typeof navigator !== "undefined" && navigator.storage && typeof navigator.storage.getDirectory === "function") {
				S.opfs = await navigator.storage.getDirectory();
				S.ops = S.opfsOps;
				S.backend = "opfs";
				return S.backend;
			}
		} catch (refused) {
			S.opfs = null;
		}
		try {
			if (typeof indexedDB !== "undefined") {
				S.db = await new Promise(function(resolve, reject) {
					var request = indexedDB.open("btrc-files", 1);
					request.onupgradeneeded = function() { request.result.createObjectStore("entries"); };
					request.onsuccess = function() { resolve(request.result); };
					request.onerror = function() { reject(request.error); };
				});
				S.ops = S.idbOps;
				S.backend = "indexeddb";
				return S.backend;
			}
		} catch (refused) {
			S.db = null;
		}
		S.backend = "none";
		return S.backend;
	};
});

/* Saved entries in the origin private file system. */
EM_JS(void, btrcJsStoreInstallOpfs, (void), {
	var S = Module.btrcStore;
	if (S.opfsOps) return;
	var O = {};
	S.opfsOps = O;
	O.dir = async function(parts, create) {
		var directory = S.opfs;
		for (var i = 0; i < parts.length; i++) directory = await directory.getDirectoryHandle(parts[i], {create: create});
		return directory;
	};
	O.put = async function(path, data) {
		var parts = S.segments(path);
		var directory = await O.dir(parts.slice(0, -1), true);
		var handle = await directory.getFileHandle(parts[parts.length - 1], {create: true});
		var writer = await handle.createWritable();
		await writer.write(data);
		await writer.close();
	};
	O.mkdir = async function(path) { await O.dir(S.segments(path), true); };
	O.list = async function(path) {
		var directory;
		try { directory = await O.dir(S.segments(path), false); } catch (missing) { return []; }
		var names = [];
		var keys = directory.keys();
		for (;;) {
			var next = await keys.next();
			if (next.done) break;
			names.push(next.value);
		}
		return names;
	};
	O.remove = async function(path) {
		var parts = S.segments(path);
		try {
			var directory = await O.dir(parts.slice(0, -1), false);
			await directory.removeEntry(parts[parts.length - 1], {recursive: true});
		} catch (failure) {
			if (!failure || failure.name !== "NotFoundError") throw failure;
		}
	};
	O.walk = async function(root) {
		var found = [];
		var start;
		try { start = await O.dir(S.segments(root), false); } catch (missing) { return found; }
		var queue = [[root, start]];
		while (queue.length > 0) {
			var item = queue.shift();
			var entries = item[1].entries();
			for (;;) {
				var next = await entries.next();
				if (next.done) break;
				var path = item[0] + "/" + next.value[0];
				var handle = next.value[1];
				if (handle.kind === "directory") {
					found.push({path: path, dir: true});
					queue.push([path, handle]);
				} else {
					var file = await handle.getFile();
					found.push({path: path, dir: false, data: new Uint8Array(await file.arrayBuffer())});
				}
			}
		}
		return found;
	};
});

/* Saved entries in IndexedDB, for browsers without a writable OPFS. */
EM_JS(void, btrcJsStoreInstallIndexedDb, (void), {
	var S = Module.btrcStore;
	if (S.idbOps) return;
	var I = {};
	S.idbOps = I;
	I.run = function(mode, body) {
		return new Promise(function(resolve, reject) {
			var transaction = S.db.transaction("entries", mode);
			var result;
			transaction.oncomplete = function() { resolve(result); };
			transaction.onerror = function() { reject(transaction.error); };
			transaction.onabort = function() { reject(transaction.error); };
			body(transaction.objectStore("entries"), function(value) { result = value; });
		});
	};
	I.below = function(path) { return IDBKeyRange.bound(path + "/", path + "/" + String.fromCharCode(65535)); };
	I.parents = function(store, path) {
		var parts = S.segments(path);
		var prefix = "";
		for (var i = 0; i < parts.length - 1; i++) {
			prefix += "/" + parts[i];
			if (S.under(prefix)) store.put({dir: true}, prefix);
		}
	};
	I.put = function(path, data) {
		return I.run("readwrite", function(store) {
			I.parents(store, path);
			store.put({dir: false, data: data}, path);
		});
	};
	I.mkdir = function(path) {
		return I.run("readwrite", function(store) {
			I.parents(store, path);
			store.put({dir: true}, path);
		});
	};
	I.list = function(path) {
		return I.run("readonly", function(store, set) {
			var request = store.getAllKeys(I.below(path));
			request.onsuccess = function() {
				var prefix = path + "/";
				set(request.result.map(String).filter(function(key) { return key.indexOf("/", prefix.length) < 0; }).map(function(key) { return key.slice(prefix.length); }));
			};
		});
	};
	I.remove = function(path) {
		return I.run("readwrite", function(store) {
			store.delete(path);
			store.delete(I.below(path));
		});
	};
	I.walk = function(root) {
		return I.run("readonly", function(store, set) {
			var keys = store.getAllKeys(I.below(root));
			var values = store.getAll(I.below(root));
			values.onsuccess = function() {
				set(keys.result.map(function(key, index) {
					var value = values.result[index];
					return {path: String(key), dir: !!value.dir, data: value.data};
				}));
			};
		});
	};
});

/* Saving a descriptor's file or directory, and restoring a root. */
EM_JS(void, btrcJsStoreInstallSync, (void), {
	var S = Module.btrcStore;
	if (S.save) return;
	S.saveFile = async function(path) {
		var stamp = S.stamp(path);
		if (S.stamps[path] === stamp) return;
		await S.ops.put(path, FS.readFile(path));
		S.stamps[path] = stamp;
	};
	S.saveDir = async function(path) {
		await S.ops.mkdir(path);
		var names = FS.readdir(path).filter(function(name) { return name !== "." && name !== ".."; });
		var saved = await S.ops.list(path);
		for (var i = 0; i < saved.length; i++) {
			if (names.indexOf(saved[i]) < 0) {
				await S.ops.remove(path + "/" + saved[i]);
				S.forget(path + "/" + saved[i]);
			}
		}
		for (var j = 0; j < names.length; j++) {
			var child = path + "/" + names[j];
			var mode = FS.lstat(child).mode;
			if (FS.isDir(mode)) {
				if (saved.indexOf(names[j]) < 0) await S.ops.mkdir(child);
			} else if (FS.isFile(mode)) {
				await S.saveFile(child);
			}
		}
	};
	S.save = async function(descriptor) {
		if (!S.ops || S.roots.length === 0) return true;
		var stream = FS.getStream(descriptor);
		if (!stream || !stream.node) return true;
		var path = FS.getPath(stream.node);
		if (!S.under(path)) return true;
		var found;
		try { found = FS.lookupPath(path, {follow: false}).node; } catch (unlinked) { return true; }
		if (found !== stream.node) return true;
		if (FS.isDir(stream.node.mode)) {
			await S.saveDir(path);
		} else if (FS.isFile(stream.node.mode)) {
			await S.saveFile(path);
		}
		return true;
	};
	S.restore = async function(root) {
		if (S.roots.indexOf(root) >= 0) return 0;
		if (await S.open() === "none") return -1;
		var entries = await S.ops.walk(root);
		S.roots.push(root);
		for (var i = 0; i < entries.length; i++) {
			var entry = entries[i];
			if (entry.dir) {
				FS.mkdirTree(entry.path, 448);
			} else {
				FS.mkdirTree(S.parent(entry.path), 448);
				FS.writeFile(entry.path, entry.data);
				FS.chmod(entry.path, 384);
				S.stamps[entry.path] = S.stamp(entry.path);
			}
		}
		return entries.length;
	};
});

EM_ASYNC_JS(int, btrcJsStoreRestore, (const char *root), {
	try {
		return await Module.btrcStore.restore(UTF8ToString(root));
	} catch (failure) {
		return -1;
	}
});

EM_ASYNC_JS(int, btrcJsStoreSave, (int descriptor), {
	try {
		return (await Module.btrcStore.save(descriptor)) ? 1 : 0;
	} catch (failure) {
		return 0;
	}
});

EM_JS(int, btrcJsStoreBackendCode, (void), {
	var backend = Module.btrcStore ? Module.btrcStore.backend : "";
	return backend === "opfs" ? 1 : (backend === "indexeddb" ? 2 : (backend === "none" ? 3 : 0));
});

static void btrcWebStoreInstall(void) {
	btrcJsStoreInstallCore();
	btrcJsStoreInstallOpfs();
	btrcJsStoreInstallIndexedDb();
	btrcJsStoreInstallSync();
}

int btrcWebStoreRestore(const char *root) {
	if (root == NULL || root[0] != '/') { return -1; }
	btrcWebStoreInstall();
	return btrcJsStoreRestore(root);
}

bool btrcWebStoreSave(int descriptor) {
	btrcWebStoreInstall();
	return btrcJsStoreSave(descriptor) != 0;
}

const char *btrcWebStoreBackend(void) {
	switch (btrcJsStoreBackendCode()) {
	case 1: return "opfs";
	case 2: return "indexeddb";
	case 3: return "none";
	default: return "";
	}
}
