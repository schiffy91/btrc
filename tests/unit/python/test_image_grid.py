"""End-to-end headless GPU and interaction tests for Library.GUI ImageGrid, ImageTileCache, and ImageGallery."""

import os
import subprocess
from pathlib import Path

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import REPO, apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project


def _run_btrc(native_project, native_compile, source_code: str) -> subprocess.CompletedProcess:
    source, _sdk, _triple = native_project
    root = source.parent.parent
    (root / "btrc.toml").write_text('manifest-version = 1\n[package]\nname = "imageGridE2E"\n')
    source.write_text(source_code)
    plan = root / "Probe.link.json"
    compiled = native_compile(source, plan_path=plan)
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    generated = root / "Probe.c"
    generated.write_text(compiled.c_source)

    def runner(command, **kwargs):
        flags = ["-O2"] if Path(command[0]).name in {"clang", "clang++"} else []
        return subprocess.run([command[0], *flags, *command[1:]], env=apple_environment(), **kwargs)

    binary = root / "probe"
    NativePlanBuilder(runner=runner).build(
        plan_path=plan,
        generated_c=generated,
        output=binary,
        cc="/usr/bin/clang",
        cxx="/usr/bin/clang++",
    )
    return subprocess.run([str(binary)], capture_output=True, text=True, check=False, timeout=60)


