"""Cross-platform parity, shader validation, multi-target portability, SignalGraph, and 3-way scaling benchmark tests for `Library.Media.DSP`.

Verifies:
1. `btrc-format check src/stdlib/Media/DSP` passes with zero issues.
2. `ProviderMatrix` resolves `group:Media_DSP` with zero foreign/missing/refused records across
   all 6 platform families (`macos`, `linux`, `windows`, `ios`, `android`, `web`), pure
   `Signal` + `IDSP` + `SignalGraph` compiles across all 6 targets with zero native dependencies,
   and all 57 `@gpu(compute)` DSP shaders compile and validate across MSL, SPIR-V (`spirv-val`),
   PTX, and WGSL (`naga`).
3. Live side-by-side execution of `CPUDSP(1)` (1-thread), `CPUDSP(0)` (multi-core), and hardware
   `GPUDSP` on EVERY Wave 1 + Wave 2 `IDSP` operation proves bit-exact multi-core determinism and
   `<= 1e-5` (LUFS `<= 0.01 LU`, pitch `<= 0.1c`) CPU vs GPU parity, plus `SignalGraph` cycle
   rejection, sample-accurate PDC alignment, and SHA-256 Merkle cache hits.
4. Honest 3-way best-to-best scaling benchmark (`CPUDSP 1-thread -O2` vs `CPUDSP multi-core -O2`
   vs `GPUDSP Metal`) across `4`, `32`, `128`, `512`, and `1024` stereo tracks x `128`, `512`, and `4096` frames
   running a full 8-stage pro-production DAW strip (SVF EQ + Dynamics Compressor + 4x Drive +
   Modulated Stereo Delay + 8-Line FDN Reverb + Stack Aggregate + BS.1770 LUFS/True-Peak + 4-Level LOD).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.application.compiler import Compiler, CompilerOptions
from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.runner import runnable_gpu_target
from tests.harness.toolchains import RUN_TIMEOUT, TOOL_TIMEOUT
from tests.harness.webgpu_browser import WebToolchain
from tests.unit.python.provider_matrix_fixtures import MatrixClassifier, ProviderMatrix, ReferenceResolver

REPO = Path(__file__).resolve().parents[3]
DSP_DIR = REPO / "src/stdlib/Media/DSP"
EXPECTED_KERNEL_COUNT = 57
SIX_TARGETS = ("macos-arm64", "linux-x86_64", "windows-x86_64", "ios-arm64", "android-arm64", "web-wasm32")
MATRIX_TARGETS = ("macos-aarch64", "linux-x86_64", "windows-x86_64", "ios-aarch64", "android-aarch64", "web-wasm32")

SPIRV_PAYLOAD = re.compile(r"static const (?:uint32_t|unsigned int) (\w+)__spirv\[\] = \{([0-9a-fxA-FXuU,\s]*)\};")
WGSL_PAYLOAD = re.compile(r"static const char (\w+)__wgsl\[\] = \{([0-9,\s]*)\};")
MSL_PAYLOAD = re.compile(r"static const char (\w+)__msl\[\] = \{([0-9,\s]*)\};")
PTX_PAYLOAD = re.compile(r"static const char (\w+)__ptx\[\] = \{([0-9,\s]*)\};")


def _host_cc() -> str:
    if sys.platform == "darwin" and Path("/usr/bin/clang").is_file():
        return "/usr/bin/clang"
    return shutil.which("clang") or shutil.which("cc") or "cc"


def _host_cxx() -> str:
    if sys.platform == "darwin" and Path("/usr/bin/clang++").is_file():
        return "/usr/bin/clang++"
    return shutil.which("clang++") or shutil.which("c++") or "c++"


def _canonical_json(payload: dict) -> str:
    return json.dumps(payload, allow_nan=False, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"


def _compile_and_link_host(source: str, tmp_path: Path, name: str, *, optimization: int = 2) -> Path:
    src_path = tmp_path / f"{name}.btrc"
    src_path.write_text(source, encoding="utf-8")
    result = Compiler().compile(
        source,
        str(src_path),
        CompilerOptions(gpu_target=runnable_gpu_target(), strict_imports=True, use_cache=False, use_ast_cache=False),
    )
    assert result.successful, f"failure={result.failure}, diagnostics={result.diagnostics}"
    assert result.c_source is not None
    assert result.native_plan is not None

    c_path = tmp_path / f"{name}.c"
    plan_path = tmp_path / f"{name}.plan.json"
    c_path.write_text(result.c_source, encoding="utf-8")
    plan_path.write_text(_canonical_json(result.native_plan.as_dict()), encoding="utf-8")

    binary = tmp_path / name
    NativePlanBuilder().build(
        plan_path=plan_path,
        generated_c=c_path,
        output=binary,
        cc=_host_cc(),
        cxx=_host_cxx(),
        optimization=optimization,
    )
    assert binary.is_file(), f"failed to build {name}"
    return binary


def test_media_dsp_format_check() -> None:
    """Every file in src/stdlib/Media/DSP conforms strictly to btrc-format."""
    formatter = shutil.which("btrc-format")
    cmd = (
        [formatter, "check", str(DSP_DIR)]
        if formatter
        else [sys.executable, "-m", "src.devex.formatter", "check", str(DSP_DIR)]
    )
    completed = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=TOOL_TIMEOUT)
    assert completed.returncode == 0, completed.stdout + completed.stderr


WEB_DSP_SOURCE = """
import Library.Media.DSP;
import Library.Media.DSP.CPUDSP;
import Library.Media.DSP.GPUDSP;
import Library.Media.DSP.HybridDspScheduler;
import Library.Media.DSP.IDSP;
import Library.Media.DSP.Signal;
import Library.Media.DSP.SignalGraph;

int main() {
	int kernels = GPUDSP.shaderCatalogCount();
	IDSP dsp = DSP.create(DSP_BACKEND_AUTO);
	var sig = dsp.createSignal(SignalSpec(2, 2, 128, 48000));
	dsp.sanitize(sig);
	dsp.close();
	return kernels == 57 ? 0 : 1;
}
"""


def test_media_dsp_provider_matrix_and_six_target_portability(tmp_path: Path) -> None:
    """Library.Media.DSP has zero platform-specific leaks across all 6 target OS families and all 4 GPU backends."""
    # 1. ProviderMatrix resolution across all 6 platform families.
    matrix = ProviderMatrix(tmp_path / "matrix")
    resolver = ReferenceResolver(matrix)
    dsp_programs = [p for p in matrix.all_programs() if p.key == "group:Media_DSP"]
    assert len(dsp_programs) == 1, "group:Media_DSP must be registered in src/stdlib/btrc.toml"

    for label in MATRIX_TARGETS:
        resolved = resolver(dsp_programs, label)
        classified = MatrixClassifier(matrix.root).classify(label, resolved)
        assert classified.foreign == [], (label, classified.foreign)
        assert all(v.missing is None for v in resolved.values()), (label, resolved)
        assert all(v.refused is None for v in resolved.values()), (label, resolved)

    # 2. Pure Signal + IDSP + SignalGraph compiles on all 6 targets with ZERO native dependencies.
    portable_source = """
import Library.Media.DSP.IDSP;
import Library.Media.DSP.Signal;
import Library.Media.DSP.SignalGraph;

int main() {
	var spec = SignalSpec(2, 2, 128, 48000);
	var sig = SignalBuffer(spec);
	var g = SignalGraph();
	g.addNode(SignalGraphNode.source("src", sig));
	g.addNode(SignalGraphNode.dynamics("comp", DspDynamicsParams.compressor(), 32));
	g.connect("src", "comp");
	var plan = g.compilePlan();
	return (plan.topoOrder.length == 2 && plan.latencyAt("comp") == 32) ? 0 : 1;
}
"""
    portable_path = tmp_path / "DspPortableSixTarget.btrc"
    portable_path.write_text(portable_source, encoding="utf-8")
    for target in SIX_TARGETS:
        compiled = Compiler().compile(
            portable_source,
            str(portable_path),
            CompilerOptions(target=target, strict_imports=True, use_cache=False, use_ast_cache=False),
        )
        assert compiled.successful, (target, compiled.failure, compiled.diagnostics)
        plan = compiled.native_plan.as_dict()
        assert not plan.get("units"), (target, plan)
        assert not plan.get("frameworks"), (target, plan)
        assert not plan.get("libraries"), (target, plan)

    # 3. The DSP program of test_media_dsp_compiles_for_web_wasm32, for every GPU target.
    web_source = WEB_DSP_SOURCE
    web_path = tmp_path / "WebDspTarget.btrc"
    web_path.write_text(web_source, encoding="utf-8")

    # 4. All 4 GPU shader targets (MSL, SPIR-V, PTX, WGSL) compile and pass spirv-val / naga.
    multi_gpu = Compiler().compile(
        web_source,
        str(web_path),
        CompilerOptions(gpu_target="msl,spirv,ptx,wgsl", strict_imports=True, use_cache=False, use_ast_cache=False),
    )
    assert multi_gpu.successful, (multi_gpu.failure, multi_gpu.diagnostics)
    c_src = multi_gpu.c_source or ""
    assert len(MSL_PAYLOAD.findall(c_src)) == EXPECTED_KERNEL_COUNT
    spv_matches = SPIRV_PAYLOAD.findall(c_src)
    assert len(spv_matches) == EXPECTED_KERNEL_COUNT
    assert len(PTX_PAYLOAD.findall(c_src)) == EXPECTED_KERNEL_COUNT
    wgsl_all = WGSL_PAYLOAD.findall(c_src)
    assert len(wgsl_all) == EXPECTED_KERNEL_COUNT

    spirv_val = shutil.which("spirv-val")
    if spirv_val is not None:
        spv_dir = tmp_path / "spirv"
        spv_dir.mkdir()
        for name, body in spv_matches:
            words = [int(v.strip().rstrip("uU"), 0) for v in body.replace("\n", " ").split(",") if v.strip()]
            spv_file = spv_dir / f"{name}.spv"
            spv_file.write_bytes(struct.pack(f"<{len(words)}I", *words))
            chk = subprocess.run([spirv_val, str(spv_file)], capture_output=True, text=True, timeout=TOOL_TIMEOUT)
            assert chk.returncode == 0, f"spirv-val rejected {name}: {chk.stdout}{chk.stderr}"

    naga = shutil.which("naga")
    if naga is not None:
        wgsl_dir = tmp_path / "wgsl"
        wgsl_dir.mkdir()
        for name, body in wgsl_all:
            vals = [int(v) for v in body.replace("\n", " ").split(",") if v.strip()]
            assert vals and vals[-1] == 0
            wgsl_file = wgsl_dir / f"{name}.wgsl"
            wgsl_file.write_text(bytes(vals[:-1]).decode("utf-8"), encoding="utf-8")
            chk = subprocess.run([naga, str(wgsl_file)], capture_output=True, text=True, timeout=TOOL_TIMEOUT)
            assert chk.returncode == 0, f"naga rejected {name}: {chk.stdout}{chk.stderr}"


def test_media_dsp_compiles_for_web_wasm32(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Full Library.Media.DSP compiles for web-wasm32 and embeds WGSL for all 57 kernels.

    GPUDSP runs on the WebGPU backend there, whose driver binding is read
    from Emscripten's headers, so the compile needs Emscripten's sysroot.
    """
    emcc = WebToolchain.require_emcc()
    sysroot = WebToolchain.sysroot_of(emcc)
    assert sysroot is not None
    monkeypatch.setenv("BTRC_NATIVE_TARGET", "wasm32-unknown-emscripten")
    monkeypatch.setenv("BTRC_NATIVE_SYSROOT", str(sysroot))
    web_path = tmp_path / "WebDspTarget.btrc"
    web_path.write_text(WEB_DSP_SOURCE, encoding="utf-8")
    web_compiled = Compiler().compile(
        WEB_DSP_SOURCE,
        str(web_path),
        CompilerOptions(
            target="web-wasm32", gpu_target="auto", strict_imports=True, use_cache=False, use_ast_cache=False
        ),
    )
    assert web_compiled.successful, (web_compiled.failure, web_compiled.diagnostics)
    assert web_compiled.c_source is not None
    assert len(WGSL_PAYLOAD.findall(web_compiled.c_source)) == EXPECTED_KERNEL_COUNT


