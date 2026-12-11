package dev.btrc.shim;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.LinearGradient;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RadialGradient;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.view.View;
import java.nio.charset.StandardCharsets;

/** The shim's canvas control (Shim/Canvas2D.h): a view that keeps one
 * recorded drawing and replays it in onDraw. In a hardware-accelerated window
 * the system records that replay into the view's display list and redraws
 * from the list on the GPU, so the replay runs again only after a new
 * drawing or a new size.
 *
 * The drawing is the numbers of Library.UI.Native.Canvas2D. AndroidCanvas2D.c
 * checks them (Canvas2DList.c) before they come here, so the walk below reads
 * without looking for the end. Coordinates are points from the view's
 * top-left corner. */
final class ShimCanvas extends View {
    /* The codes of Canvas2DCommand and Canvas2DPathStep. */
    private static final int SAVE = 1, RESTORE = 2, TRANSFORM = 3, CLIP_RECT = 4, CLIP_ROUNDED_RECT = 5, CLIP_PATH = 6;
    private static final int FILL_COLOR = 7, FILL_LINEAR = 8, FILL_RADIAL = 9, STROKE_COLOR = 10, STROKE_WIDTH = 11;
    private static final int FILL_RECT = 12, STROKE_RECT = 13, FILL_ROUNDED_RECT = 14, STROKE_ROUNDED_RECT = 15;
    private static final int FILL_PATH = 16, STROKE_PATH = 17, FILL_TEXT = 18, DRAW_IMAGE = 19;
    private static final int MOVE = 0, LINE = 1, QUAD = 2, CUBIC = 3;

    private static final double[] NOTHING = new double[0];
    private static final Bitmap[] NO_IMAGES = new Bitmap[0];