def test_image_grid_dynamic_layouts_shapes_and_cache(native_project, native_compile):
    program = """import Library.UI.Native;
import Library.GPU.GPUDevice;
import Library.GPU.GPUTexture;
import Library.UI.Native.ImageGallery;
import Library.UI.Native.ImageGrid;
import Library.UI.Native.ImageTileCache;
import Library.UI.Native.MediaPagerInteraction;
import Library.UI.Native.ZoomGridInteraction;
import Library.Media.Image.Pixels;
import Library.System.FileSystem.IO;
import Library.Core.Math;
import Library.Testing;
import Library.Core.Collections.Vector;

class SyntheticSource implements IImageGridSource {
\tpublic int count;

\tpublic SyntheticSource(int count) { self.count = count; }

\tpublic int itemCount() { return self.count; }

\tpublic bool itemHasKnownAspectRatio(int index) { return false; }

\tpublic float itemAspectRatio(int index) {
\t\tif (index % 3 == 0) { return 0.6667f; }
\t\tif (index % 3 == 1) { return 1.5f; }
\t\treturn 1.3333f;
\t}

\tpublic bool itemDimmed(int index) { return false; }

\tpublic bool itemFlagged(int index) { return false; }

\tpublic Image decodeItem(int index, int maxEdge) {
\t\tImage img = Image(32, 32);
\t\tfor (int y = 0; y < 32; y++) {
\t\t\tfor (int x = 0; x < 32; x++) {
\t\t\t\timg.setPixel(x, y, RGBA(220, 60, 40, 255));
\t\t\t}
\t\t}
\t\treturn img;
\t}

\tpublic void onAspectRatioResolved(int index, float aspectRatio) {}
}

int main() {
\t/* Confirm ImageGridOptions defaults (Justified + Cover/CenterFill + Rect). */
\tImageGridOptions opts = ImageGridOptions();
\tExpect.isTrue(opts.layout == IMAGE_GRID_JUSTIFIED, "default layout is justified");
\tExpect.isTrue(opts.fit == IMAGE_FIT_COVER, "default fit is cover/center-fill");
\tExpect.isTrue(opts.shape == IMAGE_SHAPE_RECT, "default shape is rect");

\tSyntheticSource source = SyntheticSource(48);
\tVector<int> order = [];
\tfor (int i = 0; i < 48; i++) { order.push(i); }

\tGPUDevice device = GPUDevice.openHeadless();
\tImageMicroAtlas micro = ImageMicroAtlas(device, 64, 4096, 32);
\tImageThumbnailAtlas thumbs = ImageThumbnailAtlas(device, 1, 1024, 256);
\tImagePreviewCache previews = ImagePreviewCache(device, 4);
\tImageGrid? maybeGrid = ImageGrid.createForFormat(device, GPU_FORMAT_RGBA8_UNORM, 256);
\tif (maybeGrid == null) { throw "missing ImageGrid"; }
\tImageGrid grid = maybeGrid;
\tGPUTexture2D rt = GPUTexture2D.create(device, 1000, 640, GPU_FORMAT_RGBA8_UNORM, GPU_TEXTURE_USE_SAMPLED + GPU_TEXTURE_USE_RENDER_TARGET + GPU_TEXTURE_USE_COPY_SOURCE);

\t/* Seed item 0 (portrait 2:3): left half red, right half blue, full-cell packed. */
\tImage portrait = Image(40, 60);
\tfor (int y = 0; y < 60; y++) {
\t\tfor (int x = 0; x < 40; x++) {
\t\t\tportrait.setPixel(x, y, x < 20 ? RGBA(230, 30, 30, 255) : RGBA(30, 70, 235, 255));
\t\t}
\t}
\tImage solidGreen = Image(32, 32);
\tfor (int y = 0; y < 32; y++) {
\t\tfor (int x = 0; x < 32; x++) {
\t\t\tsolidGreen.setPixel(x, y, RGBA(30, 220, 50, 255));
\t\t}
\t}
\tmicro.uploadCell(0, portrait.scaled(32, 32));
\tfor (int i = 1; i < 48; i++) { micro.uploadCell(i, solidGreen); }

\t/* 1. Justified layout: constant outer border (gap) on left and right, shared row height. */
\tgrid.setLayout(IMAGE_GRID_JUSTIFIED);
\tgrid.setGap(8.0f);
\tgrid.setTargetTileSize(160.0f);
\tgrid.setCornerRadiusPx(5.0f);
\tint drawnJustified = grid.renderGridOffscreen(rt, source, order, micro, thumbs);
\tExpect.isTrue(drawnJustified > 8, "justified renders visible rows");
\tvar r0 = grid.lastVisibleRects.get(0);
\tfloat row0Right = 0.0f;
\tfor (int i = 0; i < grid.lastVisibleRects.length; i++) {
\t\tvar ri = grid.lastVisibleRects.get(i);
\t\tif (Math.fabs(ri.y - r0.y) < 1.0f) {
\t\t\tExpect.isTrue(Math.fabs(ri.height - r0.height) < 0.5f, "row items share height");
\t\t\trow0Right = ri.x + ri.width;
\t\t}
\t}
\tExpect.isTrue(Math.fabs(r0.x - 8.0f) < 0.5f, "justified left margin equals gap");
\tExpect.isTrue(Math.fabs(row0Right - 992.0f) < 1.0f, "justified right margin equals viewportW - gap");

\t/* 2. Dynamic runtime switch to Fixed Square (1:1) with CenterFill (Cover) vs Contain. */
\tgrid.setLayout(IMAGE_GRID_FIXED);
\tgrid.setFixedAspect(1.0f);
\tgrid.setFit(IMAGE_FIT_COVER);
\tgrid.setShape(IMAGE_SHAPE_RECT);
\tgrid.setCornerRadiusPx(0.0f);
\tint drawnSq = grid.renderGridOffscreen(rt, source, order, micro, thumbs);
\tExpect.isTrue(drawnSq > 8, "fixed square renders tiles");
\tvar sq0 = grid.lastVisibleRects.get(0);
\tExpect.isTrue(Math.fabs(sq0.width - sq0.height) < 1.5f, "fixed 1:1 produces square cells");
\tImage sqSnap = rt.readbackImage();
\t/* Portrait (0.667) inside square with COVER fills full width: left=red, right=blue. */
\tvar sqLeft = sqSnap.pixel((int)(sq0.x + sq0.width * 0.2f), (int)(sq0.y + sq0.height * 0.5f));
\tvar sqRight = sqSnap.pixel((int)(sq0.x + sq0.width * 0.8f), (int)(sq0.y + sq0.height * 0.5f));
\tExpect.isTrue(sqLeft.red > 180 && sqRight.blue > 180, "cover fills square width with photo pixels");

\t/* Switch to IMAGE_FIT_CONTAIN: portrait in square gets dark pillarbox bars on far left/right. */
\tgrid.setFit(IMAGE_FIT_CONTAIN);
\tgrid.renderGridOffscreen(rt, source, order, micro, thumbs);
\tImage containSnap = rt.readbackImage();
\tvar barPx = containSnap.pixel((int)(sq0.x + 3.0f), (int)(sq0.y + sq0.height * 0.5f));
\tExpect.isTrue(barPx.red < 60 && barPx.blue < 60, "contain renders pillarbox mat for portrait in square");

\t/* 3. Dynamic runtime switch to Fixed 4:3 rectangle + Circle shape (corners clip to background). */
\tgrid.setFixedAspect(4.0f / 3.0f);
\tgrid.setFit(IMAGE_FIT_COVER);
\tgrid.setShape(IMAGE_SHAPE_CIRCLE);
\tgrid.renderGridOffscreen(rt, source, order, micro, thumbs);
\tvar rect0 = grid.lastVisibleRects.get(0);
\tExpect.isTrue(Math.fabs((rect0.width / rect0.height) - (4.0f / 3.0f)) < 0.05f, "fixed 4:3 cell aspect");
\tImage circleSnap = rt.readbackImage();
\tvar cornerPx = circleSnap.pixel((int)(rect0.x + 2.0f), (int)(rect0.y + 2.0f));
\tExpect.isTrue(cornerPx.red < 40 && cornerPx.green < 40 && cornerPx.blue < 45, "circle shape clips tile corners to background");

\t/* 4. Dynamic runtime switch to Squircle, Capsule, and vertical column Masonry (constant outer border). */
\tgrid.setShape(IMAGE_SHAPE_SQUIRCLE);
\tgrid.renderGridOffscreen(rt, source, order, micro, thumbs);
\tgrid.setShape(IMAGE_SHAPE_CAPSULE);
\tgrid.renderGridOffscreen(rt, source, order, micro, thumbs);
\tgrid.setLayout(IMAGE_GRID_MASONRY);
\tgrid.setShape(IMAGE_SHAPE_RECT);
\tgrid.setCornerRadiusPx(5.0f);
\tint drawnMasonry = grid.renderGridOffscreen(rt, source, order, micro, thumbs);
\tExpect.isTrue(drawnMasonry > 8, "column masonry renders visible tiles");
\tvar m0 = grid.lastVisibleRects.get(0);
\tExpect.isTrue(m0.height > m0.width * 1.4f, "column masonry preserves portrait height");

\t/* 5. ImagePreviewCache active pinning & eviction + ImageTileStreamer cancellation. */
\tpreviews.setActiveItem(0);
\tpreviews.uploadImage(0, portrait);
\tfor (int k = 1; k <= 6; k++) { previews.uploadImage(k, solidGreen); }
\tExpect.isTrue(previews.has(0), "pinned active preview survives eviction");
\tImageTileTier tier = grid.renderPreviewOffscreen(rt, source, 0, micro, thumbs, previews);
\tExpect.isTrue(tier == IMAGE_TILE_PREVIEW, "resident preview renders directly from preview cache");

\tImageTileStreamer streamer = ImageTileStreamer(source, micro, thumbs, previews, 2, 8);
\tstreamer.beginViewportJump(10);
\tstreamer.requestThumbnail(10, true);
\tstreamer.pumpDispatch();
\tstreamer.drainUploads(2.0f, true);
\tExpect.intEq(streamer.totalCancelledGenerations, 1, "viewport jump cancels stale generation");
\tstreamer.close();

\t/* 6. MediaPagerInteraction + ZoomGridInteraction smoke check. */
\tMediaPagerInteraction pager = MediaPagerInteraction();
\tpager.open(1, 10, 1.5);
\tExpect.intEq(pager.stepImmediate(1), 2, "pager step advances");
\tZoomGridInteraction zg = ZoomGridInteraction(180.0, 56.0, 0.56, 1.18);
\tvar z = zg.magnify(AppMagnifyEvent(0.2, 400.0, 300.0, APP_GESTURE_BEGAN), 800.0, 3);
\tbool zoomUpdated = false;
\tswitch (z.tag) {
\t\tcase ZoomGridAction.Updated: {
\t\t\tzoomUpdated = z.data.Updated.cellWidth > 200.0;
\t\t\tbreak;
\t\t}
\t\tdefault: { break; }
\t}
\tExpect.isTrue(zoomUpdated, "zoom grid magnify returns Updated with scaled width");
\tExpect.isTrue(zg.cellWidth > 200.0, "zoom grid scales continuously");

\trt.close();
\tgrid.close();
\tpreviews.close();
\tthumbs.close();
\tmicro.close();
\tdevice.close();
\tprint("PASS_IMAGE_GRID_STDLIB\\n");
\treturn 0;
}
"""
    res = _run_btrc(native_project, native_compile, program)
    assert res.returncode == 0, (res.stdout, res.stderr)
    assert "PASS_IMAGE_GRID_STDLIB" in res.stdout