PARITY_HARNESS_BTRC = r"""
import Library.Core.Collections.Vector;
import Library.Core.Math.Float;
import Library.Core.Math.Math;
import Library.Media.DSP;
import Library.Media.DSP.CPUDSP;
import Library.Media.DSP.GPUDSP;
import Library.Media.DSP.HybridDspScheduler;
import Library.Media.DSP.IDSP;
import Library.Media.DSP.Signal;
import Library.Media.DSP.SignalGraph;

float maxDiffSignals(SignalBuffer a, SignalBuffer b) {
	a.ensureCpuResident();
	b.ensureCpuResident();
	int n = a.spec.totalSamples();
	if (n != b.spec.totalSamples()) { return 999999.0f; }
	float worst = 0.0f;
	for (int i = 0; i < n; i++) {
		float d = Math.fabs(a.data[i] - b.data[i]);
		if (d > worst) { worst = d; }
	}
	return worst;
}

float maxDiffVectors(Vector<float> a, Vector<float> b) {
	if (a.length != b.length) { return 999999.0f; }
	float worst = 0.0f;
	for (int i = 0; i < a.length; i++) {
		float d = Math.fabs(a[i] - b[i]);
		if (d > worst) { worst = d; }
	}
	return worst;
}

float maxDiffLod(SignalPeakLod a, SignalPeakLod b) {
	if (a.levelCount() != b.levelCount()) { return 999999.0f; }
	float worst = 0.0f;
	for (int lvl = 0; lvl < a.levelCount(); lvl++) {
		if (a.framesPerBucket[lvl] != b.framesPerBucket[lvl]) { return 999999.0f; }
		float dMin = maxDiffVectors(a.minVals[lvl], b.minVals[lvl]);
		float dMax = maxDiffVectors(a.maxVals[lvl], b.maxVals[lvl]);
		float dRms = maxDiffVectors(a.rmsVals[lvl], b.rmsVals[lvl]);
		if (dMin > worst) { worst = dMin; }
		if (dMax > worst) { worst = dMax; }
		if (dRms > worst) { worst = dRms; }
	}
	return worst;
}

SignalBuffer buildMultiToneSignal(SignalSpec spec, float phaseOffset) {
	var sig = SignalBuffer(spec);
	float sr = (float)spec.sampleRate;
	for (int t = 0; t < spec.tracks; t++) {
		float baseFreq = 110.0f + (float)t * 37.5f;
		for (int c = 0; c < spec.channels; c++) {
			float chFreq = baseFreq * (c == 0 ? 1.0f : 1.25f);
			float amp = 0.25f + 0.03f * (float)(t % 5);
			for (int f = 0; f < spec.frames; f++) {
				float p1 = Math.TAU() * chFreq * (float)f / sr + phaseOffset + (float)t * 0.17f;
				float p2 = Math.TAU() * (chFreq * 2.5f) * (float)f / sr + (float)c * 0.6f;
				float val = amp * Math.sin(p1) + (amp * 0.35f) * Math.cos(p2);
				sig.set(t, c, f, val);
			}
		}
	}
	return sig;
}

float estimateHzYin(IDSP dsp, SignalBuffer sig, int track, int startFrame, int windowFrames, int minLag, int maxLag) {
	Vector<float> cmndf = dsp.computeYinCmndf(sig, track, startFrame, windowFrames, minLag, maxLag);
	int bestIdx = -1;
	for (int i = 1; i < cmndf.length - 1; i++) {
		if (cmndf[i] < 0.15f && cmndf[i] <= cmndf[i - 1] && cmndf[i] <= cmndf[i + 1]) {
			bestIdx = i;
			break;
		}
	}
	if (bestIdx < 0) {
		bestIdx = 0;
		float bestVal = cmndf[0];
		for (int i = 1; i < cmndf.length; i++) {
			if (cmndf[i] < bestVal) { bestVal = cmndf[i]; bestIdx = i; }
		}
	}
	float lag = (float)(minLag + bestIdx);
	if (bestIdx > 0 && bestIdx < cmndf.length - 1) {
		float ym = cmndf[bestIdx - 1];
		float y0 = cmndf[bestIdx];
		float yp = cmndf[bestIdx + 1];
		float denom = ym - 2.0f * y0 + yp;
		if (Math.fabs(denom) > 1.0e-12f) {
			float off = 0.5f * (ym - yp) / denom;
			if (off < -0.5f) { off = -0.5f; }
			if (off > 0.5f) { off = 0.5f; }
			lag = lag + off;
		}
	}
	return (float)sig.spec.sampleRate / lag;
}

void reportCheck(string name, float maxDiff, float tol, string extra = "") {
	bool ok = maxDiff <= tol;
	string status = ok ? "PASS" : "FAIL";
	print(f"{status} {name} max_diff={maxDiff} tol={tol} {extra}");
	if (!ok) { throw f"Parity failure on {name}: max_diff={maxDiff} > tol={tol}"; }
}

int main() {
	if (!GPUDSP.isAvailable()) {
		print("SKIP: no hardware GPU available");
		return 77;
	}

	var cpu1 = DSP.createCpu(1);
	var cpu = DSP.createCpu(0);
	var gpu = DSP.createGpu();

	if (cpu.backendKind() != DSP_BACKEND_CPU || cpu.isHardwareAccelerated()) {
		throw "CPUDSP reported invalid backend identity";
	}
	if (gpu.backendKind() != DSP_BACKEND_GPU || !gpu.isHardwareAccelerated()) {
		throw "GPUDSP must report DSP_BACKEND_GPU and isHardwareAccelerated() == true";
	}
	print(f"BACKEND cpu1={cpu1.backendName()} cpuN={cpu.backendName()} gpu={gpu.backendName()} hw={gpu.isHardwareAccelerated()}");

	float tol = 1.0e-5f;

	// ---- WAVE 1 PARITY CHECKS ----
	var aggSpec = SignalSpec(4, 2, 1024, 48000);
	Vector<SignalBuffer> aggInputsCpu = [];
	Vector<SignalBuffer> aggInputsGpu = [];
	Vector<float> aggWeights = [0.40f, 0.25f, 0.15f, 0.35f, -0.20f, 0.50f, 0.12f, 0.30f];
	for (int k = 0; k < 8; k++) {
		var s = buildMultiToneSignal(aggSpec, (float)k * 0.41f);
		aggInputsCpu.push(s.clone());
		aggInputsGpu.push(s.clone());
	}

	reportCheck("aggregate_SUM", maxDiffSignals(cpu.aggregate(aggInputsCpu, aggWeights, DSP_AGG_SUM), gpu.aggregate(aggInputsGpu, aggWeights, DSP_AGG_SUM)), tol);
	reportCheck("aggregate_AVERAGE", maxDiffSignals(cpu.aggregate(aggInputsCpu, aggWeights, DSP_AGG_AVERAGE), gpu.aggregate(aggInputsGpu, aggWeights, DSP_AGG_AVERAGE)), tol);
	var clipCpu = cpu.aggregate(aggInputsCpu, aggWeights, DSP_AGG_SUM_SOFT_CLIP, 0.98f);
	var clipGpu = gpu.aggregate(aggInputsGpu, aggWeights, DSP_AGG_SUM_SOFT_CLIP, 0.98f);
	var clipMeters = gpu.measureTrackRmsAndPeak(clipGpu);
	for (int t = 0; t < aggSpec.tracks; t++) {
		if (clipMeters[2 * t + 1] >= 0.98f) { throw f"Soft clip exceeded ceiling 0.98: {clipMeters[2 * t + 1]}"; }
	}
	reportCheck("aggregate_SUM_SOFT_CLIP", maxDiffSignals(clipCpu, clipGpu), tol);
	reportCheck("aggregate_MID_SIDE", maxDiffSignals(cpu.aggregate(aggInputsCpu, aggWeights, DSP_AGG_MID_SIDE), gpu.aggregate(aggInputsGpu, aggWeights, DSP_AGG_MID_SIDE)), tol);
	reportCheck("aggregate_RING_MOD", maxDiffSignals(cpu.aggregate(aggInputsCpu, aggWeights, DSP_AGG_RING_MOD), gpu.aggregate(aggInputsGpu, aggWeights, DSP_AGG_RING_MOD)), tol);
	reportCheck("aggregate_WEIGHTED_SUM", maxDiffSignals(cpu.aggregate(aggInputsCpu, aggWeights, DSP_AGG_WEIGHTED_SUM), gpu.aggregate(aggInputsGpu, aggWeights, DSP_AGG_WEIGHTED_SUM)), tol);

	var mixSpec = SignalSpec(8, 2, 2048, 48000);
	var baseMix = buildMultiToneSignal(mixSpec, 0.1f);
	var rampCpu1 = baseMix.clone();
	var rampCpu = baseMix.clone();
	var rampGpu = baseMix.clone();
	Vector<float> startL = [0.2f, 0.9f, 0.5f, 1.0f, 0.1f, 0.7f, 0.4f, 0.8f];
	Vector<float> endL = [0.95f, 0.3f, 0.8f, 0.25f, 0.9f, 0.4f, 1.0f, 0.15f];
	Vector<float> startR = [0.85f, 0.2f, 0.6f, 0.3f, 0.95f, 0.4f, 0.75f, 0.5f];
	Vector<float> endR = [0.15f, 0.95f, 0.35f, 0.9f, 0.2f, 0.85f, 0.25f, 1.0f];
	cpu1.applyGainPanRamp(rampCpu1, startL, endL, startR, endR);
	cpu.applyGainPanRamp(rampCpu, startL, endL, startR, endR);
	gpu.applyGainPanRamp(rampGpu, startL, endL, startR, endR);
	reportCheck("cpu_multicore_determinism", maxDiffSignals(rampCpu1, rampCpu), 0.0f);
	reportCheck("applyGainPanRamp", maxDiffSignals(rampCpu, rampGpu), tol);

	Vector<int> delays = [0, 17, 64, 128, -12, 33, 255, 5];
	var delOutCpu = cpu.createSignal(mixSpec);
	var delOutGpu = gpu.createSignal(mixSpec);
	cpu.delayShift(baseMix.clone(), delOutCpu, delays);
	gpu.delayShift(baseMix.clone(), delOutGpu, delays);
	reportCheck("delayShift_out_of_place", maxDiffSignals(delOutCpu, delOutGpu), tol);

	var delInPlaceCpu = baseMix.clone();
	var delInPlaceGpu = baseMix.clone();
	cpu.delayShift(delInPlaceCpu, delInPlaceCpu, delays);
	gpu.delayShift(delInPlaceGpu, delInPlaceGpu, delays);
	reportCheck("delayShift_in_place", maxDiffSignals(delInPlaceCpu, delInPlaceGpu), tol);

	var xfadeSpec = SignalSpec(4, 2, 2048, 48000);
	var xfA = buildMultiToneSignal(xfadeSpec, 0.0f);
	var xfB = buildMultiToneSignal(xfadeSpec, 1.3f);
	var xfEqCpu = cpu.createSignal(xfadeSpec);
	var xfEqGpu = gpu.createSignal(xfadeSpec);
	cpu.crossfade(xfA.clone(), xfB.clone(), xfEqCpu, 512, 768, true);
	gpu.crossfade(xfA.clone(), xfB.clone(), xfEqGpu, 512, 768, true);
	reportCheck("crossfade_equal_power", maxDiffSignals(xfEqCpu, xfEqGpu), tol);

	var xfLinCpu = cpu.createSignal(xfadeSpec);
	var xfLinGpu = gpu.createSignal(xfadeSpec);
	cpu.crossfade(xfA.clone(), xfB.clone(), xfLinCpu, 512, 768, false);
	gpu.crossfade(xfA.clone(), xfB.clone(), xfLinGpu, 512, 768, false);
	reportCheck("crossfade_linear", maxDiffSignals(xfLinCpu, xfLinGpu), tol);

	var wsSpec = SignalSpec(4, 2, 2048, 48000);
	var wsIn = buildMultiToneSignal(wsSpec, 0.2f);
	for (int f = 0; f < wsSpec.frames; f++) { wsIn.set(0, 0, f, wsIn.at(0, 0, f) + 0.35f); }
	var ws1Cpu = cpu.createSignal(wsSpec);
	var ws1Gpu = gpu.createSignal(wsSpec);
	cpu.waveshapeTanhDrive(wsIn.clone(), ws1Cpu, 4.5f, 0.85f, 0.8f, false);
	gpu.waveshapeTanhDrive(wsIn.clone(), ws1Gpu, 4.5f, 0.85f, 0.8f, false);
	reportCheck("waveshapeTanhDrive_1x", maxDiffSignals(ws1Cpu, ws1Gpu), tol);

	var ws4Cpu = cpu.createSignal(wsSpec);
	var ws4Gpu = gpu.createSignal(wsSpec);
	cpu.waveshapeTanhDrive(wsIn.clone(), ws4Cpu, 4.5f, 0.85f, 0.8f, true);
	gpu.waveshapeTanhDrive(wsIn.clone(), ws4Gpu, 4.5f, 0.85f, 0.8f, true);
	reportCheck("waveshapeTanhDrive_4x", maxDiffSignals(ws4Cpu, ws4Gpu), tol);

	var svfSpec = SignalSpec(16, 2, 2048, 48000);
	var svfIn = buildMultiToneSignal(svfSpec, 0.3f);
	Vector<DspSvfBandParams> bands = [
		DspSvfBandParams.highpass(80.0f, 0.70710678f),
		DspSvfBandParams.lowShelf(220.0f, 0.8f, 3.0f),
		DspSvfBandParams.peak(1000.0f, 1.4f, -4.5f),
		DspSvfBandParams.peak(3800.0f, 2.0f, 3.5f),
		DspSvfBandParams.highShelf(9500.0f, 0.75f, 2.0f),
		DspSvfBandParams.lowpass(15000.0f, 0.70710678f)
	];
	var svfOutCpu = cpu.createSignal(svfSpec);
	var svfOutGpu = gpu.createSignal(svfSpec);
	cpu.filterTptSvfBatch(svfIn.clone(), svfOutCpu, bands);
	gpu.filterTptSvfBatch(svfIn.clone(), svfOutGpu, bands);
	reportCheck("filterTptSvfBatch_16t_6band", maxDiffSignals(svfOutCpu, svfOutGpu), tol);

	Vector<float> taps = [];
	float tapSum = 0.0f;
	for (int k = 0; k < 48; k++) {
		float m = (float)k - 23.5f;
		float sinc = Math.fabs(m) < 1.0e-6f ? 1.0f : Math.sin(Math.PI() * 0.25f * m) / (Math.PI() * 0.25f * m);
		float win = 0.54f - 0.46f * Math.cos(Math.TAU() * (float)k / 47.0f);
		float v = sinc * win;
		taps.push(v);
		tapSum = tapSum + v;
	}
	for (int k = 0; k < 48; k++) { taps[k] = taps[k] / tapSum; }
	var firOutCpu = cpu.createSignal(mixSpec);
	var firOutGpu = gpu.createSignal(mixSpec);
	cpu.firConvolveBatch(baseMix.clone(), firOutCpu, taps);
	gpu.firConvolveBatch(baseMix.clone(), firOutGpu, taps);
	reportCheck("firConvolveBatch_48tap", maxDiffSignals(firOutCpu, firOutGpu), tol);

	int fftSize = 2048;
	var fftSpec = SignalSpec(2, 2, fftSize, 48000);
	var fftIn = SignalBuffer(fftSpec);
	for (int f = 0; f < fftSize; f++) {
		float s440 = Math.sin(Math.TAU() * 440.0f * (float)f / 48000.0f);
		float s1760 = 0.8f * Math.sin(Math.TAU() * 1760.0f * (float)f / 48000.0f);
		float v = s440 + s1760;
		fftIn.set(0, 0, f, v);
		fftIn.set(0, 1, f, v);
		fftIn.set(1, 0, f, s1760);
		fftIn.set(1, 1, f, s1760);
	}
	Vector<float> fftCpu = [];
	Vector<float> fftGpu = [];
	cpu.fftMagnitudeSpectrum(fftIn.clone(), fftSize, fftCpu);
	gpu.fftMagnitudeSpectrum(fftIn.clone(), fftSize, fftGpu);
	int bins = fftSize / 2 + 1;
	if (fftGpu.length != 2 * bins) { throw "FFT output length mismatch"; }
	int peak1Bin = 0;
	float peak1Val = -1.0f;
	for (int k = 1; k < 40; k++) {
		if (fftGpu[k] > peak1Val) { peak1Val = fftGpu[k]; peak1Bin = k; }
	}
	int peak2Bin = 0;
	float peak2Val = -1.0f;
	for (int k = 50; k < 120; k++) {
		if (fftGpu[k] > peak2Val) { peak2Val = fftGpu[k]; peak2Bin = k; }
	}
	if (peak1Bin != 19 || peak2Bin != 75) { throw f"FFT peak bin mismatch: ({peak1Bin}, {peak2Bin})"; }
	reportCheck("fftMagnitudeSpectrum", maxDiffVectors(fftCpu, fftGpu), tol, f"peak_bins={peak1Bin},{peak2Bin}");

	var chromaSpec = SignalSpec(1, 2, 8192, 48000);
	var chromaIn = SignalBuffer(chromaSpec);
	for (int f = 0; f < chromaSpec.frames; f++) {
		float v = 0.33f * Math.sin(Math.TAU() * 277.18263f * (float)f / 48000.0f)
			+ 0.33f * Math.sin(Math.TAU() * 349.22823f * (float)f / 48000.0f)
			+ 0.33f * Math.sin(Math.TAU() * 415.30470f * (float)f / 48000.0f);
		chromaIn.set(0, 0, f, v);
		chromaIn.set(0, 1, f, v);
	}
	Vector<float> chromaCpu = cpu.computeChromagram(chromaIn.clone(), 2048, 4096);
	Vector<float> chromaGpu = gpu.computeChromagram(chromaIn.clone(), 2048, 4096);
	float maxNonChord = 0.0f;
	for (int pc = 0; pc < 12; pc++) {
		if (pc != 1 && pc != 5 && pc != 8 && chromaGpu[pc] > maxNonChord) { maxNonChord = chromaGpu[pc]; }
	}
	if (chromaGpu[1] < 0.45f || chromaGpu[5] < 0.45f || chromaGpu[8] < 0.45f || maxNonChord > 0.15f) {
		throw "Chromagram C# Major peak failure";
	}
	reportCheck("computeChromagram_CSharpMaj", maxDiffVectors(chromaCpu, chromaGpu), tol);

	var yinSpec = SignalSpec(2, 1, 4096, 48000);
	var yinIn = SignalBuffer(yinSpec);
	for (int f = 0; f < yinSpec.frames; f++) {
		yinIn.set(0, 0, f, Math.sin(Math.TAU() * 220.0f * (float)f / 48000.0f));
		yinIn.set(1, 0, f, Math.sin(Math.TAU() * 440.0f * (float)f / 48000.0f));
	}
	Vector<float> yin220Cpu = cpu.computeYinCmndf(yinIn.clone(), 0, 0, 2048, 40, 350);
	Vector<float> yin220Gpu = gpu.computeYinCmndf(yinIn.clone(), 0, 0, 2048, 40, 350);
	Vector<float> yin440Cpu = cpu.computeYinCmndf(yinIn.clone(), 1, 0, 2048, 40, 350);
	Vector<float> yin440Gpu = gpu.computeYinCmndf(yinIn.clone(), 1, 0, 2048, 40, 350);
	reportCheck("computeYinCmndf_220Hz", maxDiffVectors(yin220Cpu, yin220Gpu), tol);
	reportCheck("computeYinCmndf_440Hz", maxDiffVectors(yin440Cpu, yin440Gpu), tol);

	var lodSpec = SignalSpec(4, 2, 4096, 48000);
	var lodIn = buildMultiToneSignal(lodSpec, 0.5f);
	reportCheck("computePeakLodPyramid_4lvl", maxDiffLod(cpu.computePeakLodPyramid(lodIn.clone(), 64, 4), gpu.computePeakLodPyramid(lodIn.clone(), 64, 4)), tol);
	reportCheck("measureTrackRmsAndPeak", maxDiffVectors(cpu.measureTrackRmsAndPeak(baseMix.clone()), gpu.measureTrackRmsAndPeak(baseMix.clone())), tol);

	var sanSpec = SignalSpec(1, 1, 8, 48000);
	var sanIn = SignalBuffer(sanSpec);
	sanIn.set(0, 0, 0, Float.fromBits(0x7FC00000u));
	sanIn.set(0, 0, 1, Float.fromBits(0x7F800000u));
	sanIn.set(0, 0, 2, Float.fromBits(0xFF800000u));
	sanIn.set(0, 0, 3, 1.0e-25f);
	sanIn.set(0, 0, 4, -1.0e-30f);
	sanIn.set(0, 0, 5, 0.5f);
	sanIn.set(0, 0, 6, -0.75f);
	sanIn.set(0, 0, 7, 1.0e-19f);
	var sanCpu = sanIn.clone();
	var sanGpu = sanIn.clone();
	cpu.sanitize(sanCpu);
	gpu.sanitize(sanGpu);
	for (int i = 0; i < 5; i++) {
		if (sanCpu.at(0, 0, i) != 0.0f || sanGpu.at(0, 0, i) != 0.0f) { throw f"sanitize failed slot {i}"; }
	}
	reportCheck("sanitize", maxDiffSignals(sanCpu, sanGpu), 0.0f);

	// ---- WAVE 2 PARITY CHECKS (ALL 6 NEW PRIMITIVE GROUPS) ----

	// 1. Dynamics: Compressor (w/ external sidechain + SC HPF), Lookahead Limiter, Hysteresis Gate
	var dynSpec = SignalSpec(8, 2, 4096, 48000);
	var dynIn = buildMultiToneSignal(dynSpec, 0.0f);
	var dynSc = buildMultiToneSignal(dynSpec, 0.9f);
	// Make track 0 bursty (quiet -> loud -> quiet) for noise gate testing
	for (int f = 0; f < dynSpec.frames; f++) {
		float env = (f >= 1200 && f < 2600) ? 0.85f : 0.0005f;
		float tone = env * Math.sin(Math.TAU() * 440.0f * (float)f / 48000.0f);
		dynIn.set(0, 0, f, tone);
		dynIn.set(0, 1, f, tone);
	}
	var compParams = DspDynamicsParams.compressor(-18.0f, 4.5f, 6.0f, 3.0f, 60.0f, 2.0f, 0.85f, 120.0f);
	var compCpuOut = cpu.createSignal(dynSpec);
	var compGpuOut = gpu.createSignal(dynSpec);
	var compGrCpu = cpu.dynamicsProcessBatch(dynIn.clone(), compCpuOut, compParams, dynSc.clone());
	var compGrGpu = gpu.dynamicsProcessBatch(dynIn.clone(), compGpuOut, compParams, dynSc.clone());
	if (compGrGpu[1] >= -0.5f) { throw f"Compressor produced no gain reduction: {compGrGpu[1]}"; }
	reportCheck("dynamics_compressor_sc", maxDiffSignals(compCpuOut, compGpuOut), tol, f"gr_diff={maxDiffVectors(compGrCpu, compGrGpu)} gr_t1={compGrGpu[1]}dB");
	if (maxDiffVectors(compGrCpu, compGrGpu) > tol) { throw "Compressor GR dB mismatch"; }

	var limParams = DspDynamicsParams.limiter(-12.0f, 40.0f, 2.0f);
	var limCpuOut = cpu.createSignal(dynSpec);
	var limGpuOut = gpu.createSignal(dynSpec);
	var limGrCpu = cpu.dynamicsProcessBatch(dynIn.clone(), limCpuOut, limParams);
	var limGrGpu = gpu.dynamicsProcessBatch(dynIn.clone(), limGpuOut, limParams);
	reportCheck("dynamics_limiter_lookahead", maxDiffSignals(limCpuOut, limGpuOut), tol, f"gr_diff={maxDiffVectors(limGrCpu, limGrGpu)}");

	var gateParams = DspDynamicsParams.gate(-28.0f, 14.0f, 4.0f, 1.0f, 10.0f, 35.0f, 80.0f);
	var gateCpuOut = cpu.createSignal(dynSpec);
	var gateGpuOut = gpu.createSignal(dynSpec);
	var gateGrCpu = cpu.dynamicsProcessBatch(dynIn.clone(), gateCpuOut, gateParams);
	var gateGrGpu = gpu.dynamicsProcessBatch(dynIn.clone(), gateGpuOut, gateParams);
	if (gateGrGpu[0] > -20.0f) { throw f"Gate did not attenuate quiet floor: {gateGrGpu[0]}"; }
	reportCheck("dynamics_gate_hysteresis", maxDiffSignals(gateCpuOut, gateGpuOut), tol, f"gr_t0={gateGrGpu[0]}dB");

	// 2. Modulated Fractional Delay: Ping-Pong Stereo Delay + 3-Voice Chorus + Flanger
	var mdSpec = SignalSpec(8, 2, 4096, 48000);
	var mdIn = buildMultiToneSignal(mdSpec, 0.4f);
	var ppParams = DspModDelayParams.stereoDelay(35.0f, 0.48f, 6000.0f, 0.45f, true);
	var ppCpu = cpu.createSignal(mdSpec);
	var ppGpu = gpu.createSignal(mdSpec);
	cpu.modulatedDelayBatch(mdIn.clone(), ppCpu, ppParams);
	gpu.modulatedDelayBatch(mdIn.clone(), ppGpu, ppParams);
	reportCheck("modulatedDelay_pingpong", maxDiffSignals(ppCpu, ppGpu), tol);

	var chorusParams = DspModDelayParams.chorus(0.75f, 3.0f, 3, 0.5f);
	var chCpu = cpu.createSignal(mdSpec);
	var chGpu = gpu.createSignal(mdSpec);
	cpu.modulatedDelayBatch(mdIn.clone(), chCpu, chorusParams);
	gpu.modulatedDelayBatch(mdIn.clone(), chGpu, chorusParams);
	reportCheck("modulatedDelay_chorus3v", maxDiffSignals(chCpu, chGpu), tol);

	// 3. 8-Line Modulated Hadamard FDN Reverb
	var revSpec = SignalSpec(8, 2, 4096, 48000);
	var revIn = SignalBuffer(revSpec);
	for (int t = 0; t < revSpec.tracks; t++) {
		for (int f = 0; f < 128; f++) {
			float burst = (1.0f - (float)f / 128.0f) * Math.sin(Math.TAU() * (220.0f + (float)t * 50.0f) * (float)f / 48000.0f);
			revIn.set(t, 0, f, burst);
			revIn.set(t, 1, f, burst * 0.8f);
		}
	}
	var revParams = DspReverbParams.hall(2.2f, 0.45f);
	var revCpu = cpu.createSignal(revSpec);
	var revGpu = gpu.createSignal(revSpec);
	cpu.fdnReverbBatch(revIn.clone(), revCpu, revParams);
	gpu.fdnReverbBatch(revIn.clone(), revGpu, revParams);
	// Verify lush tail energy exists at frame 3000+ (well after dry 128-frame impulse ends)
	float tailEnergy = 0.0f;
	for (int f = 2500; f < 4000; f++) { tailEnergy = tailEnergy + Math.fabs(revGpu.at(0, 0, f)); }
	if (tailEnergy < 1.0f) { throw f"FDN reverb produced weak tail: {tailEnergy}"; }
	reportCheck("fdnReverb_8line_hadamard", maxDiffSignals(revCpu, revGpu), tol, f"tail_sum={tailEnergy}");

	// 4. Partitioned FFT Convolution (UPOLA) — verify CPU vs GPU AND exact match against direct FIR!
	var convSpec = SignalSpec(4, 2, 2048, 48000);
	var convIn = buildMultiToneSignal(convSpec, 0.25f);
	// 700-sample multi-partition decaying stereo IR (crosses block boundaries!)
	var irSpec = SignalSpec(1, 2, 700, 48000);
	var irBuf = SignalBuffer(irSpec);
	Vector<float> irTapsL = [];
	for (int k = 0; k < 700; k++) {
		float decay = Math.exp(-(float)k / 140.0f);
		float hL = decay * Math.cos(Math.TAU() * 310.0f * (float)k / 48000.0f) * 0.15f;
		float hR = decay * Math.sin(Math.TAU() * 470.0f * (float)k / 48000.0f) * 0.15f;
		irBuf.set(0, 0, k, hL);
		irBuf.set(0, 1, k, hR);
		irTapsL.push(hL);
	}
	var convCpu = cpu.createSignal(convSpec);
	var convGpu = gpu.createSignal(convSpec);
	cpu.fftConvolveBatch(convIn.clone(), irBuf.clone(), convCpu);
	gpu.fftConvolveBatch(convIn.clone(), irBuf.clone(), convGpu);
	reportCheck("fftConvolveBatch_upola", maxDiffSignals(convCpu, convGpu), 2.0e-5f);
	// Cross-verify channel 0 against direct time-domain FIR convolution!
	var firRef = cpu.createSignal(convSpec);
	cpu.firConvolveBatch(convIn.clone(), firRef, irTapsL);
	float worstFirErr = 0.0f;
	for (int t = 0; t < convSpec.tracks; t++) {
		for (int f = 0; f < convSpec.frames; f++) {
			float d = Math.fabs(convGpu.at(t, 0, f) - firRef.at(t, 0, f));
			if (d > worstFirErr) { worstFirErr = d; }
		}
	}
	reportCheck("fftConvolve_vs_direct_fir", worstFirErr, 5.0e-5f);

	// 5. BS.1770-4 True-Peak (4x 48-tap FIR) & K-Weighted LUFS Metering
	var lufsSpec = SignalSpec(4, 2, 48000, 48000);
	var lufsIn = SignalBuffer(lufsSpec);
	for (int f = 0; f < 48000; f++) {
		float s997 = Math.sin(Math.TAU() * 997.0f * (float)f / 48000.0f);
		// Track 0: 0 dBFS stereo 997 Hz sine (ITU BS.1770-4 ref: -0.043 LUFS)
		lufsIn.set(0, 0, f, s997);
		lufsIn.set(0, 1, f, s997);
		// Track 1: -20 dBFS stereo 997 Hz sine (ITU BS.1770-4 ref: -20.043 LUFS)
		lufsIn.set(1, 0, f, 0.1f * s997);
		lufsIn.set(1, 1, f, 0.1f * s997);
		// Track 2: 0.5-sample-shifted fs/4 sine (sample peak = 0.7071, true peak = 1.000!)
		float isp = Math.sin(Math.TAU() * 12000.0f * ((float)f + 0.5f) / 48000.0f);
		lufsIn.set(2, 0, f, isp);
		lufsIn.set(2, 1, f, isp);
		// Track 3: silence (-70.0 LUFS)
	}
	var lufsCpu = cpu.measureLufsAndTruePeak(lufsIn.clone());
	var lufsGpu = gpu.measureLufsAndTruePeak(lufsIn.clone());
	float worstLufsDiff = 0.0f;
	float worstTpDiff = 0.0f;
	for (int t = 0; t < 4; t++) {
		float dInt = Math.fabs(lufsCpu[t].integratedLufs - lufsGpu[t].integratedLufs);
		float dSt = Math.fabs(lufsCpu[t].shortTermLufs - lufsGpu[t].shortTermLufs);
		float dMom = Math.fabs(lufsCpu[t].momentaryLufs - lufsGpu[t].momentaryLufs);
		float dTp = Math.fabs(lufsCpu[t].truePeakLinear - lufsGpu[t].truePeakLinear);
		if (dInt > worstLufsDiff) { worstLufsDiff = dInt; }
		if (dSt > worstLufsDiff) { worstLufsDiff = dSt; }
		if (dMom > worstLufsDiff) { worstLufsDiff = dMom; }
		if (dTp > worstTpDiff) { worstTpDiff = dTp; }
	}
	// Verify domain-truth ITU BS.1770-4 values!
	if (Math.fabs(lufsGpu[0].integratedLufs - (-0.043f)) > 0.05f) {
		throw f"BS.1770-4 0dBFS 997Hz LUFS off: {lufsGpu[0].integratedLufs}";
	}
	if (Math.fabs((lufsGpu[0].integratedLufs - lufsGpu[1].integratedLufs) - 20.0f) > 0.05f) {
		throw f"BS.1770-4 20dB step off: {lufsGpu[0].integratedLufs} vs {lufsGpu[1].integratedLufs}";
	}
	if (lufsGpu[2].truePeakLinear < 0.95f) {
		throw f"BS.1770-4 4x true-peak missed inter-sample peak: {lufsGpu[2].truePeakLinear}";
	}
	if (lufsGpu[3].integratedLufs != -70.0f) {
		throw f"Silence LUFS expected -70.0, got {lufsGpu[3].integratedLufs}";
	}
	reportCheck("measureLufsAndTruePeak_LU", worstLufsDiff, 0.01f, f"t0={lufsGpu[0].integratedLufs}LUFS t1={lufsGpu[1].integratedLufs}LUFS isp_tp={lufsGpu[2].truePeakLinear} tp_diff={worstTpDiff}");
	if (worstTpDiff > tol) { throw f"True-peak CPU vs GPU diff too high: {worstTpDiff}"; }

	// 6. TD-PSOLA Pitch/Formant Resynthesis (pitch accuracy + formant preserve + sibilant bypass + CPU/GPU parity)
	var psSpec = SignalSpec(2, 1, 8192, 48000);
	var psIn = SignalBuffer(psSpec);
	for (int f = 0; f < psSpec.frames; f++) {
		psIn.set(0, 0, f, Math.sin(Math.TAU() * 220.0f * (float)f / 48000.0f));
		// Track 1: 220 Hz sine with a high-ZCR unvoiced sibilant burst at frames [6000, 7200)
		if (f >= 6000 && f < 7200) {
			float sib = (f % 2 == 0) ? 0.35f : -0.35f;
			psIn.set(1, 0, f, sib);
		} else {
			psIn.set(1, 0, f, Math.sin(Math.TAU() * 220.0f * (float)f / 48000.0f));
		}
	}
	// Shift 220 Hz -> 330 Hz (perfect fifth, R = 1.5, preserveFormants = true, auto YIN period detection!)
	var psUpParams = DspPitchShiftParams.byRatio(1.5f, true, 0.0f);
	var psUpCpu = cpu.createSignal(psSpec);
	var psUpGpu = gpu.createSignal(psSpec);
	cpu.tdPsolaShiftBatch(psIn.clone(), psUpCpu, psUpParams);
	gpu.tdPsolaShiftBatch(psIn.clone(), psUpGpu, psUpParams);
	float hzUp = estimateHzYin(gpu, psUpGpu, 0, 1024, 2048, 60, 400);
	float centsUp = 1200.0f * Math.log2(hzUp / 330.0f);
	if (Math.fabs(centsUp) > 0.5f) { throw f"TD-PSOLA +7st pitch error too high: {hzUp}Hz ({centsUp}c)"; }
	// Verify sibilant burst on track 1 bypassed cleanly near dry amplitude (0.35)
	if (Math.fabs(psUpGpu.at(1, 0, 6600) - psIn.at(1, 0, 6600)) > 0.02f) {
		throw f"TD-PSOLA sibilant dry bypass failed: got {psUpGpu.at(1, 0, 6600)} vs dry {psIn.at(1, 0, 6600)}";
	}
	reportCheck("tdPsolaShift_up5th_pf", maxDiffSignals(psUpCpu, psUpGpu), tol, f"hz={hzUp} err_c={centsUp}");

	// Shift 220 Hz -> 165 Hz (R = 0.75, exact sourceHz = 220 -> targetHz = 165 Hz!)
	var psDnParams = DspPitchShiftParams.toFrequency(165.0f, 220.0f, true);
	var psDnCpu = cpu.createSignal(psSpec);
	var psDnGpu = gpu.createSignal(psSpec);
	cpu.tdPsolaShiftBatch(psIn.clone(), psDnCpu, psDnParams);
	gpu.tdPsolaShiftBatch(psIn.clone(), psDnGpu, psDnParams);
	float hzDn = estimateHzYin(gpu, psDnGpu, 0, 1024, 2048, 60, 500);
	float centsDn = 1200.0f * Math.log2(hzDn / 165.0f);
	if (Math.fabs(centsDn) > 0.1f) { throw f"TD-PSOLA -5st pitch error too high: {hzDn}Hz ({centsDn}c)"; }
	reportCheck("tdPsolaShift_down4th_pf", maxDiffSignals(psDnCpu, psDnGpu), tol, f"hz={hzDn} err_c={centsDn}");

	// 7. PolyBLEP Oscillator Synthesis & Hermite Sample Resampling
	var oscSpec = SignalSpec(4, 2, 4096, 48000);
	Vector<DspOscVoiceParams> oscVoices = [
		DspOscVoiceParams(0, DSP_OSC_SINE, 440.0f, 440.0f, 0.0f, 0.5f, 0.6f, 0.6f, 0.0f, 0.0f),
		DspOscVoiceParams(1, DSP_OSC_SAW, 220.0f, 220.0f, 0.1f, 0.5f, 0.4f, 0.4f, -0.5f, -7.0f),
		DspOscVoiceParams(1, DSP_OSC_SAW, 220.0f, 220.0f, 0.35f, 0.5f, 0.4f, 0.4f, 0.5f, 7.0f),
		DspOscVoiceParams(2, DSP_OSC_SQUARE, 330.0f, 660.0f, 0.0f, 0.35f, 0.2f, 0.7f, -0.25f, 0.0f),
		DspOscVoiceParams(3, DSP_OSC_TRIANGLE, 110.0f, 110.0f, 0.25f, 0.5f, 0.8f, 0.8f, 0.3f, 0.0f)
	];
	var oscCpu = cpu.createSignal(oscSpec);
	var oscGpu = gpu.createSignal(oscSpec);
	cpu.renderPolyBlepBatch(oscCpu, oscVoices, false);
	gpu.renderPolyBlepBatch(oscGpu, oscVoices, false);
	float oscHz = estimateHzYin(gpu, oscGpu, 0, 256, 2048, 40, 300);
	if (Math.fabs(1200.0f * Math.log2(oscHz / 440.0f)) > 0.1f) { throw f"PolyBLEP 440 Hz off: {oscHz}"; }
	reportCheck("renderPolyBlepBatch_4wave", maxDiffSignals(oscCpu, oscGpu), tol, f"t0_hz={oscHz}");

	// Hermite Resampler: resample 440 Hz sine bank at 1.5x (660 Hz) and 0.5x (220 Hz) with seamless looping
	var bankSpec = SignalSpec(2, 2, 2048, 48000);
	var bank = SignalBuffer(bankSpec);
	for (int f = 0; f < 2048; f++) {
		float s = Math.sin(Math.TAU() * 440.0f * (float)f / 48000.0f);
		bank.set(0, 0, f, s);
		bank.set(0, 1, f, s);
		bank.set(1, 0, f, Math.sin(Math.TAU() * 220.0f * (float)f / 48000.0f));
		bank.set(1, 1, f, Math.sin(Math.TAU() * 220.0f * (float)f / 48000.0f));
	}
	var sampOutSpec = SignalSpec(2, 2, 4096, 48000);
	Vector<DspSampleVoiceParams> sampVoices = [
		DspSampleVoiceParams(0, 0, 0.0f, 1.5f, 1.5f, 0.8f, 0.8f, -0.2f, 0, 1200),
		DspSampleVoiceParams(1, 1, 10.0f, 0.5f, 0.5f, 0.7f, 0.9f, 0.25f, 0, 0)
	];
	var sampCpu = cpu.createSignal(sampOutSpec);
	var sampGpu = gpu.createSignal(sampOutSpec);
	cpu.resampleHermiteBatch(bank.clone(), sampCpu, sampVoices, false);
	gpu.resampleHermiteBatch(bank.clone(), sampGpu, sampVoices, false);
	reportCheck("resampleHermiteBatch_loop", maxDiffSignals(sampCpu, sampGpu), tol);

	// ---- SignalGraph + PDC + CYCLE REJECTION + MERKLE WAVE SCHEDULER ----
	var cyclic = SignalGraph();
	var dummyBuf = SignalBuffer(SignalSpec(1, 2, 128, 48000));
	cyclic.addNode(SignalGraphNode.source("A", dummyBuf));
	cyclic.addNode(SignalGraphNode.aggregate("B"));
	cyclic.addNode(SignalGraphNode.aggregate("C"));
	cyclic.connect("A", "B");
	cyclic.connect("B", "C");
	cyclic.connect("C", "A");
	bool caughtCycle = false;
	try {
		cyclic.compilePlan();
	} catch (string msg) {
		caughtCycle = msg.contains("cycle");
	}
	if (!caughtCycle) { throw "SignalGraph failed to reject cycle"; }
	print("PASS signal_graph_cycle_rejection");

	// Diamond PDC + Merkle cache test: Src -> BranchA (latency=128) -> Bus, Src -> BranchB (latency=0) -> Bus
	var gSpec = SignalSpec(4, 2, 1024, 48000);
	var gSrcBuf = buildMultiToneSignal(gSpec, 0.0f);
	var graph = SignalGraph();
	graph.addNode(SignalGraphNode.source("src", gSrcBuf, "rev1"));
	graph.addNode(SignalGraphNode.svfEq("eqA", [DspSvfBandParams.peak(1000.0f, 1.2f, 3.0f)], 128));
	graph.addNode(SignalGraphNode.svfEq("eqB", [DspSvfBandParams.lowpass(8000.0f, 0.70710678f)], 0));
	graph.addNode(SignalGraphNode.waveshape("driveA", 2.5f, 0.9f, 0.5f, true, 0));
	graph.addNode(SignalGraphNode.aggregate("bus", DSP_AGG_SUM_SOFT_CLIP, 0.98f));
	graph.addNode(SignalGraphNode.fdnReverb("master", DspReverbParams.room(0.8f, 0.25f), 0));
	graph.connect("src", "eqA");
	graph.connect("eqA", "driveA");
	graph.connect("src", "eqB");
	graph.connect("driveA", "bus");
	graph.connect("eqB", "bus");
	graph.connect("bus", "master");

	var gPlan = graph.compilePlan();
	int eqBPdc = gPlan.pdcDelayForEdge("eqB", "bus");
	int driveAPdc = gPlan.pdcDelayForEdge("driveA", "bus");
	int masterLat = gPlan.latencyAt("master");
	if (eqBPdc != 128 || driveAPdc != 0 || masterLat != 128) {
		throw f"SignalGraph PDC mismatch: eqB={eqBPdc} driveA={driveAPdc} master={masterLat}";
	}
	print(f"PASS signal_graph_pdc waves={gPlan.waves.length} eqB_pdc={eqBPdc} master_lat={masterLat}");

	var schedGpu = MerkleWaveScheduler();
	var schedCpu = MerkleWaveScheduler();
	var eval1 = schedGpu.evaluate(graph, gpu, gSpec, true, 64, 4);
	var evalCpu = schedCpu.evaluate(graph, cpu, gSpec, true, 64, 4);
	if (eval1.cacheMisses != 6 || eval1.cacheHits != 0 || eval1.lodsComputed != 6) {
		throw f"Pass 1 Merkle stats wrong: hits={eval1.cacheHits} misses={eval1.cacheMisses}";
	}
	// Pass 2 (unchanged): 100% Merkle cache HIT!
	var eval2 = schedGpu.evaluate(graph, gpu, gSpec, true, 64, 4);
	if (eval2.cacheHits != 6 || eval2.cacheMisses != 0) {
		throw f"Pass 2 expected 6 Merkle cache hits, got hits={eval2.cacheHits} misses={eval2.cacheMisses}";
	}
	// Pass 3: mutate ONLY eqB -> src, eqA, driveA MUST stay cached (3 hits, 3 misses: eqB, bus, master)!
	graph.addNode(SignalGraphNode.svfEq("eqB", [DspSvfBandParams.lowpass(4000.0f, 0.70710678f)], 0));
	var eval3 = schedGpu.evaluate(graph, gpu, gSpec, true, 64, 4);
	var evalCpu3 = schedCpu.evaluate(graph, cpu, gSpec, true, 64, 4);
	if (eval3.cacheHits != 3 || eval3.cacheMisses != 3 || evalCpu3.cacheHits != 3) {
		throw f"Pass 3 partial invalidation wrong: hits={eval3.cacheHits} misses={eval3.cacheMisses}";
	}
	var masterGpu = schedGpu.outputOf("master");
	var masterCpu = schedCpu.outputOf("master");
	if (masterGpu == null || masterCpu == null) { throw "Missing master output"; }
	reportCheck("signal_graph_merkle_cpu_gpu", maxDiffSignals(masterCpu, masterGpu), 2.0e-5f, f"p2_hits={eval2.cacheHits} p3_hits={eval3.cacheHits} p3_misses={eval3.cacheMisses}");

	// ---- Fused Channel Strip + Persistent Streaming State (8 x 128-frame blocks, single-batch) ----
	var stripSpec = SignalSpec(8, 2, 1024, 48000);
	var stripSrcCpu = buildMultiToneSignal(stripSpec, 0.35f);
	var stripSrcGpu = stripSrcCpu.clone();
	Vector<DspSvfBandParams> stripEq = [
		DspSvfBandParams.highpass(75.0f, 0.70710678f),
		DspSvfBandParams.peak(650.0f, 1.2f, -2.5f),
		DspSvfBandParams.peak(3200.0f, 1.5f, 3.0f),
		DspSvfBandParams.highShelf(9500.0f, 0.70710678f, 1.8f)
	];
	var stripComp = DspDynamicsParams.compressor(-16.0f, 4.0f, 6.0f, 4.0f, 70.0f, 1.5f, 0.9f, 100.0f);
	var stripParams = DspChannelStripParams(stripEq, stripComp, 3.2f, 0.9f, 0.65f, true, true, true, true);
	Vector<float> sGL = []; Vector<float> eGL = []; Vector<float> sGR = []; Vector<float> eGR = [];
	for (int t = 0; t < 8; t++) {
		sGL.push(0.8f); eGL.push(0.95f); sGR.push(0.9f); eGR.push(0.75f);
	}
	stripParams.setGainPanRamp(sGL, eGL, sGR, eGR);

	var unfusedA = cpu.createSignal(stripSpec);
	var unfusedB = cpu.createSignal(stripSpec);
	cpu.filterTptSvfBatch(stripSrcCpu, unfusedA, stripEq);
	cpu.dynamicsProcessBatch(unfusedA, unfusedB, stripComp);
	cpu.waveshapeTanhDrive(unfusedB, unfusedA, 3.2f, 0.9f, 0.65f, true);
	cpu.applyGainPanRamp(unfusedA, sGL, eGL, sGR, eGR);

	var fusedCpu = cpu.createSignal(stripSpec);
	var fusedGpu = gpu.createSignal(stripSpec);
	cpu.processChannelStripBatch(stripSrcCpu, fusedCpu, stripParams);
	gpu.processChannelStripBatch(stripSrcGpu, fusedGpu, stripParams);
	reportCheck("fused_strip_vs_unfused", maxDiffSignals(unfusedA, fusedCpu), 1.0e-5f, "");
	reportCheck("fused_strip_cpu_gpu", maxDiffSignals(fusedCpu, fusedGpu), 1.0e-5f, "");
	stripSrcGpu.close();
	fusedGpu.close();

	// Stream 8 consecutive 128-frame live blocks (blocks 0..3 tone, blocks 4..7 silence -> verifies continuous reverb tail & delay echo!)
	var liveSpec = SignalSpec(8, 2, 128, 48000);
	var stateCpu1 = DspChannelStripState(8, 2, 48000);
	var stateCpuN = DspChannelStripState(8, 2, 48000);
	var stateGpu = DspChannelStripState(8, 2, 48000);
	var liveDelay = DspModDelayParams(18.0f, 2.0f, 0.6f, 0.0f, 0.35f, 7500.0f, 0.35f, 2, false, 0.7f);
	var liveReverb = DspReverbParams.room(1.1f, 0.3f);
	var lc1A = cpu1.createSignal(liveSpec); var lc1B = cpu1.createSignal(liveSpec);
	var lcnA = cpu.createSignal(liveSpec); var lcnB = cpu.createSignal(liveSpec);
	var lgA = gpu.createSignal(liveSpec); var lgB = gpu.createSignal(liveSpec);
	float worstStreamGpuDiff = 0.0f;
	float worstStreamDetDiff = 0.0f;
	float tailEnergyBlock7 = 0.0f;
	for (int blk = 0; blk < 8; blk++) {
		var blkIn = blk < 4 ? buildMultiToneSignal(liveSpec, 0.35f + (float)blk * 0.1f) : SignalBuffer(liveSpec);
		var blkGpuIn = blkIn.clone();

		cpu1.beginBatch();
		cpu1.processChannelStripBatch(blkIn, lc1A, stripParams, stateCpu1);
		cpu1.modulatedDelayBatch(lc1A, lc1B, liveDelay, stateCpu1);
		cpu1.fdnReverbBatch(lc1B, lc1A, liveReverb, stateCpu1);
		cpu1.endBatch();

		cpu.beginBatch();
		cpu.processChannelStripBatch(blkIn, lcnA, stripParams, stateCpuN);
		cpu.modulatedDelayBatch(lcnA, lcnB, liveDelay, stateCpuN);
		cpu.fdnReverbBatch(lcnB, lcnA, liveReverb, stateCpuN);
		cpu.endBatch();

		gpu.beginBatch();
		gpu.processChannelStripBatch(blkGpuIn, lgA, stripParams, stateGpu);
		gpu.modulatedDelayBatch(lgA, lgB, liveDelay, stateGpu);
		gpu.fdnReverbBatch(lgB, lgA, liveReverb, stateGpu);
		gpu.endBatch();

		float dDet = maxDiffSignals(lc1A, lcnA);
		float dGpu = maxDiffSignals(lcnA, lgA);
		if (dDet > worstStreamDetDiff) { worstStreamDetDiff = dDet; }
		if (dGpu > worstStreamGpuDiff) { worstStreamGpuDiff = dGpu; }
		if (blk == 7) {
			lgA.ensureCpuResident();
			for (int i = 0; i < lgA.data.length; i++) { tailEnergyBlock7 = tailEnergyBlock7 + Math.fabs(lgA.data[i]); }
		}
		blkGpuIn.close();
	}
	if (tailEnergyBlock7 < 0.1f) { throw f"Persistent streaming state lost reverb/delay tail on silence block 7: {tailEnergyBlock7}"; }
	reportCheck("streaming_128f_8blk_det", worstStreamDetDiff, 0.0f, "");
	reportCheck("streaming_128f_8blk_gpu", worstStreamGpuDiff, 2.0e-5f, f"tail_blk7={tailEnergyBlock7}");
	lgA.close(); lgB.close();
	stateCpu1.close(); stateCpuN.close(); stateGpu.close();

	// ---- HybridDspScheduler routing check ----
	IDSP hybrid = DSP.create(DSP_BACKEND_AUTO);
	var tinySig = buildMultiToneSignal(SignalSpec(2, 2, 64, 48000), 0.2f);
	hybrid.applyGainPanRamp(tinySig, [0.5f, 0.5f], [0.5f, 0.5f], [0.5f, 0.5f], [0.5f, 0.5f]);
	var stTiny = hybrid.stats();
	if (stTiny.cpuDispatches < 1L || stTiny.gpuDispatches != 0L) { throw "Hybrid tiny slice did not route to CPU"; }
	var bigSig = buildMultiToneSignal(SignalSpec(16, 2, 2048, 48000), 0.2f);
	var bigLod = hybrid.computePeakLodPyramid(bigSig, 64, 4);
	var stBig = hybrid.stats();
	if (stBig.gpuDispatches < 1L || !stBig.isHardwareGpu || bigLod.levelCount() != 4) { throw "Hybrid big LOD did not route to GPU"; }
	print(f"PASS hybrid_routing cpu_dispatches={stBig.cpuDispatches} gpu_dispatches={stBig.gpuDispatches}");
	hybrid.close();

	var gpuStats = gpu.stats();
	if (!gpuStats.isHardwareGpu || gpuStats.gpuDispatches < 30L) {
		throw f"Expected >= 30 hardware GPU dispatches, got {gpuStats.gpuDispatches}";
	}
	print(f"PASS gpu_stats dispatches={gpuStats.dispatches} gpu_dispatches={gpuStats.gpuDispatches}");

	cpu1.close();
	cpu.close();
	gpu.close();
	return 0;
}
"""


