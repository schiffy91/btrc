/* The browser's interface font as bytes (SystemFont.h). */

#include "SystemFont.h"

#include <emscripten.h>
#include <stdlib.h>

/* Finds the font and keeps its bytes on the module until they are taken.
 * Returns their length, or 0 when the browser gave none. */
EM_ASYNC_JS(int, btrcJsSystemFontFind, (void), {
	var names = ["SFNS-Regular", ".SFNS-Regular", "SFProText-Regular", "SFUI-Regular", "SegoeUI", "Roboto-Regular", "Cantarell-Regular", "Ubuntu-Regular", "NotoSans-Regular", "DejaVuSans", "HelveticaNeue", "Helvetica", "ArialMT"];
	var found = null;
	if (typeof window !== "undefined" && typeof window.queryLocalFonts === "function") {
		try {
			var fonts = await window.queryLocalFonts({postscriptNames: names});
			for (var n = 0; n < names.length && found === null; n++) {
				for (var i = 0; i < fonts.length; i++) {
					if (fonts[i].postscriptName === names[n]) {
						found = new Uint8Array(await (await fonts[i].blob()).arrayBuffer());
						break;
					}
				}
			}
		} catch (refused) {
			found = null;
		}
	}
	if (found === null && typeof fetch === "function") {
		var url = (typeof Module !== "undefined" && Module.btrcSystemFontUrl) ? String(Module.btrcSystemFontUrl) : "fonts/system-ui.ttf";
		try {
			var response = await fetch(url);
			if (response.ok) { found = new Uint8Array(await response.arrayBuffer()); }
		} catch (unreachable) {
			found = null;
		}
	}
	if (found === null || found.length < 4) { return 0; }
	Module.btrcSystemFontBytes = found;
	return found.length;
});

/* Copies the bytes btrcJsSystemFontFind kept into `data` and forgets them. */
EM_JS(void, btrcJsSystemFontTake, (unsigned char *data), {
	HEAPU8.set(Module.btrcSystemFontBytes, data);
	Module.btrcSystemFontBytes = null;
});

BtrcWebFontBytes btrcWebSystemFontLoad(void) {
	int length = btrcJsSystemFontFind();
	if (length <= 0) { return NULL; }
	BtrcWebFontBytes font = calloc(1, sizeof(*font));
	if (font == NULL) { return NULL; }
	font->data = malloc((size_t)length);
	if (font->data == NULL) {
		free(font);
		return NULL;
	}
	btrcJsSystemFontTake(font->data);
	font->length = length;
	return font;
}

void btrcWebFontBytesRelease(BtrcWebFontBytes font) {
	if (font == NULL) { return; }
	free(font->data);
	free(font);
}

int btrcWebFontBytesLength(BtrcWebFontBytes font) { return font != NULL ? font->length : 0; }

const unsigned char *btrcWebFontBytesData(BtrcWebFontBytes font) { return font != NULL ? font->data : NULL; }