def test_pager_settle_animation_and_dock_scrubber(native_project, native_compile):
    program = """import Library.UI.Native;
import Library.UI.Native.FilmstripScrubber;
import Library.UI.Native.MediaPagerInteraction;
import Library.System.FileSystem.IO;
import Library.Core.Math;
import Library.Testing;

int main() {
\t/* 1. Regression oracle for drag-to-next-photo settle animation bug:
\t * Calling setAspectRatio() and onResize() every frame during settle MUST NOT reset page to 0. */
\tMediaPagerInteraction pager = MediaPagerInteraction();
\tpager.open(2, 20, 1.5);
\tdouble stageW = 1200.0;
\tdouble stageH = 800.0;
\tpager.pointerDown(800.0, 400.0, stageW, stageH, 0.0);
\tpager.pointerMove(600.0, 400.0, stageW, stageH, 20.0);
\tpager.pointerMove(300.0, 400.0, stageW, stageH, 40.0);
\tExpect.isTrue(pager.page < -400.0, "drag left moves page negative");
\tbool wasTap = pager.pointerUp(stageW, stageH, 45.0, false);
\tExpect.isTrue(!wasTap, "drag release is not a tap");
\tExpect.isTrue(pager.animating, "release starts settle animation to next photo");

\t/* Simulate 120fps render loop calling setAspectRatio every frame (even with refined ratio). */
\tdouble prevPage = pager.page;
\tint animatedFrames = 0;
\tbool committed = false;
\tfor (int step = 1; step <= 40; step++) {
\t\tdouble tMs = 45.0 + (double)step * 8.0;
\t\t/* Even if preview finishes decoding mid-animation with slightly different ratio: */
\t\tpager.setAspectRatio(1.501, stageW, stageH);
\t\tpager.onResize(stageW, stageH);
\t\tvar out = pager.tick(tMs, stageW, stageH);
\t\tswitch (out.tag) {
\t\t\tcase PagerEvent.IndexChanged: {
\t\t\t\tint idx = out.data.IndexChanged.index;
\t\t\t\tExpect.intEq(idx, 3, "commits to next photo after sliding into place");
\t\t\t\tExpect.isTrue(Math.fabs(pager.page) < 0.01, "resets page to 0 upon commit");
\t\t\t\tcommitted = true;
\t\t\t\tbreak;
\t\t\t}
\t\t\tdefault: { break; }
\t\t}
\t\tif (committed) { break; }
\t\t/* During settle animation, page MUST progress monotonically toward -stageW (never reset to 0!). */
\t\tExpect.isTrue(pager.page < -400.0, "page must never snap back to 0 during settle animation");
\t\tExpect.isTrue(pager.page <= prevPage + 0.01, "page slides monotonically left toward -stageW");
\t\tprevPage = pager.page;
\t\tanimatedFrames++;
\t}
\tExpect.isTrue(committed, "settle animation committed index change");
\tExpect.isTrue(animatedFrames >= 15, "smooth multi-frame slide animation before commit");

\t/* 1b. Cursor-anchored interactive swipe-down shrink + release-to-grid-tile animation oracle:
\t * Pulling down shrinks pinned to the mouse cursor (bottom-right), then release flies smoothly into the top-left grid tile. */
\tpager.open(4, 20, 1.5);
\tpager.setDismissTargetRect(80.0, 60.0, 200.0, 133.0);
\tAppKeyModifiers noModPull = AppKeyModifiers(false, false, false, false);
\tpager.scroll(AppScrollEvent(0.0, 40.0, 960.0, 640.0, true, APP_SCROLL_BEGAN, APP_SCROLL_NONE, noModPull), 1.0, stageW, stageH, 100.0);
\tpager.scroll(AppScrollEvent(0.0, 140.0, 960.0, 640.0, true, APP_SCROLL_CHANGED, APP_SCROLL_NONE, noModPull), 1.0, stageW, stageH, 120.0);
\tExpect.isTrue(pager.zoom < 0.85, "pulling down shrinks photo");
\tExpect.isTrue(pager.x > 50.0 && pager.y > 30.0, "pulling down shrinks toward bottom-right mouse cursor");
\tExpect.isTrue(Math.fabs((pager.x + 360.0 * pager.zoom) - 360.0) < 0.05 && Math.fabs((pager.y + 240.0 * pager.zoom) - 240.0) < 0.05, "pixel under cursor stays pinned during interactive shrink");
\tExpect.isTrue(Math.fabs(pager.pull) < 0.01, "interactive pull drives transform directly without bottom-drop offset");
\tExpect.isTrue(pager.shade < 0.75, "backdrop fades smoothly to reveal grid while pulling");
\tpager.scroll(AppScrollEvent(0.0, 0.0, 960.0, 640.0, true, APP_SCROLL_ENDED, APP_SCROLL_NONE, noModPull), 1.0, stageW, stageH, 130.0);
\tExpect.isTrue(pager.isDismissPending(), "release past threshold requests dismiss");
\tpager.beginDismiss(stageW, stageH, 130.0);
\tdouble prevXD = pager.x;
\tdouble prevYD = pager.y;
\tbool dismissed = false;
\tfor (int ds = 1; ds <= 50; ds++) {
\t\tvar dout = pager.tick(130.0 + (double)ds * 8.0, stageW, stageH);
\t\tExpect.isTrue(pager.x <= prevXD + 0.01 && pager.y <= prevYD + 0.01, "on release, photo animates monotonically from cursor toward top-left grid tile");
\t\tprevXD = pager.x;
\t\tprevYD = pager.y;
\t\tswitch (dout.tag) {
\t\t\tcase PagerEvent.Dismissed: { dismissed = true; break; }
\t\t\tdefault: { break; }
\t\t}
\t\tif (dismissed) { break; }
\t}
\tExpect.isTrue(dismissed, "cursor-to-tile dismiss completes cleanly");
\tExpect.isTrue(Math.fabs(pager.x - (-420.0)) < 1.0 && Math.fabs(pager.y - (-273.5)) < 1.0, "dismiss lands on exact grid tile center");

\t/* 1c. Click-and-drag down from the top half keeps the grabbed pixel glued to the cursor (never wobbles upward),
\t * then flies cleanly into the target grid tile on release. */
\tpager.open(5, 20, 1.5);
\tpager.setDismissTargetRect(920.0, 560.0, 200.0, 133.0);
\tpager.pointerDown(600.0, 160.0, stageW, stageH, 400.0);
\tdouble prevDragY = pager.y;
\tfor (int step = 1; step <= 3; step++) {
\t\tdouble curY = 160.0 + (double)step * 100.0;
\t\tpager.pointerMove(600.0, curY, stageW, stageH, 400.0 + (double)step * 20.0);
\t\tExpect.isTrue(pager.y > prevDragY, "click-drag down from top half moves monotonically downward");
\t\tExpect.isTrue(Math.fabs((pager.y + (-240.0) * pager.zoom) - (curY - 400.0)) < 0.05, "grabbed pixel stays glued to live mouse cursor while shrinking");
\t\tprevDragY = pager.y;
\t}
\tpager.pointerUp(stageW, stageH, 470.0, false);
\tExpect.isTrue(pager.isDismissPending(), "click-drag down past threshold requests dismiss");
\tpager.beginDismiss(stageW, stageH, 470.0);
\tvar dragDismissEnd = pager.tick(800.0, stageW, stageH);
\tbool dragDismissed = false;
\tswitch (dragDismissEnd.tag) {
\t\tcase PagerEvent.Dismissed: { dragDismissed = true; break; }
\t\tdefault: { break; }
\t}
\tExpect.isTrue(dragDismissed, "click-drag dismiss completes");
\tExpect.isTrue(Math.fabs(pager.x - 420.0) < 1.0 && Math.fabs(pager.y - 226.5) < 1.0, "click-drag dismiss lands on exact bottom-right grid tile center");

\t/* 2. Dock-style FilmstripScrubber interaction oracle:
\t * Auto-hidden pill -> tap expands & pins -> two-finger scroll -> click-drag scrub -> tap selects -> tap outside collapses. */
\tFilmstripScrubber scrubber = FilmstripScrubber();
\tscrubber.reset(50, 0);
\tExpect.isTrue(!scrubber.isExpanded(), "starts auto-hidden as tiny pill");
\tvar pill = scrubber.collapsedPillRect(stageW, stageH, 1.0);
\tExpect.isTrue(pill.height <= 10.0f && pill.width <= 120.0f, "collapsed pill is compact");

\t/* Tap on collapsed pill expands and pins open. */
\tAppKeyModifiers noMod = AppKeyModifiers(false, false, false, false);
\tAppPointerEvent tapDown = AppPointerEvent(APP_POINTER_PRESSED, APP_POINTER_BUTTON_PRIMARY, stageW * 0.5, stageH - 12.0, noMod, 1);
\tvar o1 = scrubber.onPointer(tapDown, stageW * 0.5, stageH - 12.0, stageW, stageH, 1.0, 100.0);
\tbool o1Consumed = false;
\tswitch (o1.tag) {
\t\tcase ScrubberEvent.Consumed: { o1Consumed = true; break; }
\t\tdefault: { break; }
\t}
\tExpect.isTrue(o1Consumed, "tapping collapsed pill consumes press");
\tExpect.isTrue(scrubber.isPinnedOpen(), "tapping collapsed pill pins Dock open");
\tfor (int f = 1; f <= 30; f++) {
\t\tscrubber.tick(100.0 + (double)f * 10.0, stageW, stageH, 1.0);
\t}
\tExpect.isTrue(scrubber.openProgress > 0.95, "Dock smoothly animates to expanded");
\tvar tiles = scrubber.layoutVisibleTiles(stageW, stageH, 1.0);
\tExpect.isTrue(tiles.length > 5, "expanded Dock lays out visible thumbnails");

\t/* Two-finger horizontal scroll over expanded Dock scrolls scrubber and consumes event. */
\tdouble scrollBefore = scrubber.scrollX;
\tAppScrollEvent hScroll = AppScrollEvent(-120.0, 0.0, stageW * 0.5, stageH - 40.0, true, APP_SCROLL_CHANGED, APP_SCROLL_NONE, noMod);
\tbool scrollHandled = scrubber.onScroll(hScroll, 1.0, stageW, stageH, 450.0);
\tExpect.isTrue(scrollHandled, "two-finger scroll over expanded Dock is consumed");
\tExpect.isTrue(scrubber.scrollX > scrollBefore + 50.0, "two-finger horizontal scroll advances filmstrip");

\t/* Click-and-drag scrubbing inside expanded Dock moves scrollX with momentum. */
\tdouble beforeDrag = scrubber.scrollX;
\tAppPointerEvent dDown = AppPointerEvent(APP_POINTER_PRESSED, APP_POINTER_BUTTON_PRIMARY, 700.0, stageH - 40.0, noMod, 1);
\tAppPointerEvent dMove = AppPointerEvent(APP_POINTER_DRAGGED, APP_POINTER_BUTTON_PRIMARY, 520.0, stageH - 40.0, noMod, 1);
\tAppPointerEvent dUp = AppPointerEvent(APP_POINTER_RELEASED, APP_POINTER_BUTTON_PRIMARY, 520.0, stageH - 40.0, noMod, 1);
\tscrubber.onPointer(dDown, 700.0, stageH - 40.0, stageW, stageH, 1.0, 500.0);
\tscrubber.onPointer(dMove, 520.0, stageH - 40.0, stageW, stageH, 1.0, 520.0);
\tvar dragOut = scrubber.onPointer(dUp, 520.0, stageH - 40.0, stageW, stageH, 1.0, 530.0);
\tbool dragConsumed = false;
\tswitch (dragOut.tag) {
\t\tcase ScrubberEvent.Consumed: { dragConsumed = true; break; }
\t\tdefault: { break; }
\t}
\tExpect.isTrue(dragConsumed, "drag scrub does not accidentally fire tap select");
\tExpect.isTrue(scrubber.scrollX > beforeDrag + 150.0, "drag scrub translates filmstrip");

\t/* Tap on a visible thumbnail jumps directly to that photo. */
\tvar afterTiles = scrubber.layoutVisibleTiles(stageW, stageH, 1.0);
\tvar targetSlot = afterTiles.get(afterTiles.length / 2);
\tdouble tapX = (double)(targetSlot.x + targetSlot.width * 0.5f);
\tdouble tapY = (double)(targetSlot.y + targetSlot.height * 0.5f);
\tscrubber.onPointer(AppPointerEvent(APP_POINTER_PRESSED, APP_POINTER_BUTTON_PRIMARY, tapX, tapY, noMod, 1), tapX, tapY, stageW, stageH, 1.0, 600.0);
\tvar selOut = scrubber.onPointer(AppPointerEvent(APP_POINTER_RELEASED, APP_POINTER_BUTTON_PRIMARY, tapX, tapY, noMod, 1), tapX, tapY, stageW, stageH, 1.0, 615.0);
\tint selPos = -1;
\tswitch (selOut.tag) {
\t\tcase ScrubberEvent.SelectedPosition: { selPos = selOut.data.SelectedPosition.position; break; }
\t\tdefault: { break; }
\t}
\tExpect.isTrue(selPos >= 0, "tapping scrubber thumbnail selects photo");
\tExpect.intEq(selPos, targetSlot.visiblePos, "selected position matches tapped thumbnail");

\t/* Tapping outside expanded Dock collapses it back to tiny pill. */
\tvar outTap = scrubber.onPointer(AppPointerEvent(APP_POINTER_PRESSED, APP_POINTER_BUTTON_PRIMARY, 600.0, 200.0, noMod, 1), 600.0, 200.0, stageW, stageH, 1.0, 700.0);
\tbool outIgnored = false;
\tswitch (outTap.tag) {
\t\tcase ScrubberEvent.Ignored: { outIgnored = true; break; }
\t\tdefault: { break; }
\t}
\tExpect.isTrue(outIgnored, "tap outside Dock passes through to viewer");
\tfor (int f = 1; f <= 40; f++) {
\t\tscrubber.tick(700.0 + (double)f * 12.0, stageW, stageH, 1.0);
\t}
\tExpect.isTrue(scrubber.openProgress < 0.05, "Dock smoothly auto-hides back to collapsed pill");

\tprint("PASS_PAGER_AND_SCRUBBER\\n");
\treturn 0;
}
"""
    res = _run_btrc(native_project, native_compile, program)
    assert res.returncode == 0, (res.stdout, res.stderr)
    assert "PASS_PAGER_AND_SCRUBBER" in res.stdout


