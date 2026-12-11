#include "Platform.h"
#include "TextField.h"
#include "../../../Fonts/Linux/Fonts/SystemText.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

enum { WIDTH = 200, HEIGHT = 168, ROW = 24, FIELD_WIDTH = 400, FIELD_HEIGHT = 32 };
static const unsigned char background[4] = {37, 179, 125, 255};

/* UTF-8 spelled out so the test does not depend on the compiler's
 * execution character set. */
static const char *const LABELS[] = {
    "\xe2\x96\xb6  Start VM",                       /* U+25B6 and text */
    "\xe2\x98\x85",                                 /* U+2605 */
    "\xf0\x9f\x98\x80 ok",                          /* U+1F600 from the color face */
    "\xe4\xb8\xad\xe6\x96\x87",                     /* U+4E2D U+6587 from the outline face */
    "\xd9\x85\xd8\xb1\xd8\xad\xd8\xa8\xd8\xa7",     /* Arabic, joined and right to left */
    "e\xcc\x81" "a\xcc\x88",                        /* combining acute and diaeresis */
    "x\xf3\xb0\x80\x80y",                           /* U+F0000: no installed face has it */
};
enum { COUNT = sizeof LABELS / sizeof LABELS[0] };

/* The compositor's straight-alpha "over", as Scene.c applies it. */
static void over(unsigned char *dst, const unsigned char *src) {
    unsigned sa = src[3], da = dst[3];
    if (!sa) { return; }
    if (sa == 255 || !da) { memcpy(dst, src, 4); return; }
    unsigned alpha = sa * 255 + da * (255 - sa);
    for (int i = 0; i < 3; i++) {
        dst[i] = (unsigned char)((src[i] * sa * 255 + dst[i] * da * (255 - sa) + alpha / 2) / alpha);
    }
    dst[3] = (unsigned char)((alpha + 127) / 255);
}

/* Place a separately shaped run where a centered secondary label puts it:
 * tinted coverage first, then any color glyphs over it. */
static void addLine(unsigned char *expected, BtrcSystemTextRun *run, int x, int y, int width) {
    double h = btrcSystemTextLineHeight(run);
    int left = (int)floor(x + (width - btrcSystemTextAdvance(run)) / 2 + .5) + btrcSystemTextInkLeft(run);
    int top = (int)floor(y + (h + btrcSystemTextAscent(run) - btrcSystemTextDescent(run)) / 2 + .5)
              + btrcSystemTextInkTop(run);
    const unsigned char *pixels = btrcSystemTextPixels(run);
    int format = btrcSystemTextPixelFormat(run);
    int inkWidth = btrcSystemTextInkWidth(run), inkHeight = btrcSystemTextInkHeight(run);
    assert(pixels && (format == BTRC_TEXT_MASK8 || format == BTRC_TEXT_MASK8_RGBA8));
    size_t plane = (size_t)inkWidth * (size_t)inkHeight;
    for (int row = 0; row < inkHeight; row++) {
        for (int col = 0; col < inkWidth; col++) {
            int cx = left + col, cy = top + row;
            if (cx < x || cx >= x + width || cy < y || cy >= y + ROW) { continue; }
            unsigned char *dst = expected + 4 * (cy * WIDTH + cx);
            size_t at = (size_t)row * (size_t)inkWidth + (size_t)col;
            unsigned char ink[4] = {42, 42, 42, (unsigned char)((pixels[at] * 140 + 127) / 255)};
            over(dst, ink);
            if (format == BTRC_TEXT_MASK8_RGBA8) {
                const unsigned char *source = pixels + plane + 4 * at;
                unsigned char color[4] = {source[0], source[1], source[2], (unsigned char)((source[3] * 140 + 127) / 255)};
                over(dst, color);
            }
        }
    }
}

