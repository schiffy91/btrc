"""Dual-compiler parity tests for pure-BTRC UI/Native Wayland and Windows modules."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from tests.harness.toolchains import (
    C_COMPILE_TIMEOUT,
    TOOL_TIMEOUT,
    configured_c_compiler,
)

REPO = Path(__file__).resolve().parents[3]

TEST_SOURCE = r"""
import "./WaylandEditBuffer.btrc";
import "./WaylandMenuModel.btrc";
import "./WaylandSliderModel.btrc";
import "./WaylandTextLayout.btrc";
import "./WaylandWireCodec.btrc";
import "./WindowsNativeMath.btrc";
import Library.Core.Bytes;
import Library.Core.Collections.Vector;
import Library.Testing.Expect;

int main() {
	// 1. WaylandEditBuffer parity with WaylandEditBuffer.c test suite
	WaylandEditBuffer edit = WaylandEditBuffer();
	string family = "👩‍👩‍👧‍👦";
	string mixed = "Aé👩‍👩‍👧‍👦Z";
	Expect.isTrue(edit.reset(mixed));
	Expect.intEq(edit.clusterCount(), 4);
	edit.move(false, false);
	edit.move(false, true);
	Expect.strEq(edit.selection(), family);
	Expect.strEq(edit.draft("文"), "Aé文Z");
	Expect.strEq(edit.text(), mixed);
	Expect.isTrue(edit.replace("文"));
	Expect.strEq(edit.text(), "Aé文Z");
	Expect.isTrue(edit.undo(false));
	Expect.strEq(edit.text(), mixed);
	Expect.isTrue(edit.undo(true));
	Expect.strEq(edit.text(), "Aé文Z");
	Expect.isTrue(edit.deleteChar(false));
	Expect.strEq(edit.text(), "AéZ");
	Expect.isTrue(edit.deleteChar(false));
	Expect.strEq(edit.text(), "AZ");
	Expect.isTrue(edit.deleteChar(true));
	Expect.strEq(edit.text(), "A");

	// Reject invalid UTF-8 transactionally
	Bytes invalid = Bytes();
	invalid.push(255);
	Expect.isFalse(edit.replaceBytes(invalid));
	Expect.strEq(edit.text(), "A");
	Expect.isFalse(edit.resetBytes(invalid));
	Expect.strEq(edit.text(), "A");

	Expect.isTrue(edit.reset("new"));
	Expect.isFalse(edit.undo(false));
	edit.select(0, 999999);
	Expect.isTrue(edit.replace(""));
	Expect.strEq(edit.text(), "");

	// Combining mark merges cluster; 80 edits cap undo at 64
	Expect.isTrue(edit.reset("e"));
	Expect.isTrue(edit.replace("́"));
	Expect.intEq(edit.clusterCount(), 1);
	Expect.intEq(edit.caret(), 3);
	for (int i = 0; i < 80; i++) { Expect.isTrue(edit.replace("X")); }
	int undone = 0;
	while (edit.undo(false)) { undone++; }
	Expect.intEq(undone, 64);
	Expect.isTrue(edit.replace("z"));
	Expect.isFalse(edit.undo(true));

	// Surrounding context, deleteAround, replaceRange
	Expect.isTrue(edit.reset("Xéfoo日Y"));
	edit.select(6, 3);
	WaylandEditContext? ctx = edit.context();
	Expect.isTrue(ctx != null);
	if (ctx != null) {
		Expect.strEq(ctx.text, edit.text());
		Expect.intEq(ctx.anchor, 6);
		Expect.intEq(ctx.cursor, 3);
	}
	Expect.isTrue(edit.deleteAround(1, 3));
	Expect.strEq(edit.text(), "Xéfoo日Y");
	Expect.isTrue(edit.deleteAround(2, 3));
	Expect.strEq(edit.text(), "XfooY");
	Expect.intEq(edit.anchor(), 4);
	Expect.intEq(edit.caret(), 1);
	Expect.isTrue(edit.undo(false));
	Expect.intEq(edit.anchor(), 6);
	Expect.intEq(edit.caret(), 3);
	Expect.isFalse(edit.replaceRange(2, 3, "bad"));
	Expect.strEq(edit.text(), "Xéfoo日Y");
	Expect.isTrue(edit.replaceRange(0, 1, "hello"));
	Expect.strEq(edit.text(), "helloéfoo日Y");
	Expect.isTrue(edit.undo(false));
	Expect.intEq(edit.anchor(), 6);
	Expect.intEq(edit.caret(), 3);

	// Large 6000-byte CJK context window stays <= 4000 bytes on UTF-8 boundaries
	Bytes large = Bytes();
	large.reserve(6000);
	Bytes kanji = Bytes.fromString("日");
	for (int i = 0; i < 2000; i++) { large.appendBytes(kanji); }
	Expect.isTrue(edit.resetBytes(large));
	edit.select(1500, 4500);
	WaylandEditContext? bigCtx = edit.context();
	Expect.isTrue(bigCtx != null);
	if (bigCtx != null) {
		Expect.isTrue(bigCtx.text.length <= 4000);
		Expect.intEq(bigCtx.cursor - bigCtx.anchor, 3000);
		Expect.intEq(bigCtx.anchor % 3, 0);
		Expect.intEq(bigCtx.text.length % 3, 0);
	}
	edit.select(0, 6000);
	Expect.isTrue(edit.context() == null);

	// 2. WaylandSliderModel geometry & pixel painting
	WaylandSliderModel slider = WaylandSliderModel(0.0, 100.0, 50.0, 10.0);
	Expect.isTrue(slider.isMarked());
	double center = slider.center(10.0, 200.0);
	Expect.isTrue(center > 109.9 && center < 110.1);
	double mapped = slider.valueAtPosition(10.0, 200.0, 110.0);
	Expect.isTrue(mapped > 49.9 && mapped < 50.1);
	Expect.isTrue(slider.valueAtPosition(10.0, 200.0, -50.0) == 0.0);
	Expect.isTrue(slider.valueAtPosition(10.0, 200.0, 500.0) == 100.0);

	Bytes canvas = Bytes();
	canvas.resize(200 * 32 * 4);
	slider.paintRgba(canvas, 200, 32, 1.0, 0.0, 0.0, 200.0, 32.0, 0.0, 0.0, 200.0, 32.0, true, true, true);
	// Center pixel of knob should be dark handle shade (222)
	int knobOffset = (13 * 200 + 100) * 4;
	Expect.intEq(canvas.get(knobOffset), 222);
	Expect.intEq(canvas.get(knobOffset + 3), 255);
	// Active left track pixel should be accent (53, 132, 228)
	int trackOffset = (13 * 200 + 40) * 4;
	Expect.intEq(canvas.get(trackOffset), 53);
	Expect.intEq(canvas.get(trackOffset + 1), 132);
	Expect.intEq(canvas.get(trackOffset + 2), 228);

	// 3. WindowsNativeMath helpers
	Expect.strEq(WindowsNativeMath.formatMenuDisplayText("Save & Keep", "Ctrl+S"), "Save && Keep\tCtrl+S");
	Expect.strEq(WindowsNativeMath.formatMenuDisplayText("Plain", ""), "Plain");
	Expect.intEq(WindowsNativeMath.namedVirtualKey("Escape"), 0x1b);
	Expect.intEq(WindowsNativeMath.namedVirtualKey("PageDown"), 0x22);
	Expect.intEq(WindowsNativeMath.namedVirtualKey("Unknown"), 0);

	Vector<int> parents = [0, 1, 1];
	Vector<bool> enabled = [true, true, false];
	Expect.isTrue(WindowsNativeMath.menuRowEnabled(parents, enabled, 1));
	Expect.isFalse(WindowsNativeMath.menuRowEnabled(parents, enabled, 2));
	enabled.set(0, false);
	Expect.isFalse(WindowsNativeMath.menuRowEnabled(parents, enabled, 1));

	// 100mm touchpad (10 cm, unit=0x11 cm, exp=-1 => 100 * 10^-1 = 10 cm => 10 * 96 / 2.54)
	double widthPx = WindowsNativeMath.hidAxisDimension(0, 100, 0, 1000, 0x11u, 0x0fu);
	Expect.isTrue(widthPx > 377.9 && widthPx < 378.0);
	// Fallback to logical range when physical invalid
	double logicalPx = WindowsNativeMath.hidAxisDimension(0, 0, 0, 1200, 0x11u, 0u);
	Expect.isTrue(logicalPx > 1199.9 && logicalPx < 1200.1);

	// 4. WaylandTextLayout separator, tab-stop, paragraph, and glyph blending parity
	Expect.intEq(WaylandTextLayout.separatorSize(Bytes.fromString("a\r\n"), 3), 2);
	Expect.intEq(WaylandTextLayout.separatorSize(Bytes.fromString("a\n"), 2), 1);
	Expect.intEq(WaylandTextLayout.separatorSize(Bytes.fromString("a\u2028"), 4), 3);
	Expect.intEq(WaylandTextLayout.separatorSize(Bytes.fromString("abc"), 3), 0);
	double gap = WaylandTextLayout.tabAdvance(10.0, 64.0, 200.0);
	Expect.isTrue(gap > 53.9 && gap < 54.1);
	double minGap = WaylandTextLayout.tabAdvance(63.0, 64.0, 200.0);
	Expect.isTrue(minGap > 64.9 && minGap < 65.1);
	Expect.intEq(WaylandTextLayout.trimSoftEnd(Bytes.fromString("hi "), 0, 3, true), 2);
	Expect.intEq(WaylandTextLayout.trimSoftEnd(Bytes.fromString("hi "), 0, 3, false), 3);
	Vector<int> paras = WaylandTextLayout.paragraphBounds("AV AV\r\nAV");
	Expect.intEq(paras.length, 4);
	Expect.intEq(paras.get(0), 0);
	Expect.intEq(paras.get(1), 5);
	Expect.intEq(paras.get(2), 7);
	Expect.intEq(paras.get(3), 9);

	Bytes mask = Bytes();
	mask.push(255);
	mask.push(128);
	Bytes glyphDst = Bytes();
	glyphDst.resize(4 * 2 * 4);
	WaylandGlyphClipRect clip = WaylandTextLayout.clipGlyphRect(4, 2, 1.0, 0.0, 0.0, 4.0, 2.0, 0.0, 0.0, 4.0, 2.0, 1.0, 0.0, 0, 0, 2, 1);
	Expect.intEq(clip.x0, 1);
	Expect.intEq(clip.x1, 3);
	WaylandTextLayout.blendGlyphRun(glyphDst, 4, 2, mask, 2, 1, false, 1.0, 0.0, clip, 200, 100, 50, 255);
	Expect.intEq(glyphDst.get(4), 200);
	Expect.intEq(glyphDst.get(7), 255);
	Expect.intEq(glyphDst.get(11), 128);

	// 5. WaylandWireCodec framing, fixed-point, array, and string round-trip
	WaylandWireWriter body = WaylandWireWriter();
	body.writeUint32(42u);
	body.writeInt32(-17);
	body.writeFixed(12.5);
	body.writeString("wl_compositor");
	Bytes arr = Bytes();
	arr.push(1);
	arr.push(2);
	arr.push(3);
	body.writeArray(arr);
	Bytes framed = WaylandWireWriter.frameMessage(7u, 3u, body.bytes());
	WaylandWireReader reader = WaylandWireReader(framed);
	WaylandWireHeader? hdr = reader.readHeader();
	Expect.isTrue(hdr != null);
	if (hdr != null) {
		Expect.intEq((int)hdr.objectId, 7);
		Expect.intEq((int)hdr.opcode, 3);
		Expect.intEq((int)hdr.size, framed.length);
	}
	Expect.intEq((int)reader.readUint32(), 42);
	Expect.intEq(reader.readInt32(), -17);
	double fixedVal = reader.readFixed();
	Expect.isTrue(fixedVal > 12.49 && fixedVal < 12.51);
	Expect.strEq(reader.readString(), "wl_compositor");
	Bytes decodedArr = reader.readArray();
	Expect.intEq(decodedArr.length, 3);
	Expect.intEq(decodedArr.get(2), 3);
	Expect.isTrue(reader.isValid());
	Expect.intEq(reader.remaining(), 0);

	// 6. WaylandMenuModel layout, selection stepping, scrolling, and hit-testing
	Vector<bool> menuSelectable = [true, false, true, true, true];
	WaylandMenuModel menu = WaylandMenuModel(menuSelectable, 400, 90, 140.2);
	Expect.intEq(menu.width(), 141);
	Expect.intEq(menu.visible(), 3);
	Expect.intEq(menu.step(1), 0);
	Expect.intEq(menu.step(1), 2);  // skips separator at index 1
	Expect.intEq(menu.step(1), 3);  // scrolls viewport so first=1
	Expect.intEq(menu.first(), 1);
	Expect.intEq(menu.rowAtY(4.0), 1);
	Expect.intEq(menu.rowAtY(30.0), 2);
	Expect.intEq(menu.submenuAnchorY(3), 56);

	print("PASS UI_NATIVE_PURE_BTRC");
	return 0;
}
"""


def test_ui_native_pure_btrc_modules_both_compilers(tmp_path: Path, semantic_btrcc: Path) -> None:
    shutil.copy2(
        REPO / "src/stdlib/UI/Native/Linux/Wayland/WaylandEditBuffer.btrc",
        tmp_path / "WaylandEditBuffer.btrc",
    )
    shutil.copy2(
        REPO / "src/stdlib/UI/Native/Linux/Wayland/WaylandMenuModel.btrc",
        tmp_path / "WaylandMenuModel.btrc",
    )
    shutil.copy2(
        REPO / "src/stdlib/UI/Native/Linux/Wayland/WaylandSliderModel.btrc",
        tmp_path / "WaylandSliderModel.btrc",
    )
    shutil.copy2(
        REPO / "src/stdlib/UI/Native/Linux/Wayland/WaylandTextLayout.btrc",
        tmp_path / "WaylandTextLayout.btrc",
    )
    shutil.copy2(
        REPO / "src/stdlib/UI/Native/Linux/Wayland/WaylandWireCodec.btrc",
        tmp_path / "WaylandWireCodec.btrc",
    )
    shutil.copy2(
        REPO / "src/stdlib/UI/Native/Windows/WindowsNativeMath.btrc",
        tmp_path / "WindowsNativeMath.btrc",
    )
    source = tmp_path / "UiNativePureTest.btrc"
    source.write_text(TEST_SOURCE, encoding="utf-8")
    cc = configured_c_compiler()

    emitted: dict[str, str] = {}
    for name in ("python", "selfhost"):
        c_out = tmp_path / f"ui_native_{name}.c"
        exe = tmp_path / f"ui_native_{name}"
        if name == "selfhost":
            res = subprocess.run(
                [str(semantic_btrcc), str(source), "-o", str(c_out)],
                cwd=REPO,
                capture_output=True,
                text=True,
                timeout=TOOL_TIMEOUT,
            )
            assert res.returncode == 0, f"{name} transpile failed:\n{res.stderr}"
        else:
            res = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "src.compiler.python.main",
                    str(source),
                    "-o",
                    str(c_out),
                ],
                cwd=REPO,
                capture_output=True,
                text=True,
                timeout=TOOL_TIMEOUT,
            )
            assert res.returncode == 0, f"{name} transpile failed:\n{res.stderr}"

        emitted[name] = c_out.read_text(encoding="utf-8")
        compile_res = subprocess.run(
            [
                *cc,
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-O2",
                str(c_out),
                "-lm",
                "-lpthread",
                "-o",
                str(exe),
            ],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=C_COMPILE_TIMEOUT,
        )
        assert compile_res.returncode == 0, f"{name} C11 compile failed:\n{compile_res.stderr}"
        run_res = subprocess.run(
            [str(exe)],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=TOOL_TIMEOUT,
        )
        assert run_res.returncode == 0, f"{name} run failed:\n{run_res.stdout}\n{run_res.stderr}"
        assert "PASS UI_NATIVE_PURE_BTRC" in run_res.stdout

    assert emitted["python"] == emitted["selfhost"], "Python and self-hosted C outputs diverged"
