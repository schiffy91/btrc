#ifndef BTRC_UI_RENDER_WEB_SYSTEM_FONT_H
#define BTRC_UI_RENDER_WEB_SYSTEM_FONT_H
/* The browser's interface font as bytes, for UIFontSet on web-wasm32.
 *
 * btrcWebSystemFontLoad asks the browser for the font and waits for the
 * answer (Asyncify): first the Local Font Access API, which a page may use
 * once the user has granted it the local fonts permission, for the first of
 * the platforms' interface fonts it has; then the page's own asset at
 * Module.btrcSystemFontUrl, or "fonts/system-ui.ttf" beside the page. It
 * returns NULL when neither answers with a font. */

typedef struct BtrcWebFontBytesStorage {
	unsigned char *data;
	int length;
} *BtrcWebFontBytes;

BtrcWebFontBytes btrcWebSystemFontLoad(void);
void btrcWebFontBytesRelease(BtrcWebFontBytes font);
int btrcWebFontBytesLength(BtrcWebFontBytes font);
const unsigned char *btrcWebFontBytesData(BtrcWebFontBytes font);

#endif