    private double[] numbers = NOTHING;
    private Bitmap[] images = NO_IMAGES;
    private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint stroke = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint text = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.SUBPIXEL_TEXT_FLAG);
    private final Paint picture = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);
    private final Path path = new Path();
    private final Matrix matrix = new Matrix();
    private final RectF box = new RectF();
    private final float[] cells = new float[9];
    private final Paint.FontMetrics metrics = new Paint.FontMetrics();

    ShimCanvas(Context context) {
        super(context);
        fill.setStyle(Paint.Style.FILL);
        stroke.setStyle(Paint.Style.STROKE);
        stroke.setStrokeJoin(Paint.Join.ROUND);
        stroke.setStrokeCap(Paint.Cap.ROUND);
    }

    /** Replace the drawing of the canvas control with this handle. Each image
     * is RGBA rows, not premultiplied, top row first; sizes holds a width and
     * a height for each. False, with the drawing unchanged, when the images
     * do not fit in memory. From the program's thread. */
    static boolean show(final int handle, final double[] numbers, final byte[][] pixels, final int[] sizes) {
        final Bitmap[] images = new Bitmap[pixels.length];
        try {
            for (int index = 0; index < pixels.length; index++) {
                int width = sizes[index * 2], height = sizes[index * 2 + 1];
                byte[] rows = pixels[index];
                int[] colours = new int[width * height];
                for (int at = 0; at < colours.length; at++) {
                    int from = at * 4;
                    colours[at] = Color.argb(rows[from + 3] & 0xff, rows[from] & 0xff, rows[from + 1] & 0xff, rows[from + 2] & 0xff);
                }
                images[index] = Bitmap.createBitmap(colours, width, height, Bitmap.Config.ARGB_8888);
            }
        } catch (OutOfMemoryError tooLarge) {
            return false;
        }
        Shim.onUi(new Runnable() {
            @Override
            public void run() {
                ((ShimCanvas) Shim.controlOf(handle).view).keep(numbers, images);
            }
        });
        return true;
    }

    /** Empty the canvas control with this handle. From the program's thread. */
    static void clear(final int handle) {
        Shim.onUi(new Runnable() {
            @Override
            public void run() {
                ((ShimCanvas) Shim.controlOf(handle).view).keep(NOTHING, NO_IMAGES);
            }
        });
    }

    private void keep(double[] numbers, Bitmap[] images) {
        this.numbers = numbers;
        this.images = images;
        invalidate();
    }

    private static int colour(double[] n, int at) {
        return Color.argb((int) Math.round(n[at + 3]), (int) Math.round(n[at]), (int) Math.round(n[at + 1]), (int) Math.round(n[at + 2]));
    }

    /* Make `path` a rectangle, plain or rounded, from x, y, width, height and
     * (rounded) radius at `at`. The radius is cut to half the shorter side. */
    private void traceBox(double[] n, int at, boolean rounded) {
        float left = (float) n[at], top = (float) n[at + 1];
        float right = (float) (n[at] + n[at + 2]), bottom = (float) (n[at + 1] + n[at + 3]);
        double radius = rounded ? Math.min(n[at + 4], Math.min(n[at + 2], n[at + 3]) / 2.0) : 0.0;
        path.rewind();
        if (radius > 0.0) {
            path.addRoundRect(left, top, right, bottom, (float) radius, (float) radius, Path.Direction.CW);
        } else {
            path.addRect(left, top, right, bottom, Path.Direction.CW);
        }
    }

    /* Make `path` the recorded path whose count of numbers is at `at`; return
     * the index after it. Figures fill by the nonzero winding rule. */
    private int tracePath(double[] n, int at) {
        int end = at + 1 + (int) n[at];
        at++;
        path.rewind();
        path.setFillType(Path.FillType.WINDING);
        while (at < end) {
            switch ((int) n[at]) {
                case MOVE:
                    path.moveTo((float) n[at + 1], (float) n[at + 2]);
                    at += 3;
                    break;
                case LINE:
                    path.lineTo((float) n[at + 1], (float) n[at + 2]);
                    at += 3;
                    break;
                case QUAD:
                    path.quadTo((float) n[at + 1], (float) n[at + 2], (float) n[at + 3], (float) n[at + 4]);
                    at += 5;
                    break;
                case CUBIC:
                    path.cubicTo((float) n[at + 1], (float) n[at + 2], (float) n[at + 3], (float) n[at + 4], (float) n[at + 5], (float) n[at + 6]);
                    at += 7;
                    break;
                default:
                    path.close();
                    at += 1;
                    break;
            }
        }
        return end;
    }

    /* A gradient's stops start at `at` with their count. Beyond its ends the
     * first and last colours continue. */
    private void gradient(double[] n, int at, boolean radial, int geometry) {
        int count = (int) n[at];
        int[] colours = new int[count];
        float[] offsets = new float[count];
        for (int index = 0; index < count; index++) {
            int stop = at + 1 + index * 5;
            offsets[index] = (float) n[stop];
            colours[index] = colour(n, stop + 1);
        }
        Shader shader = radial
            ? new RadialGradient((float) n[geometry], (float) n[geometry + 1], (float) n[geometry + 2], colours, offsets, Shader.TileMode.CLAMP)
            : new LinearGradient((float) n[geometry], (float) n[geometry + 1], (float) n[geometry + 2], (float) n[geometry + 3], colours, offsets, Shader.TileMode.CLAMP);
        fill.setColor(Color.BLACK);
        fill.setShader(shader);
    }

    private void clip(Canvas canvas) {
        /* A clip to a path with no outline hides everything. */
        if (path.isEmpty()) {
            canvas.clipRect(0.0f, 0.0f, 0.0f, 0.0f);
        } else {
            canvas.clipPath(path);
        }
    }

    @Override
    protected void onDraw(Canvas canvas) {
        final double[] n = numbers;
        if (n.length == 0) {
            return;
        }
        int outer = canvas.save();
        float density = Shim.density();
        canvas.clipRect(0.0f, 0.0f, (float) getWidth(), (float) getHeight());
        canvas.scale(density, density);
        fill.setShader(null);
        fill.setColor(Color.BLACK);
        stroke.setColor(Color.BLACK);
        stroke.setStrokeWidth(1.0f);
        int at = 0;
        while (at < n.length) {
            int code = (int) n[at++];
            switch (code) {
                case SAVE:
                    canvas.save();
                    break;
                case RESTORE:
                    canvas.restore();
                    break;
                case TRANSFORM:
                    /* A point becomes (a x + c y + e, b x + d y + f). */
                    cells[0] = (float) n[at];
                    cells[1] = (float) n[at + 2];
                    cells[2] = (float) n[at + 4];
                    cells[3] = (float) n[at + 1];
                    cells[4] = (float) n[at + 3];
                    cells[5] = (float) n[at + 5];
                    cells[6] = 0.0f;
                    cells[7] = 0.0f;
                    cells[8] = 1.0f;
                    matrix.setValues(cells);
                    canvas.concat(matrix);
                    at += 6;
                    break;
                case CLIP_RECT:
                case FILL_RECT:
                case STROKE_RECT:
                    traceBox(n, at, false);
                    at += 4;
                    if (code == CLIP_RECT) {
                        clip(canvas);
                    } else {
                        canvas.drawPath(path, code == FILL_RECT ? fill : stroke);
                    }
                    break;
                case CLIP_ROUNDED_RECT:
                case FILL_ROUNDED_RECT:
                case STROKE_ROUNDED_RECT:
                    traceBox(n, at, true);
                    at += 5;
                    if (code == CLIP_ROUNDED_RECT) {
                        clip(canvas);
                    } else {
                        canvas.drawPath(path, code == FILL_ROUNDED_RECT ? fill : stroke);
                    }
                    break;
                case CLIP_PATH:
                case FILL_PATH:
                case STROKE_PATH:
                    at = tracePath(n, at);
                    if (code == CLIP_PATH) {
                        clip(canvas);
                    } else if (!path.isEmpty()) {
                        canvas.drawPath(path, code == FILL_PATH ? fill : stroke);
                    }
                    break;
                case FILL_COLOR:
                    fill.setShader(null);
                    fill.setColor(colour(n, at));
                    at += 4;
                    break;
                case FILL_LINEAR:
                    gradient(n, at + 4, false, at);
                    at += 5 + (int) n[at + 4] * 5;
                    break;
                case FILL_RADIAL:
                    gradient(n, at + 3, true, at);
                    at += 4 + (int) n[at + 3] * 5;
                    break;
                case STROKE_COLOR:
                    stroke.setColor(colour(n, at));
                    at += 4;
                    break;
                case STROKE_WIDTH:
                    stroke.setStrokeWidth((float) n[at]);
                    at += 1;
                    break;
                case FILL_TEXT: {
                    int length = (int) n[at + 4];
                    if (length > 0) {
                        byte[] bytes = new byte[length];
                        for (int index = 0; index < length; index++) {
                            bytes[index] = (byte) (int) n[at + 5 + index];
                        }
                        /* The line's top is at y: the baseline lies the font's ascent below it. */
                        text.setShader(fill.getShader());
                        text.setColor(fill.getColor());
                        text.setTextSize((float) n[at + 2]);
                        text.setTypeface(Typeface.create(Typeface.DEFAULT, (int) n[at + 3], false));
                        text.getFontMetrics(metrics);
                        canvas.drawText(new String(bytes, StandardCharsets.UTF_8), (float) n[at], (float) n[at + 1] - metrics.ascent, text);
                    }
                    at += 5 + length;
                    break;
                }
                case DRAW_IMAGE:
                    if (n[at + 3] > 0.0 && n[at + 4] > 0.0) {
                        box.set((float) n[at + 1], (float) n[at + 2], (float) (n[at + 1] + n[at + 3]), (float) (n[at + 2] + n[at + 4]));
                        canvas.drawBitmap(images[(int) n[at]], null, box, picture);
                    }
                    at += 5;
                    break;
                default:
                    throw new IllegalStateException("canvas drawing was not checked");
            }
        }
        /* Undoes the scale, the clip and any save the drawing left open. */
        canvas.restoreToCount(outer);
    }
}