static bool hasColor(BtrcSystemTextRun *run, const unsigned char rgb[3]) {
    if (btrcSystemTextPixelFormat(run) != BTRC_TEXT_MASK8_RGBA8) { return false; }
    size_t plane = (size_t)btrcSystemTextInkWidth(run) * (size_t)btrcSystemTextInkHeight(run);
    const unsigned char *color = btrcSystemTextPixels(run) + plane;
    for (size_t i = 0; i < plane; i++) {
        if (color[4 * i + 3] == 255 && !memcmp(color + 4 * i, rgb, 3)) { return true; }
    }
    return false;
}

static double caret(BtrcSystemTextRun *run, int offset) {
    double x = NAN;
    assert(btrcSystemTextCaretX(run, offset, &x));
    return x;
}

/* A text field keeps any UTF-8 it is given, edits it a grapheme at a time,
 * and maps a click at each caret stop of its own run back to that stop. */
static void checkField(BtrcSystemTextFont *font) {
    char text[256] = "";
    for (int i = 0; i < COUNT; i++) {
        strcat(text, LABELS[i]);
        strcat(text, i + 1 < COUNT ? " " : "");
    }
    BtrcShimControl *control = btrcShimTextCreate(40, "\xe2\x98\x85", "\xe6\x96\x87");
    assert(control);
    BtrcWaylandTextField *field = btrcWaylandFieldState(control);
    btrcShimTextSet(control, text);
    const BtrcEditBuffer *edit = btrcWaylandFieldBuffer(field);
    assert(!strcmp(edit->text, text));
    /* Each label's graphemes (a mark stays with its base), and the six
     * spaces between labels. */
    assert(edit->clusters.count == 11 + 1 + 4 + 2 + 5 + 2 + 3 + 6);
    unsigned char pixels[FIELD_WIDTH * FIELD_HEIGHT * 4];
    memset(pixels, 0, sizeof pixels);
    BtrcWaylandControlCanvas canvas = {
        .rgba = pixels, .width = FIELD_WIDTH, .height = FIELD_HEIGHT, .scale = 1,
        .frame = {0, 0, FIELD_WIDTH, FIELD_HEIGHT}, .clip = {0, 0, FIELD_WIDTH, FIELD_HEIGHT},
        .enabled = true, .focused = true,
    };
    btrcWaylandFieldPaint(field, &canvas);
    BtrcSystemTextRun *run = btrcSystemTextShapeLine(font, text, 0, BTRC_TEXT_UNBOUNDED);
    assert(run && btrcSystemTextAdvance(run) < FIELD_WIDTH - 16);
    size_t matched = 0;
    for (size_t i = 0; i <= edit->clusters.count; i++) {
        size_t byte = edit->clusters.byteOffsets[i];
        double x = caret(run, (int)byte);
        /* Where bidi puts two stops at one x, a click there is ambiguous. */
        bool shared = false;
        for (size_t j = 0; j <= edit->clusters.count; j++) {
            if (j != i && fabs(caret(run, (int)edit->clusters.byteOffsets[j]) - x) < 0.5) { shared = true; }
        }
        if (shared) { continue; }
        btrcWaylandFieldPoint(field, x + 8, false);
        assert(edit->caret == byte && edit->anchor == byte);
        matched++;
    }
    assert(matched + 4 >= edit->clusters.count);
    btrcSystemTextCloseRun(run);
    btrcShimControlDestroy(control);
}