# The scenes of the committed references in tests/fixtures/gpu/image_grid. They
# were captured from the WGSL ImageGrid on wgpu-native over Metal (07e5f46c1,
# before the port to @gpu shaders) with this program, its target created by
# GPUTexture.create2D and each frame written with PNG.encode.
REFERENCE_SCENES = """import Library.UI.Native;
import Library.GPU.GPUDevice;
import Library.GPU.GPUTexture;
import Library.UI.Native.ImageGrid;
import Library.UI.Native.ImageTileCache;
import Library.Media.Image;
import Library.Media.Image.PNG;
import Library.System.FileSystem.IO;
import Library.Core.Collections.Vector;

/* Twenty-four items of four shapes, each photo split into two colours so the
 * cover and contain crops show; some dimmed, some flagged. */
class ReferenceSource implements IImageGridSource {
\tpublic int itemCount() { return 24; }

\tpublic bool itemHasKnownAspectRatio(int index) { return true; }

\tpublic float itemAspectRatio(int index) {
\t\tif (index % 4 == 0) { return 0.6667f; }
\t\tif (index % 4 == 1) { return 1.5f; }
\t\tif (index % 4 == 2) { return 1.0f; }
\t\treturn 1.7778f;
\t}

\tpublic bool itemDimmed(int index) { return index % 7 == 3; }

\tpublic bool itemFlagged(int index) { return index % 5 == 1; }

\tpublic Image decodeItem(int index, int maxEdge) { return ReferenceSource.photo(index, 32, 32); }

\tpublic void onAspectRatioResolved(int index, float aspectRatio) {}

\tclass Image photo(int index, int width, int height) {
\t\tvar image = Image(width, height);
\t\tint red = (index * 37) % 180 + 50;
\t\tint green = (index * 71) % 180 + 50;
\t\tint blue = (index * 113) % 180 + 50;
\t\tfor (int y = 0; y < height; y++) {
\t\t\tfor (int x = 0; x < width; x++) {
\t\t\t\timage.setPixel(x, y, x < width / 2 ? RGBA(red, green, 40, 255) : RGBA(40, green, blue, 255));
\t\t\t}
\t\t}
\t\treturn image;
\t}
}

class ReferenceScenes {
\t/* Renders scene `index` (0 to 6) into `target`. */
\tclass void render(int index, ImageGrid grid, ReferenceSource source, Vector<int> order, ImageMicroAtlas micro, ImageThumbnailAtlas thumbs, ImagePreviewCache previews, @TEXTURE@ target) {
\t\tgrid.selectedItemIndex = -1;
\t\tgrid.hoveredItemIndex = -1;
\t\tgrid.scrollY = 0.0f;
\t\tgrid.setGap(8.0f);
\t\tgrid.setTargetTileSize(96.0f);
\t\tgrid.setFit(IMAGE_FIT_COVER);
\t\tif (index == 0) {
\t\t\tgrid.setLayout(IMAGE_GRID_JUSTIFIED); grid.setShape(IMAGE_SHAPE_RECT); grid.setCornerRadiusPx(6.0f);
\t\t} else if (index == 1) {
\t\t\tgrid.setLayout(IMAGE_GRID_FIXED); grid.setFixedAspect(1.0f); grid.setFit(IMAGE_FIT_CONTAIN); grid.setShape(IMAGE_SHAPE_RECT); grid.setCornerRadiusPx(0.0f);
\t\t} else if (index == 2) {
\t\t\tgrid.setLayout(IMAGE_GRID_FIXED); grid.setFixedAspect(4.0f / 3.0f); grid.setShape(IMAGE_SHAPE_CIRCLE);
\t\t} else if (index == 3) {
\t\t\tgrid.setLayout(IMAGE_GRID_FIXED); grid.setFixedAspect(1.0f); grid.setShape(IMAGE_SHAPE_SQUIRCLE);
\t\t\tgrid.selectedItemIndex = 2; grid.hoveredItemIndex = 3;
\t\t} else if (index == 4) {
\t\t\tgrid.setLayout(IMAGE_GRID_MASONRY); grid.setShape(IMAGE_SHAPE_CAPSULE); grid.scrollY = 40.0f;
\t\t}
\t\tif (index <= 4) { grid.renderGridOffscreen(target, source, order, micro, thumbs); return; }
\t\tgrid.renderPreviewOffscreen(target, source, index == 5 ? 0 : 5, micro, thumbs, previews);
\t}
}

int main() {
\tvar source = ReferenceSource();
\tVector<int> order = [];
\tfor (int i = 0; i < 24; i++) { order.push(i); }
\tGPUDevice device = GPUDevice.openHeadless();
\tvar micro = ImageMicroAtlas(device, 64, 1024, 32);
\tvar thumbs = ImageThumbnailAtlas(device, 1, 1024, 256);
\tvar previews = ImagePreviewCache(device, 4);
\tfor (int i = 0; i < 24; i++) { micro.uploadCell(i, ReferenceSource.photo(i, 32, 32)); }
\t/* Item 1 also has a thumbnail, which a tile prefers to its micro cell. */
\tthumbs.uploadTile(1, ReferenceSource.photo(9, 256, 256), 0);
\tpreviews.setActiveItem(0);
\tpreviews.uploadImage(0, ReferenceSource.photo(11, 60, 90));
\tImageGrid? created = ImageGrid.createForFormat(device, GPU_FORMAT_RGBA8_UNORM, 256);
\tif (created == null) { throw "missing ImageGrid"; }
\tImageGrid grid = created;
\tvar target = @CREATE@;
\t@BODY@
\ttarget.close();
\tgrid.close();
\tpreviews.close();
\tthumbs.close();
\tmicro.close();
\tdevice.close();
\treturn 0;
}
"""

