#ifndef BTRC_SYSTEM_FILESYSTEM_WEB_PERSISTENT_STORE_H
#define BTRC_SYSTEM_FILESYSTEM_WEB_PERSISTENT_STORE_H

/* The browser's storage behind the page's in-memory files (PersistentStore.c).
 *
 * A Web program's files live in Emscripten's in-memory file system and end
 * with the page. Directories registered with btrcWebStoreRestore are kept in
 * the origin private file system (OPFS) where the browser has it, else in an
 * IndexedDB database: registering one copies what was saved under it back
 * into memory, and btrcWebStoreSave, which fsync calls on the Web, saves
 * what a descriptor names. Both wait for the browser (Asyncify). */

#include <stdbool.h>

/* Registers `root`, an absolute directory, for saving, and copies the files
 * and directories saved under it into memory, directories with mode 0700 and
 * files 0600. Returns how many it copied, or -1 when the browser has no
 * storage or refused it. Registering a root again copies nothing. */
int btrcWebStoreRestore(const char *root);

/* Saves the file or directory `descriptor` is open on when it lies under a
 * registered root: a file's bytes, or a directory's entries, removing the
 * saved entries it no longer has and adding its subdirectories. True when it
 * was saved or lies outside every root; false when the browser failed. */
bool btrcWebStoreSave(int descriptor);

/* The storage in use: "opfs", "indexeddb", "none", or "" before the first
 * btrcWebStoreRestore. */
const char *btrcWebStoreBackend(void);

#endif