int waylandUnicodePixels(void) {
    BtrcShimWindow *window = btrcShimWindowCreate("btrc input and pixels", WIDTH, HEIGHT);
    BtrcSystemTextFont *font = btrcSystemTextOpenDefaultFont(13, 1, false);
    assert(window && font);
    BtrcShimControl *labels[COUNT];
    BtrcSystemTextRun *runs[COUNT];
    int widths[COUNT];
    btrcShimSetDarkAppearance(false);
    btrcShimWindowBeginPlacement(window);
    for (int i = 0; i < COUNT; i++) {
        labels[i] = btrcShimLabelCreate(10 + (unsigned)i, LABELS[i]);
        runs[i] = btrcSystemTextShapeLine(font, LABELS[i], 0, BTRC_TEXT_UNBOUNDED);
        assert(labels[i] && runs[i]);
        assert(btrcSystemTextInkWidth(runs[i]) > 0 && btrcSystemTextInkHeight(runs[i]) > 0);
        /* A wrapping label starts its first line at the frame's top; each
         * label is wide enough to keep its text on that one line. */
        btrcShimLabelSetWrapping(labels[i], true);
        btrcShimLabelSetCentered(labels[i], true);
        btrcShimLabelSetSecondary(labels[i], true);
        widths[i] = (int)ceil(btrcSystemTextAdvance(runs[i])) + 1;
        assert(widths[i] < WIDTH - 8);
        btrcShimWindowPlace(window, labels[i], 4, i * ROW, widths[i], ROW, 4, i * ROW, widths[i], ROW);
    }
    btrcShimWindowEndPlacement(window);

    /* The emoji comes from the color face in its own colors; the other
     * lines have no color glyphs. */
    static const unsigned char red[3] = {230, 30, 30};
    assert(hasColor(runs[2], red));
    for (int i = 0; i < COUNT; i++) { assert(i == 2 || btrcSystemTextPixelFormat(runs[i]) == BTRC_TEXT_MASK8); }
    /* The CJK face draws each ideograph as a block 0.8 em wide. */
    assert(btrcSystemTextInkWidth(runs[3]) >= 20);
    /* Arabic reads right to left: its first caret is at the right end. */
    assert(caret(runs[4], 0) > caret(runs[4], 10) && fabs(caret(runs[4], 0) - btrcSystemTextAdvance(runs[4])) < 0.01);
    /* A combining mark joins its base: no caret stop between them. */
    double unused;
    assert(!btrcSystemTextCaretX(runs[5], 1, &unused) && caret(runs[5], 3) > 0 && !btrcSystemTextCaretX(runs[5], 4, &unused));
    /* The unknown character draws a box between x and y. */
    BtrcSystemTextRun *ends = btrcSystemTextShapeLine(font, "xy", 0, BTRC_TEXT_UNBOUNDED);
    assert(ends && btrcSystemTextAdvance(runs[6]) > btrcSystemTextAdvance(ends) + 4);
    btrcSystemTextCloseRun(ends);

    unsigned char capture[WIDTH * HEIGHT * 4], expected[WIDTH * HEIGHT * 4];
    for (size_t i = 0; i < sizeof capture; i += 4) { memcpy(capture + i, background, 4); }
    memcpy(expected, capture, sizeof capture);
    for (int i = 0; i < COUNT; i++) { addLine(expected, runs[i], 4, i * ROW, widths[i]); }
    assert(memcmp(capture, expected, sizeof capture) != 0);
    btrcShimWindowShowPicture(window, capture, WIDTH, HEIGHT);
    assert(btrcShimWindowDrawControls(window, capture, WIDTH, HEIGHT));
    for (size_t i = 0; i < sizeof capture; i++) {
        if (capture[i] != expected[i]) {
            fprintf(stderr, "unicode label pixel (%zu,%zu) channel %zu actual %u expected %u\n",
                    (i / 4) % WIDTH, (i / 4) / WIDTH, i % 4, capture[i], expected[i]);
            assert(0);
        }
    }
    checkField(font);
    assert(btrcShimWindowShow(window));
    bool close = false;
    while (!close) {
        BtrcShimEvent event;
        assert(btrcShimWaitEvent(&event, 10000));
        if (event.type == BTRC_SHIM_EVENT_WINDOW_SHOWN) {
            assert(fwrite(expected, sizeof expected, 1, stdout) == 1);
            fflush(stdout);
        }
        close = event.type == BTRC_SHIM_EVENT_WINDOW_CLOSE_REQUESTED;
    }
    for (int i = 0; i < COUNT; i++) {
        btrcSystemTextCloseRun(runs[i]);
        btrcShimControlDestroy(labels[i]);
    }
    btrcSystemTextCloseFont(font);
    btrcShimWindowDestroy(window);
    return 0;
}