REFERENCE_COMPARE = """int failures = 0;
\tfor (int scene = 0; scene < 7; scene++) {
\t\tReferenceScenes.render(scene, grid, source, order, micro, thumbs, previews, target);
\t\tvar drawn = target.readbackImage();
\t\tvar file = File(f"@REFERENCE@/Scene{scene}.png", "rb");
\t\tif (!file.ok()) { throw "missing ImageGrid reference"; }
\t\tvar expected = PNG.decode(file.readBytes());
\t\tfile.close();
\t\tif (drawn.width != expected.width || drawn.height != expected.height) { throw "ImageGrid reference has another size"; }
\t\tint differing = 0;
\t\tfor (int y = 0; y < drawn.height; y++) {
\t\t\tfor (int x = 0; x < drawn.width; x++) {
\t\t\t\tvar a = drawn.pixel(x, y);
\t\t\t\tvar b = expected.pixel(x, y);
\t\t\t\tif (Math.abs(a.red - b.red) > 1 || Math.abs(a.green - b.green) > 1 || Math.abs(a.blue - b.blue) > 1 || Math.abs(a.alpha - b.alpha) > 1) { differing++; }
\t\t\t}
\t\t}
\t\tprint(f"scene {scene}: {differing} pixels differ by more than 1/255\\n");
\t\tfailures += differing;
\t}
\tif (failures == 0) { print("PASS_IMAGE_GRID_REFERENCE\\n"); }"""