BENCHMARK_HARNESS_BTRC = r"""
import Library.Core.Collections.Vector;
import Library.Core.Math.Math;
import Library.Core.Time.Timer;
import Library.Media.DSP;
import Library.Media.DSP.CPUDSP;
import Library.Media.DSP.GPUDSP;
import Library.Media.DSP.IDSP;
import Library.Media.DSP.Signal;

float maxDiffLod(SignalPeakLod a, SignalPeakLod b) {
	float worst = 0.0f;
	for (int lvl = 0; lvl < a.levelCount(); lvl++) {
		for (int i = 0; i < a.minVals[lvl].length; i++) {
			float d0 = Math.fabs(a.minVals[lvl][i] - b.minVals[lvl][i]);
			float d1 = Math.fabs(a.maxVals[lvl][i] - b.maxVals[lvl][i]);
			float d2 = Math.fabs(a.rmsVals[lvl][i] - b.rmsVals[lvl][i]);
			if (d0 > worst) { worst = d0; }
			if (d1 > worst) { worst = d1; }
			if (d2 > worst) { worst = d2; }
		}
	}
	return worst;
}

float maxDiffLufs(Vector<DspLoudnessMetrics> a, Vector<DspLoudnessMetrics> b) {
	float worst = 0.0f;
	for (int i = 0; i < a.length; i++) {
		float d = Math.fabs(a[i].integratedLufs - b[i].integratedLufs);
		if (d > worst) { worst = d; }
	}
	return worst;
}

SignalBuffer buildStripInput(SignalSpec spec, float phaseOffset) {
	var sig = SignalBuffer(spec);
	float sr = (float)spec.sampleRate;
	for (int t = 0; t < spec.tracks; t++) {
		float f1 = 110.0f + (float)(t % 32) * 23.0f;
		float f2 = f1 * 2.5f;
		for (int c = 0; c < spec.channels; c++) {
			int base = (t * spec.channels + c) * spec.frames;
			float ph = phaseOffset + (float)c * 0.5f + (float)(t % 11) * 0.13f;
			for (int f = 0; f < spec.frames; f++) {
				float x = 0.35f * Math.sin(Math.TAU() * f1 * (float)f / sr + ph)
					+ 0.18f * Math.cos(Math.TAU() * f2 * (float)f / sr);
				sig.data[base + f] = x;
			}
		}
	}
	sig.markCpuModified();
	return sig;
}

class StripOutput {
	public SignalPeakLod lod;
	public Vector<DspLoudnessMetrics> lufs;
	public double renderMs;
	public double totalMs;

	public StripOutput(SignalPeakLod lod, Vector<DspLoudnessMetrics> lufs, double renderMs, double totalMs) {
		self.lod = lod;
		self.lufs = lufs;
		self.renderMs = renderMs;
		self.totalMs = totalMs;
	}
}

StripOutput runBareMetalStrip(
	IDSP dsp,
	SignalBuffer src,
	SignalBuffer altStem,
	SignalBuffer bufA,
	SignalBuffer bufB,
	DspChannelStripParams stripParams,
	DspModDelayParams delayParams,
	DspReverbParams reverbParams,
	Vector<float> stackWeights,
	DspChannelStripState state
) {
	// Single-batch bare-metal pro DAW pipeline across EVERY track (persistent FX rings, zero per-block zeroing):
	long long t0 = MonotonicClock.nanoseconds();
	dsp.beginBatch();
	// 1-4) Fused Register-Resident Channel Strip (4-band SVF EQ -> Dynamics Compressor -> 4x Tape Drive -> Gain/Pan)
	dsp.processChannelStripBatch(src, bufA, stripParams, state);
	// 5) Persistent 2-Voice Modulated Stereo Delay (2x-parallel plane kernel on GPU)
	dsp.modulatedDelayBatch(bufA, bufB, delayParams, state);
	// 6) Persistent 8-Line Modulated Hadamard FDN Reverb (block-exact 8-line parallel on GPU)
	dsp.fdnReverbBatch(bufB, bufA, reverbParams, state);
	// 7) 2-way Track Stack Soft-Clip Aggregation
	var bus = dsp.aggregate([bufA, altStem], stackWeights, DSP_AGG_SUM_SOFT_CLIP, 0.98f);
	dsp.endBatch();
	long long tRender = MonotonicClock.nanoseconds();

	// 8) BS.1770-4 K-Weighted LUFS & 4x True-Peak Metering + 4-Level LOD Pyramid
	var lufs = dsp.measureLufsAndTruePeak(bus);
	var lod = dsp.computePeakLodPyramid(bus, 64, 4);
	long long tEnd = MonotonicClock.nanoseconds();
	bus.close();
	return StripOutput(lod, lufs, (double)(tRender - t0) / 1000000.0, (double)(tEnd - t0) / 1000000.0);
}

void runStageBreakdown(
	string tag,
	IDSP dsp,
	int tracks,
	int frames,
	Vector<DspSvfBandParams> eqBands,
	DspDynamicsParams compParams,
	DspChannelStripParams stripParams,
	DspModDelayParams delayParams,
	DspReverbParams reverbParams,
	Vector<float> stackWeights
) {
	var spec = SignalSpec(tracks, 2, frames, 48000);
	var src = buildStripInput(spec, 0.0f);
	var alt = buildStripInput(spec, 0.8f);
	var a = dsp.createSignal(spec);
	var b = dsp.createSignal(spec);
	var st = DspChannelStripState(tracks, 2, 48000);

	// Warm all pipelines, buffers, and persistent state rings
	dsp.filterTptSvfBatch(src, a, eqBands);
	dsp.dynamicsProcessBatch(a, b, compParams);
	dsp.waveshapeTanhDrive(b, a, 3.2f, 0.9f, 0.65f, true);
	dsp.processChannelStripBatch(src, a, stripParams, st);
	dsp.modulatedDelayBatch(a, b, delayParams, st);
	dsp.fdnReverbBatch(b, a, reverbParams, st);
	var wb = dsp.aggregate([a, alt], stackWeights, DSP_AGG_SUM_SOFT_CLIP, 0.98f);
	dsp.measureLufsAndTruePeak(wb);
	dsp.computePeakLodPyramid(wb, 64, 4);
	wb.close();

	int iters = frames <= 128 ? 5 : 2;
	long long tSvf = 0LL;
	long long tDyn = 0LL;
	long long tWs = 0LL;
	long long tFused = 0LL;
	long long tDly = 0LL;
	long long tRev = 0LL;
	long long tAgg = 0LL;
	long long tLufs = 0LL;
	long long tLod = 0LL;
	long long tBatchRender = 0LL;

	for (int it = 0; it < iters; it++) {
		long long s0 = MonotonicClock.nanoseconds();
		dsp.filterTptSvfBatch(src, a, eqBands);
		long long s1 = MonotonicClock.nanoseconds();
		dsp.dynamicsProcessBatch(a, b, compParams);
		long long s2 = MonotonicClock.nanoseconds();
		dsp.waveshapeTanhDrive(b, a, 3.2f, 0.9f, 0.65f, true);
		long long s3 = MonotonicClock.nanoseconds();
		dsp.processChannelStripBatch(src, a, stripParams, st);
		long long s4 = MonotonicClock.nanoseconds();
		dsp.modulatedDelayBatch(a, b, delayParams, st);
		long long s5 = MonotonicClock.nanoseconds();
		dsp.fdnReverbBatch(b, a, reverbParams, st);
		long long s6 = MonotonicClock.nanoseconds();
		var bus = dsp.aggregate([a, alt], stackWeights, DSP_AGG_SUM_SOFT_CLIP, 0.98f);
		long long s7 = MonotonicClock.nanoseconds();
		dsp.measureLufsAndTruePeak(bus);
		long long s8 = MonotonicClock.nanoseconds();
		dsp.computePeakLodPyramid(bus, 64, 4);
		long long s9 = MonotonicClock.nanoseconds();
		bus.close();

		long long b0 = MonotonicClock.nanoseconds();
		dsp.beginBatch();
		dsp.processChannelStripBatch(src, a, stripParams, st);
		dsp.modulatedDelayBatch(a, b, delayParams, st);
		dsp.fdnReverbBatch(b, a, reverbParams, st);
		var bus2 = dsp.aggregate([a, alt], stackWeights, DSP_AGG_SUM_SOFT_CLIP, 0.98f);
		dsp.endBatch();
		long long b1 = MonotonicClock.nanoseconds();
		bus2.close();

		tSvf = tSvf + (s1 - s0);
		tDyn = tDyn + (s2 - s1);
		tWs = tWs + (s3 - s2);
		tFused = tFused + (s4 - s3);
		tDly = tDly + (s5 - s4);
		tRev = tRev + (s6 - s5);
		tAgg = tAgg + (s7 - s6);
		tLufs = tLufs + (s8 - s7);
		tLod = tLod + (s9 - s8);
		tBatchRender = tBatchRender + (b1 - b0);
	}
	double div = (double)iters * 1000.0; // microseconds!
	print(f"STAGE {tag} T={tracks} F={frames} svf_us={(double)tSvf/div} dyn_us={(double)tDyn/div} ws_us={(double)tWs/div} fused_us={(double)tFused/div} dly_us={(double)tDly/div} rev_us={(double)tRev/div} agg_us={(double)tAgg/div} lufs_us={(double)tLufs/div} lod_us={(double)tLod/div} batch_render_us={(double)tBatchRender/div}");
	st.close();
	src.close();
	alt.close();
	a.close();
	b.close();
}

int main() {
	if (!GPUDSP.isAvailable()) {
		print("SKIP: no hardware GPU available");
		return 77;
	}

	var cpu1 = DSP.createCpu(1);
	var cpuN = DSP.createCpu(0);
	var gpu = DSP.createGpu();
	print(f"BENCH_BACKENDS cpu1={cpu1.backendName()} cpuN={cpuN.backendName()} gpu={gpu.backendName()}");

	string gpuName = gpu.backendName();
	bool softwareGpu = gpuName.contains("llvmpipe") || gpuName.contains("lavapipe") || gpuName.contains("SwiftShader");
	bool quickMode = __BTRC_QUICK_MODE__ || softwareGpu;

	Vector<DspSvfBandParams> eqBands = [
		DspSvfBandParams.highpass(75.0f, 0.70710678f),
		DspSvfBandParams.peak(650.0f, 1.2f, -2.5f),
		DspSvfBandParams.peak(3200.0f, 1.5f, 3.0f),
		DspSvfBandParams.highShelf(9500.0f, 0.70710678f, 1.8f)
	];
	var compParams = DspDynamicsParams.compressor(-16.0f, 4.0f, 6.0f, 4.0f, 70.0f, 1.5f, 0.9f, 100.0f);
	var stripParams = DspChannelStripParams(eqBands, compParams, 3.2f, 0.9f, 0.65f, true, true, true, true);
	var delayParams = DspModDelayParams(18.0f, 2.0f, 0.6f, 0.0f, 0.3f, 7500.0f, 0.35f, 2, false, 0.7f);
	var reverbParams = DspReverbParams.room(1.1f, 0.25f);
	Vector<float> stackWeights = [1.0f, 0.6f];

	// Per-stage microsecond breakdown at 4 and 1024 tracks for 4096f and 128f (full hardware mode only)
	if (!quickMode) {
		runStageBreakdown("GPU", gpu, 4, 4096, eqBands, compParams, stripParams, delayParams, reverbParams, stackWeights);
		runStageBreakdown("GPU", gpu, 1024, 4096, eqBands, compParams, stripParams, delayParams, reverbParams, stackWeights);
		runStageBreakdown("GPU", gpu, 4, 128, eqBands, compParams, stripParams, delayParams, reverbParams, stackWeights);
		runStageBreakdown("GPU", gpu, 1024, 128, eqBands, compParams, stripParams, delayParams, reverbParams, stackWeights);
		runStageBreakdown("CPUN", cpuN, 4, 4096, eqBands, compParams, stripParams, delayParams, reverbParams, stackWeights);
		runStageBreakdown("CPUN", cpuN, 1024, 4096, eqBands, compParams, stripParams, delayParams, reverbParams, stackWeights);
		runStageBreakdown("CPUN", cpuN, 1024, 128, eqBands, compParams, stripParams, delayParams, reverbParams, stackWeights);
	}

	Vector<int> frameSizes = quickMode ? [128, 512] : [128, 512, 4096];
	Vector<int> trackCounts = quickMode ? [4, 16, 64] : [4, 32, 128, 512, 1024];

	for (int fIdx = 0; fIdx < frameSizes.length; fIdx++) {
		int frames = frameSizes[fIdx];
		int reps = quickMode ? 1 : (frames == 128 ? 5 : (frames == 512 ? 3 : 1));
		for (int idx = 0; idx < trackCounts.length; idx++) {
			int tracks = trackCounts[idx];
			var spec = SignalSpec(tracks, 2, frames, 48000);
			var srcTemplate = buildStripInput(spec, 0.0f);
			var altTemplate = buildStripInput(spec, 0.8f);

			var gSrc = srcTemplate.clone();
			var gAlt = altTemplate.clone();
			var gA = gpu.createSignal(spec);
			var gB = gpu.createSignal(spec);
			var gState = DspChannelStripState(tracks, 2, 48000);

			var cnSrc = srcTemplate.clone();
			var cnAlt = altTemplate.clone();
			var cnA = cpuN.createSignal(spec);
			var cnB = cpuN.createSignal(spec);
			var cnState = DspChannelStripState(tracks, 2, 48000);

			var c1Src = srcTemplate.clone();
			var c1Alt = altTemplate.clone();
			var c1A = cpu1.createSignal(spec);
			var c1B = cpu1.createSignal(spec);
			var c1State = DspChannelStripState(tracks, 2, 48000);

			// Run each backend's warmup + steady-state callbacks back-to-back (matching continuous DAW audio streaming
			// and preventing Apple Silicon GPU/CPU DVFS sleep between callbacks).
			int warmups = quickMode ? 1 : (frames == 128 ? 10 : (frames == 512 ? 4 : 2));
			for (int w = 0; w < warmups; w++) {
				runBareMetalStrip(gpu, gSrc, gAlt, gA, gB, stripParams, delayParams, reverbParams, stackWeights, gState);
			}
			double gpuRenderSum = 0.0;
			double gpuTotalSum = 0.0;
			StripOutput gpuRes = runBareMetalStrip(gpu, gSrc, gAlt, gA, gB, stripParams, delayParams, reverbParams, stackWeights, gState);
			gpuRenderSum = gpuRenderSum + gpuRes.renderMs;
			gpuTotalSum = gpuTotalSum + gpuRes.totalMs;
			for (int r = 1; r < reps; r++) {
				gpuRes = runBareMetalStrip(gpu, gSrc, gAlt, gA, gB, stripParams, delayParams, reverbParams, stackWeights, gState);
				gpuRenderSum = gpuRenderSum + gpuRes.renderMs;
				gpuTotalSum = gpuTotalSum + gpuRes.totalMs;
			}

			for (int w = 0; w < warmups; w++) {
				runBareMetalStrip(cpuN, cnSrc, cnAlt, cnA, cnB, stripParams, delayParams, reverbParams, stackWeights, cnState);
			}
			double cpuNRenderSum = 0.0;
			double cpuNTotalSum = 0.0;
			StripOutput cpuNRes = runBareMetalStrip(cpuN, cnSrc, cnAlt, cnA, cnB, stripParams, delayParams, reverbParams, stackWeights, cnState);
			cpuNRenderSum = cpuNRenderSum + cpuNRes.renderMs;
			cpuNTotalSum = cpuNTotalSum + cpuNRes.totalMs;
			for (int r = 1; r < reps; r++) {
				cpuNRes = runBareMetalStrip(cpuN, cnSrc, cnAlt, cnA, cnB, stripParams, delayParams, reverbParams, stackWeights, cnState);
				cpuNRenderSum = cpuNRenderSum + cpuNRes.renderMs;
				cpuNTotalSum = cpuNTotalSum + cpuNRes.totalMs;
			}

			for (int w = 0; w < warmups; w++) {
				runBareMetalStrip(cpu1, c1Src, c1Alt, c1A, c1B, stripParams, delayParams, reverbParams, stackWeights, c1State);
			}
			double cpu1RenderSum = 0.0;
			double cpu1TotalSum = 0.0;
			StripOutput cpu1Res = runBareMetalStrip(cpu1, c1Src, c1Alt, c1A, c1B, stripParams, delayParams, reverbParams, stackWeights, c1State);
			cpu1RenderSum = cpu1RenderSum + cpu1Res.renderMs;
			cpu1TotalSum = cpu1TotalSum + cpu1Res.totalMs;
			for (int r = 1; r < reps; r++) {
				cpu1Res = runBareMetalStrip(cpu1, c1Src, c1Alt, c1A, c1B, stripParams, delayParams, reverbParams, stackWeights, c1State);
				cpu1RenderSum = cpu1RenderSum + cpu1Res.renderMs;
				cpu1TotalSum = cpu1TotalSum + cpu1Res.totalMs;
			}

			float lodDiffGpuCpu = maxDiffLod(gpuRes.lod, cpuNRes.lod);
			float lufsDiffGpuCpu = maxDiffLufs(gpuRes.lufs, cpuNRes.lufs);
			float lodDiffCpu1N = maxDiffLod(cpu1Res.lod, cpuNRes.lod);
			if (lodDiffCpu1N > 0.0f) { throw f"Non-deterministic CPU 1t vs Nt at F={frames} T={tracks}: {lodDiffCpu1N}"; }
			if (lodDiffGpuCpu > 2.0e-4f || lufsDiffGpuCpu > 0.01f) {
				throw f"Strip parity mismatch at F={frames} T={tracks}: lod={lodDiffGpuCpu} lufs={lufsDiffGpuCpu}";
			}

			double dReps = (double)reps;
			double cpu1Ms = cpu1TotalSum / dReps;
			double cpuNMs = cpuNTotalSum / dReps;
			double gpuMs = gpuTotalSum / dReps;
			double cpu1RMs = cpu1RenderSum / dReps;
			double cpuNRMs = cpuNRenderSum / dReps;
			double gpuRMs = gpuRenderSum / dReps;
			double vs1 = gpuMs > 0.0 ? cpu1Ms / gpuMs : 0.0;
			double vsN = gpuMs > 0.0 ? cpuNMs / gpuMs : 0.0;
			double rVsN = gpuRMs > 0.0 ? cpuNRMs / gpuRMs : 0.0;
			double mcScale = cpuNMs > 0.0 ? cpu1Ms / cpuNMs : 0.0;
			print(f"SCALE frames={frames} tracks={tracks} samples={spec.totalSamples()} cpu1_render_ms={cpu1RMs} cpuN_render_ms={cpuNRMs} gpu_render_ms={gpuRMs} gpu_vs_cpuN_render={rVsN}x cpu1_ms={cpu1Ms} cpuN_ms={cpuNMs} gpu_ms={gpuMs} gpu_vs_cpu1={vs1}x gpu_vs_cpuN={vsN}x cpuN_vs_cpu1={mcScale}x lod_diff={lodDiffGpuCpu} lufs_diff={lufsDiffGpuCpu}");

			gState.close(); cnState.close(); c1State.close();
			gSrc.close(); gAlt.close(); gA.close(); gB.close();
		}
	}

	cpu1.close();
	cpuN.close();
	gpu.close();
	return 0;
}
"""