def test_image_grid_matches_committed_reference(native_project, native_compile):
    """Every grid shape, fit and layout and both preview paths match the WGSL renderer within 1/255."""
    references = REPO / "tests/fixtures/gpu/image_grid"
    program = (
        REFERENCE_SCENES.replace("@TEXTURE@", "GPUTexture2D")
        .replace(
            "@CREATE@",
            "GPUTexture2D.create(device, 480, 300, GPU_FORMAT_RGBA8_UNORM, "
            "GPU_TEXTURE_USE_SAMPLED + GPU_TEXTURE_USE_RENDER_TARGET + GPU_TEXTURE_USE_COPY_SOURCE)",
        )
        .replace("@BODY@", REFERENCE_COMPARE.replace("@REFERENCE@", str(references)))
        .replace(
            "import Library.Core.Collections.Vector;",
            "import Library.Core.Collections.Vector;\nimport Library.Core.Math;",
        )
    )
    res = _run_btrc(native_project, native_compile, program)
    assert res.returncode == 0, (res.stdout, res.stderr)
    assert "PASS_IMAGE_GRID_REFERENCE" in res.stdout, res.stdout


def test_image_gallery_preserves_window_handlers_and_reentrant_close(native_project, native_compile):
    """ImageGallery leaves window state/screen slots free for hosts and retires its scope on re-entrant close."""
    source, _sdk, _triple = native_project
    root = source.parent.parent
    (root / "btrc.toml").write_text('manifest-version = 1\n[package]\nname = "imageGalleryLifecycleE2E"\n')
    program = """import Library.Core.Collections.Vector;
import Library.Interop.Callback;
import Library.Media.Image.Pixels;
import Library.Testing;
import Library.UI.Native;
import Library.UI.Native.App;
import Library.UI.Native.IGPUView;
import Library.UI.Native.IView;
import Library.UI.Native.IWindow;
import Library.UI.Native.ImageGallery;
import Library.UI.Native.ImageGrid;
import Library.UI.Native.ImageTileCache;

class LifecycleSource implements IImageGridSource {
	public int itemCount() { return 1; }
	public bool itemHasKnownAspectRatio(int index) { return true; }
	public float itemAspectRatio(int index) { return 1.0f; }
	public bool itemDimmed(int index) { return false; }
	public bool itemFlagged(int index) { return false; }
	public Image decodeItem(int index, int maxEdge) { return Image(8, 8); }
	public void onAspectRatioResolved(int index, float aspectRatio) {}
}

class HostStateObserver implements IWindowStateHandler {
	public int calls = 0;
	public @ui void stateChanged(WindowState state) { self.calls++; }
}

class HostScreenObserver implements IWindowScreenHandler {
	public int calls = 0;
	public @ui void screenChanged(WindowState state) { self.calls++; }
}

class ActiveDisplayFrameReg implements ICallbackRegistration {
	private IWindowDisplayFrameHandler? _handler;
	private bool _open = true;
	private int _active = 0;

	public ActiveDisplayFrameReg(IWindowDisplayFrameHandler handler) {
		self._handler = handler;
	}

	public bool isOpen() { return self._open; }

	public void invoke(DisplayFrameEvent event) {
		if (!self._open) { return; }
		var handler = self._handler;
		if (handler == null) { return; }
		self._active++;
		try { handler.displayFrame(event); }
		finally {
			self._active--;
			if (!self._open && self._active == 0) { self._handler = null; }
		}
	}

	public CallbackCancellation cancel() {
		self._open = false;
		if (self._active > 0) { return CALLBACK_CANCELLATION_PENDING; }
		self._handler = null;
		return CALLBACK_CANCELLATION_COMPLETE;
	}

	public CallbackCancellation pollCompletion() {
		if (self._open) { return CALLBACK_CANCELLATION_NOT_REQUESTED; }
		if (self._active > 0) { return CALLBACK_CANCELLATION_PENDING; }
		self._handler = null;
		return CALLBACK_CANCELLATION_COMPLETE;
	}
}

class ReentrantCloseWindow implements IWindow {
	private IWindow _inner;
	public bool simulatedOpen = true;
	public Vector<ActiveDisplayFrameReg> frameRegs = [];

	public ReentrantCloseWindow(IWindow inner) { self._inner = inner; }

	public IWindowCloseTransaction? requestClose(WindowCloseReason reason) { return self._inner.requestClose(reason); }
	public ICallbackRegistration onCloseRequested(IWindowCloseRequestHandler handler, CallbackScope owner) { return self._inner.onCloseRequested(handler, owner); }
	public WindowState state() { return self._inner.state(); }
	public ICallbackRegistration onStateChanged(IWindowStateHandler handler, CallbackScope owner) { return self._inner.onStateChanged(handler, owner); }
	public ICallbackRegistration onScreenChanged(IWindowScreenHandler handler, CallbackScope owner) { return self._inner.onScreenChanged(handler, owner); }
	public bool supportsMode(WindowMode mode) { return self._inner.supportsMode(mode); }
	public void setFullScreen(bool fullScreen) { self._inner.setFullScreen(fullScreen); }
	public bool isFullScreen() { return self._inner.isFullScreen(); }
	public void setPointerLock(bool locked) { self._inner.setPointerLock(locked); }
	public bool isPointerLocked() { return self._inner.isPointerLocked(); }
	public void setKeyboardGrab(bool grabbed) { self._inner.setKeyboardGrab(grabbed); }
	public bool isKeyboardGrabbed() { return self._inner.isKeyboardGrabbed(); }
	public ICallbackRegistration onModeChanged(IWindowModeHandler handler, CallbackScope owner) { return self._inner.onModeChanged(handler, owner); }
	public ICallbackRegistration onPointerMotion(IWindowPointerMotionHandler handler, CallbackScope owner) { return self._inner.onPointerMotion(handler, owner); }
	public bool isOpen() { return self.simulatedOpen && self._inner.isOpen(); }
	public string title() { return self._inner.title(); }
	public void setTitle(string title) { self._inner.setTitle(title); }
	public double contentWidth() { return self._inner.contentWidth(); }
	public double contentHeight() { return self._inner.contentHeight(); }
	public void setContentSize(double width, double height) { self._inner.setContentSize(width, height); }
	public void setMinimumContentSize(double width, double height) { self._inner.setMinimumContentSize(width, height); }
	public void setDarkAppearance(bool dark) { self._inner.setDarkAppearance(dark); }
	public void inheritAppearance() { self._inner.inheritAppearance(); }
	public IView? root() { return self._inner.root(); }
	public void attachRoot(IView view) { self._inner.attachRoot(view); }
	public IView? detachRoot() { return self._inner.detachRoot(); }
	public void show() { self._inner.show(); }
	public void presentSheet(IWindow parent) { self._inner.presentSheet(parent); }
	public void hide() { self._inner.hide(); }
	public bool isVisible() { return self._inner.isVisible(); }
	public bool isFocused() { return self._inner.isFocused(); }
	public void showAlert(string title, string message) { self._inner.showAlert(title, message); }
	public int confirm(string title, string message, Vector<string> buttons) { return self._inner.confirm(title, message, buttons); }
	public string? prompt(string title, string message, string defaultValue = "", string placeholder = "", string confirmLabel = "OK", string cancelLabel = "Cancel") { return self._inner.prompt(title, message, defaultValue, placeholder, confirmLabel, cancelLabel); }
	public void beginBatchUpdates() { self._inner.beginBatchUpdates(); }
	public void endBatchUpdates() { self._inner.endBatchUpdates(); }
	public void batchUpdates(IWindowBatchWork work) { self._inner.batchUpdates(work); }
	public ICallbackRegistration onKey(IWindowKeyHandler handler, CallbackScope owner) { return self._inner.onKey(handler, owner); }
	public CallbackScope scope() { return self._inner.scope(); }
	public ICallbackRegistration onDisplayFrame(IWindowDisplayFrameHandler handler, CallbackScope owner) {
		var reg = ActiveDisplayFrameReg(handler);
		owner.track(reg);
		self.frameRegs.push(reg);
		return reg;
	}
	public void setDisplayFrameActive(bool active) {}
	public bool isDisplayFrameActive() { return false; }
	public CallbackCancellation close() { return self._inner.close(); }
	public CallbackCancellation pollClose() { return self._inner.pollClose(); }

	public void fireClosedDisplayFrame() {
		self.simulatedOpen = false;
		var ev = DisplayFrameEvent(1000000000ULL, 1016666667ULL, 60000, 2.0, 1ULL);
		for reg in self.frameRegs {
			if (reg.isOpen()) { reg.invoke(ev); }
		}
	}
}

int main() {
	GUI.initialize(32);
	var realWindow = GUI.createWindow("GalleryLifecycle", 320.0, 240.0);
	var view = GUI.createGPUView(false);
	realWindow.attachRoot(view);

	// 1. Host app must be able to register onStateChanged and onScreenChanged AFTER constructing ImageGallery.
	var gallery = ImageGallery(realWindow, view, LifecycleSource(), null, false, false);
	var hostScope = CallbackScope();
	var stateObs = HostStateObserver();
	var screenObs = HostScreenObserver();
	realWindow.onStateChanged(stateObs, hostScope);
	realWindow.onScreenChanged(screenObs, hostScope);
	gallery.close();
	hostScope.cancel();

	// 2. Re-entrant ImageGallery.close() from inside displayFrame() must retire its pending scope without SIGABRT.
	var reentrantWindow = ReentrantCloseWindow(realWindow);
	var gallery2 = ImageGallery(reentrantWindow, view, LifecycleSource(), null, false, false);
	Expect.isTrue(reentrantWindow.frameRegs.length == 1, "gallery registered display-frame handler");
	reentrantWindow.fireClosedDisplayFrame();
	Expect.isTrue(!reentrantWindow.frameRegs.get(0).isOpen(), "re-entrant close cancelled display-frame registration");

	realWindow.close();
	GUI.close();
	print("PASS_IMAGE_GALLERY_LIFECYCLE\\n");
	return 0;
}
"""
    source.write_text(program, encoding="utf-8")
    plan = root / "Probe.link.json"
    compiled = native_compile(source, plan_path=plan)
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    generated = root / "Probe.c"
    generated.write_text(compiled.c_source, encoding="utf-8")

    def runner(command, **kwargs):
        flags = ["-O2"] if Path(command[0]).name in {"clang", "clang++"} else []
        return subprocess.run([command[0], *flags, *command[1:]], env=apple_environment(), **kwargs)

    binary = root / "probe"
    NativePlanBuilder(runner=runner).build(
        plan_path=plan,
        generated_c=generated,
        output=binary,
        cc="/usr/bin/clang",
        cxx="/usr/bin/clang++",
    )
    res = subprocess.run(
        [str(binary)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        env={**os.environ, "BTRC_GUI_BACKGROUND": "1"},
    )
    assert res.returncode == 0, (res.returncode, res.stdout, res.stderr)
    assert "PASS_IMAGE_GALLERY_LIFECYCLE" in res.stdout, (res.stdout, res.stderr)