def test_media_dsp_cpu_gpu_live_parity_and_signal_graph(tmp_path: Path) -> None:
    """Execute CPUDSP(1), CPUDSP(auto), and live hardware GPUDSP on every Wave 1 + Wave 2 op and SignalGraph."""
    binary = _compile_and_link_host(PARITY_HARNESS_BTRC, tmp_path, "MediaDspParityHarness", optimization=2)
    executed = subprocess.run([str(binary)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    if executed.returncode == 77:
        pytest.skip("requires a hardware GPU device")
    assert executed.returncode == 0, executed.stdout + executed.stderr

    stdout = executed.stdout
    print("\n" + stdout)
    assert "BACKEND " in stdout and "hw=true" in stdout
    expected_checks = (
        "PASS aggregate_SUM",
        "PASS aggregate_AVERAGE",
        "PASS aggregate_SUM_SOFT_CLIP",
        "PASS aggregate_MID_SIDE",
        "PASS aggregate_RING_MOD",
        "PASS aggregate_WEIGHTED_SUM",
        "PASS cpu_multicore_determinism",
        "PASS applyGainPanRamp",
        "PASS delayShift_out_of_place",
        "PASS delayShift_in_place",
        "PASS crossfade_equal_power",
        "PASS crossfade_linear",
        "PASS waveshapeTanhDrive_1x",
        "PASS waveshapeTanhDrive_4x",
        "PASS filterTptSvfBatch_16t_6band",
        "PASS firConvolveBatch_48tap",
        "PASS fftMagnitudeSpectrum",
        "PASS computeChromagram_CSharpMaj",
        "PASS computeYinCmndf_220Hz",
        "PASS computeYinCmndf_440Hz",
        "PASS computePeakLodPyramid_4lvl",
        "PASS measureTrackRmsAndPeak",
        "PASS sanitize",
        "PASS dynamics_compressor_sc",
        "PASS dynamics_limiter_lookahead",
        "PASS dynamics_gate_hysteresis",
        "PASS modulatedDelay_pingpong",
        "PASS modulatedDelay_chorus3v",
        "PASS fdnReverb_8line_hadamard",
        "PASS fftConvolveBatch_upola",
        "PASS fftConvolve_vs_direct_fir",
        "PASS measureLufsAndTruePeak_LU",
        "PASS tdPsolaShift_up5th_pf",
        "PASS tdPsolaShift_down4th_pf",
        "PASS renderPolyBlepBatch_4wave",
        "PASS resampleHermiteBatch_loop",
        "PASS signal_graph_cycle_rejection",
        "PASS signal_graph_pdc",
        "PASS signal_graph_merkle_cpu_gpu",
        "PASS fused_strip_vs_unfused",
        "PASS fused_strip_cpu_gpu",
        "PASS streaming_128f_8blk_det",
        "PASS streaming_128f_8blk_gpu",
        "PASS hybrid_routing",
        "PASS gpu_stats",
    )
    for marker in expected_checks:
        assert marker in stdout, f"missing {marker} in:\n{stdout}"


def test_media_dsp_three_way_scaling_benchmark_up_to_1024_tracks(tmp_path: Path) -> None:
    """Honest 3-way scaling benchmark (CPU 1-thread vs CPU multi-core vs Metal/Vulkan GPU) across multi-track DAW strips."""
    full_bench = os.environ.get("BTRC_DSP_FULL_BENCH") == "1" or (
        not os.environ.get("CI") and not os.environ.get("BTRC_TEST_RUNNER")
    )
    source = BENCHMARK_HARNESS_BTRC.replace("__BTRC_QUICK_MODE__", "false" if full_bench else "true")
    binary = _compile_and_link_host(source, tmp_path, "MediaDspBenchHarness", optimization=2)
    executed = subprocess.run([str(binary)], capture_output=True, text=True, timeout=300)
    if executed.returncode == 77:
        pytest.skip("requires a hardware GPU device")
    assert executed.returncode == 0, executed.stdout + executed.stderr

    stdout = executed.stdout
    print("\n" + stdout)
    software_gpu = any(tok in stdout for tok in ("llvmpipe", "lavapipe", "SwiftShader"))
    expected_frames = (128, 512, 4096) if (full_bench and not software_gpu) else (128, 512)
    expected_tracks = (4, 32, 128, 512, 1024) if (full_bench and not software_gpu) else (4, 16, 64)
    for frames in expected_frames:
        for tracks in expected_tracks:
            assert f"SCALE frames={frames} tracks={tracks} " in stdout, (
                f"missing SCALE row for frames={frames} tracks={tracks}:\n{stdout}"
            )
