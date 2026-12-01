"""End-to-end and strict-C11 tests for the pure-btrc sandboxed scripting VM."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from src.compiler.python import Compiler, CompilerOptions
from src.compiler.python.frontend.packages import (
    NativeLinkPlan,
    PackageManifestReader,
    PackageManifestValidator,
)
from tests.harness.process_limits import C_COMPILE_TIMEOUT, RUN_TIMEOUT
from tests.harness.toolchains import HOST_C_COMPILERS

REPO = Path(__file__).resolve().parents[3]
SCRIPTING_DIR = REPO / "src" / "stdlib" / "Scripting"

HOST_HARNESS = r"""
import Library.Core.Collections.Vector;
import Library.Core.Data.JSON;
import Library.Scripting.ScriptBytecode;
import Library.Scripting.ScriptEngine;
import Library.Scripting.ScriptPermissions;
import Library.Scripting.ScriptVM;
import Library.Scripting.ScriptValue;

class RecordingCallback implements IScriptHostCallback {
	public int calls;
	private string tag;

	public RecordingCallback(string tag) {
		self.calls = 0;
		self.tag = tag;
	}

	public ScriptValue call(Vector<ScriptValue> args) {
		self.calls++;
		if (args.length == 0) {
			return ScriptValue.makeString(self.tag);
		}
		return ScriptValue.makeString(f"{self.tag}:{args.get(0).toDisplayString()}");
	}
}

void emitResponse(bool ok, string valueJson, string display, string output, int instructions, string error, string extra) {
	var resp = JSONValue.makeObject();
	resp.set("ok", JSONValue.makeBool(ok));
	resp.set("valueJson", JSONValue.makeString(valueJson));
	resp.set("display", JSONValue.makeString(display));
	resp.set("output", JSONValue.makeString(output));
	resp.set("instructions", JSONValue.makeInt(instructions));
	resp.set("error", JSONValue.makeString(error));
	resp.set("extra", JSONValue.makeString(extra));
	print(resp.stringify());
}

int runEval(string policyJson, string source) {
	try {
		ScriptEngine engine = policyJson.isEmpty() ? ScriptEngine() : ScriptEngine.fromPermissionsJson(policyJson);
		var readCb = RecordingCallback("read");
		var writeCb = RecordingCallback("write");
		var netCb = RecordingCallback("net");
		var envCb = RecordingCallback("env");
		var execCb = RecordingCallback("exec");
		var customCb = RecordingCallback("custom");
		var adminCb = RecordingCallback("admin");
		engine.registerHostFunction("readFile", "file.read", readCb);
		engine.registerHostFunction("writeFile", "file.write", writeCb);
		engine.registerHostFunction("httpGet", "net", netCb);
		engine.registerHostFunction("getEnv", "env", envCb);
		engine.registerHostFunction("exec", "process", execCb);
		engine.registerHostFunction("hashData", "math.hash", customCb);
		engine.registerHostFunction("wipeAll", "admin.wipe", adminCb);
		ScriptValue result = engine.eval(source);
		int totalHostCalls = readCb.calls + writeCb.calls + netCb.calls + envCb.calls + execCb.calls + customCb.calls + adminCb.calls;
		string jsonVal = result.isFunction() ? "\"<function>\"" : result.toJson();
		emitResponse(true, jsonVal, result.toDisplayString(), engine.output(), engine.instructionsExecuted(), "", f"hostCalls={totalHostCalls}");
	} catch (string err) {
		emitResponse(false, "null", "", "", 0, err, "");
	}
	return 0;
}

int runCompileOnceCallMany() {
	ScriptEngine engine = ScriptEngine();
	var customCb = RecordingCallback("host");
	ScriptEngine gated = ScriptEngine.fromPermissionsJson("{\"allowHostFunctions\": [\"tag\"]}");
	gated.registerHostFunction("tag", "tag", customCb);

	string code = "int add(int a, int b) { return a + b; }\n"
		+ "fn fib(n) { if (n <= 1) { return n; } return fib(n - 1) + fib(n - 2); }\n"
		+ "print(\"loaded\");\n";
	ScriptChunk chunk = engine.compile(code, "mathModule");
	string disasm = chunk.disassemble();
	if (!disasm.contains("== mathModule ==") || !disasm.contains("OP_DEFINE_GLOBAL") || !disasm.contains("== fib ==")) {
		emitResponse(false, "null", "", "", 0, "missing disassembly sections", disasm);
		return 0;
	}
	engine.run(chunk);
	if (engine.output() != "loaded\n") {
		emitResponse(false, "null", "", engine.output(), 0, "unexpected initial output", "");
		return 0;
	}
	Vector<ScriptValue> args1 = [ScriptValue.makeInt(3LL), ScriptValue.makeInt(4LL)];
	ScriptValue r1 = engine.call("add", args1);
	Vector<ScriptValue> args2 = [ScriptValue.makeInt(100LL), ScriptValue.makeInt(23LL)];
	ScriptValue r2 = engine.call("add", args2);
	Vector<ScriptValue> args3 = [ScriptValue.makeInt(12LL)];
	ScriptValue r3 = engine.call("fib", args3);
	int instrBeforeReset = engine.instructionsExecuted();
	if (r1.asInt() != 7LL || r2.asInt() != 123LL || r3.asInt() != 144LL || instrBeforeReset <= 0) {
		emitResponse(false, "null", "", "", instrBeforeReset, "bad call results", "");
		return 0;
	}

	engine.reset();
	if (!engine.output().isEmpty() || engine.instructionsExecuted() != 0) {
		emitResponse(false, "null", "", engine.output(), engine.instructionsExecuted(), "reset did not clear state", "");
		return 0;
	}
	engine.run(chunk);
	ScriptValue r4 = engine.call("add", args2);
	if (r4.asInt() != 123LL || engine.output() != "loaded\n") {
		emitResponse(false, "null", "", engine.output(), engine.instructionsExecuted(), "chunk rerun after reset failed", "");
		return 0;
	}

	gated.eval("var x = tag(\"first\");");
	gated.reset();
	ScriptValue afterResetHost = gated.eval("tag(\"second\")");
	if (afterResetHost.asString() != "host:second" || customCb.calls != 2) {
		emitResponse(false, "null", "", "", 0, "host callback lost after reset", afterResetHost.toDisplayString());
		return 0;
	}
	emitResponse(true, "true", "ok", engine.output(), engine.instructionsExecuted(), "", disasm);
	return 0;
}

int runValueJsonRoundTrip() {
	string raw = "{\"nullVal\":null,\"flag\":true,\"count\":42,\"ratio\":3.5,\"text\":\"hello\",\"nums\":[1,2,3],\"nested\":{\"k\":\"v\"}}";
	ScriptValue decoded = ScriptValue.fromJson(raw);
	string encoded = decoded.toJson();
	ScriptValue decodedAgain = ScriptValue.fromJson(encoded);
	if (!decoded.equals(decodedAgain)) {
		emitResponse(false, encoded, "", "", 0, "JSON round-trip mismatch", "");
		return 0;
	}
	if (!decoded.objectGet("nullVal").isNull() || !decoded.objectGet("flag").asBool()) {
		emitResponse(false, encoded, "", "", 0, "primitive mismatch", "");
		return 0;
	}
	if (decoded.objectGet("count").asInt() != 42LL || decoded.objectGet("text").asString() != "hello") {
		emitResponse(false, encoded, "", "", 0, "int/string mismatch", "");
		return 0;
	}
	if (decoded.objectGet("nums").length != 3 || decoded.objectGet("nested").objectGet("k").asString() != "v") {
		emitResponse(false, encoded, "", "", 0, "collection mismatch", "");
		return 0;
	}
	emitResponse(true, encoded, decoded.toDisplayString(), "", 0, "", "");
	return 0;
}

int runHostDenialZeroCalls() {
	ScriptEngine engine = ScriptEngine();
	var readCb = RecordingCallback("read");
	var netCb = RecordingCallback("net");
	var envCb = RecordingCallback("env");
	var execCb = RecordingCallback("exec");
	engine.registerHostFunction("readFile", "file.read", readCb);
	engine.registerHostFunction("httpGet", "net", netCb);
	engine.registerHostFunction("getEnv", "env", envCb);
	engine.registerHostFunction("exec", "process", execCb);

	Vector<string> probes = [
		"readFile(\"/etc/passwd\")",
		"httpGet(\"https://example.com\")",
		"getEnv(\"HOME\")",
		"exec(\"sh\")",
		"try { readFile(\"/etc/passwd\"); return \"escaped\"; } catch (e) { return \"swallowed\"; }"
	];
	for (int i = 0; i < probes.length; i++) {
		bool denied = false;
		try {
			engine.eval(probes.get(i));
		} catch (string err) {
			if (err.contains("ScriptSandboxViolation")) {
				denied = true;
			}
		}
		if (!denied) {
			emitResponse(false, "null", "", "", 0, f"probe {i} was not denied", "");
			return 0;
		}
	}
	int totalCalls = readCb.calls + netCb.calls + envCb.calls + execCb.calls;
	if (totalCalls != 0) {
		emitResponse(false, "null", "", "", 0, f"denied callbacks executed {totalCalls} times", "");
		return 0;
	}
	emitResponse(true, "0", "all-denied", "", 0, "", "");
	return 0;
}

int runPolicyValidation() {
	Vector<string> badPolicies = [
		"not json",
		"[]",
		"{\"allowFileRead\": \"/tmp\"}",
		"{\"allowFileRead\": [123]}",
		"{\"maxInstructions\": -1}",
		"{\"maxMemoryBytes\": \"lots\"}",
		"{\"maxCallDepth\": -5}",
		"{\"maxOutputBytes\": -10}"
	];
	for (int i = 0; i < badPolicies.length; i++) {
		bool rejected = false;
		try {
			ScriptPermissions.fromJson(badPolicies.get(i));
		} catch (string err) {
			rejected = true;
		}
		if (!rejected) {
			emitResponse(false, "null", "", "", 0, f"bad policy {i} was accepted", "");
			return 0;
		}
	}
	ScriptPermissions pol = ScriptPermissions.fromJson("{\"allowFileRead\": [\"/a/b/\"], \"maxInstructions\": 1234}");
	ScriptPermissions round = ScriptPermissions.fromJson(pol.toJson());
	if (!round.canReadFile("/a/b/c.txt") || round.canReadFile("/a/b-evil/c.txt") || round.maxInstructions() != 1234) {
		emitResponse(false, "null", "", "", 0, "policy toJson round-trip failed", pol.toJson());
		return 0;
	}
	emitResponse(true, "true", "valid", "", 0, "", "");
	return 0;
}

int main(Vector<string> args) {
	if (args.length < 1) {
		print("usage: harness <mode> [policyJson] [source]");
		return 2;
	}
	string mode = args.get(0);
	if (mode == "eval") {
		string policy = args.length >= 2 ? args.get(1) : "";
		string source = args.length >= 3 ? args.get(2) : "";
		return runEval(policy, source);
	}
	if (mode == "compile-call") { return runCompileOnceCallMany(); }
	if (mode == "value-json") { return runValueJsonRoundTrip(); }
	if (mode == "host-zero") { return runHostDenialZeroCalls(); }
	if (mode == "policy-validation") { return runPolicyValidation(); }
	print(f"unknown mode: {mode}");
	return 2;
}
"""


def _compile_harness_c() -> str:
    result = Compiler().compile(HOST_HARNESS, "scripting_harness.btrc", CompilerOptions(use_cache=False))
    assert result.failure is None, result.failure
    assert result.analyzed is None or not result.analyzed.errors, result.analyzed.errors
    assert result.c_source is not None
    return result.c_source


@pytest.fixture(scope="module")
def harness_c_source() -> str:
    return _compile_harness_c()


@pytest.fixture(scope="module")
def harness_binary(harness_c_source: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    if not HOST_C_COMPILERS:
        pytest.skip("requires a hosted C11 compiler")
    directory = tmp_path_factory.mktemp("scripting-vm-harness")
    source = directory / "harness.c"
    source.write_text(harness_c_source)
    binary = directory / "harness"
    flags = ["-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-O2"]
    build = subprocess.run(
        [HOST_C_COMPILERS[0], *flags, str(source), "-pthread", "-lm", "-o", str(binary)],
        capture_output=True,
        text=True,
        check=False,
        timeout=C_COMPILE_TIMEOUT,
    )
    assert build.returncode == 0, build.stderr
    return binary


def _run_harness(binary: Path, *args: str) -> dict:
    ran = subprocess.run(
        [str(binary), *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=RUN_TIMEOUT,
    )
    assert ran.returncode == 0, f"stderr={ran.stderr}\nstdout={ran.stdout}"
    line = ran.stdout.strip().splitlines()[-1]
    return json.loads(line)


def _eval(binary: Path, source: str, policy: dict | None = None) -> dict:
    policy_json = "" if policy is None else json.dumps(policy)
    return _run_harness(binary, "eval", policy_json, source)


# --- 1. Expressions, types, strings, f-strings, arrays, objects, methods ---


def test_arithmetic_precedence_and_numeric_literals(harness_binary: Path) -> None:
    res = _eval(
        harness_binary,
        """
        var a = 2 + 3 * 4;
        var b = (2 + 3) * 4;
        var c = 17 / 5;
        var d = 17 % 5;
        var e = -(-9) + 0x10 + 0o10 + 0b101;
        var f = 1.5 + 2.25 * 2.0;
        [a, b, c, d, e, f]
        """,
    )
    assert res["ok"], res["error"]
    assert json.loads(res["valueJson"]) == [14, 20, 3, 2, 9 + 16 + 8 + 5, 6.0]


def test_booleans_comparisons_short_circuit_ternary_and_nullish(harness_binary: Path) -> None:
    res = _eval(
        harness_binary,
        """
        var calls = 0;
        fn bump() { calls = calls + 1; return true; }
        var sc1 = false && bump();
        var sc2 = true || bump();
        var t1 = (3 < 5) ? "yes" : "no";
        var t2 = false ? 1 : (true ? 2 : 3);
        var n1 = null ?? "fallback";
        var n2 = 0 ?? 99;
        var n3 = false ?? true;
        var cmp = [1 == 1.0, 1 != 2, "abc" < "abd", [1, 2] == [1, 2], {a: 1} == {a: 1}];
        {calls: calls, sc1: sc1, sc2: sc2, t1: t1, t2: t2, n1: n1, n2: n2, n3: n3, cmp: cmp}
        """,
    )
    assert res["ok"], res["error"]
    data = json.loads(res["valueJson"])
    assert data == {
        "calls": 0,
        "sc1": False,
        "sc2": True,
        "t1": "yes",
        "t2": 2,
        "n1": "fallback",
        "n2": 0,
        "n3": False,
        "cmp": [True, True, True, True, True],
    }


def test_fstrings_and_string_methods(harness_binary: Path) -> None:
    res = _eval(
        harness_binary,
        r"""
        string name = "btrc";
        int version = 2;
        var info = {lang: "BTRC"};
        var msg = f"Hello {name.toUpper()} v{version + 1} ({info["lang"]}) {{ok}}";
        var raw = "  alpha,beta,gamma  ";
        var trimmed = raw.trim();
        var parts = trimmed.split(",");
        {
            msg: msg,
            len: trimmed.length,
            contains: trimmed.contains("beta"),
            sub: trimmed.substring(6, 4),
            upper: "abc".toUpper(),
            lower: "XYZ".toLower(),
            parts: parts,
            joined: parts.join("-"),
            ch: name[1]
        }
        """,
    )
    assert res["ok"], res["error"]
    data = json.loads(res["valueJson"])
    assert data == {
        "msg": "Hello BTRC v3 (BTRC) {ok}",
        "len": 16,
        "contains": True,
        "sub": "beta",
        "upper": "ABC",
        "lower": "xyz",
        "parts": ["alpha", "beta", "gamma"],
        "joined": "alpha-beta-gamma",
        "ch": "t",
    }


def test_arrays_objects_compound_updates_and_methods(harness_binary: Path) -> None:
    res = _eval(
        harness_binary,
        """
        var items = [10, 20];
        items.push(30);
        var popped = items.pop();
        items.push(40);
        var exprResult = 1 + (items[1] += 5);
        var obj = {a: 1, "b": 2};
        obj.c = 3;
        obj.a += 9;
        var hasC = obj.contains("c");
        var keys = obj.keys();
        {
            items: items,
            len: items.length,
            popped: popped,
            exprResult: exprResult,
            has25: items.contains(25),
            joined: items.join(":"),
            objA: obj.a,
            objLen: obj.length,
            hasC: hasC,
            keys: keys
        }
        """,
    )
    assert res["ok"], res["error"]
    data = json.loads(res["valueJson"])
    assert data == {
        "items": [10, 25, 40],
        "len": 3,
        "popped": 30,
        "exprResult": 26,
        "has25": True,
        "joined": "10:25:40",
        "objA": 10,
        "objLen": 3,
        "hasC": True,
        "keys": ["a", "b", "c"],
    }


def test_script_value_json_round_trip(harness_binary: Path) -> None:
    res = _run_harness(harness_binary, "value-json")
    assert res["ok"], res["error"]


# --- 2. Control flow, recursion, closures, try/catch/throw ---


def test_control_flow_loops_break_and_continue(harness_binary: Path) -> None:
    res = _eval(
        harness_binary,
        """
        var sumFor = 0;
        for (var i = 0; i < 10; i++) {
            if (i % 2 == 0) { continue; }
            if (i == 9) { break; }
            sumFor += i;
        }
        var sumWhile = 0;
        var w = 0;
        while (w < 6) {
            w++;
            if (w == 3) { continue; }
            sumWhile += w;
        }
        var words = ["a", "skip", "b", "stop", "c"];
        var collected = [];
        for item in words {
            if (item == "skip") { continue; }
            if (item == "stop") { break; }
            collected.push(item);
        }
        var parenSum = 0;
        for (var n in [2, 4, 6]) {
            parenSum += n;
        }
        {sumFor: sumFor, sumWhile: sumWhile, collected: collected, parenSum: parenSum}
        """,
    )
    assert res["ok"], res["error"]
    assert json.loads(res["valueJson"]) == {
        "sumFor": 1 + 3 + 5 + 7,
        "sumWhile": 1 + 2 + 4 + 5 + 6,
        "collected": ["a", "b"],
        "parenSum": 12,
    }


def test_recursive_functions_mutual_recursion_and_closures(harness_binary: Path) -> None:
    res = _eval(
        harness_binary,
        """
        int fib(int n) {
            if (n <= 1) { return n; }
            return fib(n - 1) + fib(n - 2);
        }
        function fact(n) {
            if (n <= 1) { return 1; }
            return n * fact(n - 1);
        }
        bool isEven(int n) { return n == 0 ? true : isOdd(n - 1); }
        bool isOdd(int n) { return n == 0 ? false : isEven(n - 1); }
        fn makeCounter(start) {
            var count = start;
            return fn() {
                count = count + 1;
                return count;
            };
        }
        var c = makeCounter(10);
        var arrow = fn(x) => x * 3;
        {
            fib10: fib(10),
            fact6: fact(6),
            even8: isEven(8),
            odd8: isOdd(8),
            counts: [c(), c(), c()],
            arrow7: arrow(7)
        }
        """,
    )
    assert res["ok"], res["error"]
    assert json.loads(res["valueJson"]) == {
        "fib10": 55,
        "fact6": 720,
        "even8": True,
        "odd8": False,
        "counts": [11, 12, 13],
        "arrow7": 21,
    }


def test_try_catch_throw_and_cross_frame_unwinding(harness_binary: Path) -> None:
    res = _eval(
        harness_binary,
        """
        fn level2(x) {
            if (x < 0) { throw f"negative:{x}"; }
            return 100 / x;
        }
        fn level1(x) {
            return level2(x) + 1;
        }
        var caught1 = "";
        try {
            level1(-5);
        } catch (e) {
            caught1 = e;
        }
        var caughtDiv = "";
        try {
            level1(0);
        } catch (e) {
            caughtDiv = e;
        }
        var nested = "";
        try {
            try {
                throw "inner";
            } catch (e) {
                throw e + "->rethrow";
            }
        } catch (outer) {
            nested = outer;
        }
        var exitedLoopTry = false;
        for (var i = 0; i < 3; i++) {
            try {
                if (i == 1) { break; }
            } catch (e) {
                exitedLoopTry = true;
            }
        }
        {caught1: caught1, caughtDiv: caughtDiv, nested: nested, exitedLoopTry: exitedLoopTry}
        """,
    )
    assert res["ok"], res["error"]
    data = json.loads(res["valueJson"])
    assert data["caught1"] == "negative:-5"
    assert "division by zero" in data["caughtDiv"]
    assert data["nested"] == "inner->rethrow"
    assert data["exitedLoopTry"] is False


def test_uncaught_throw_reaches_host(harness_binary: Path) -> None:
    res = _eval(harness_binary, 'throw "fatal boom";')
    assert not res["ok"]
    assert "ScriptRuntimeError: fatal boom" in res["error"]


# --- 3. Compile once, call repeatedly, disassemble, reset ---


def test_compile_once_call_repeatedly_disassemble_and_reset(harness_binary: Path) -> None:
    res = _run_harness(harness_binary, "compile-call")
    assert res["ok"], res["error"]
    assert "OP_CONST" in res["extra"]
    assert "OP_CALL" in res["extra"]
    assert "OP_RETURN" in res["extra"]
    assert "OP_HALT" in res["extra"]


# --- 4. JSON permissions & strict sandbox enforcement ---


def test_policy_json_validation_and_round_trip(harness_binary: Path) -> None:
    res = _run_harness(harness_binary, "policy-validation")
    assert res["ok"], res["error"]


def test_gas_limit_stops_infinite_loop_even_inside_try_catch(harness_binary: Path) -> None:
    policy = {"maxInstructions": 500}
    res1 = _eval(harness_binary, "while (true) {}", policy)
    assert not res1["ok"]
    assert "ScriptSandboxViolation" in res1["error"]
    assert "instruction limit" in res1["error"]

    res2 = _eval(harness_binary, 'try { while (true) {} } catch (e) { return "escaped"; }', policy)
    assert not res2["ok"]
    assert "ScriptSandboxViolation" in res2["error"]


def test_call_depth_limit_stops_infinite_recursion(harness_binary: Path) -> None:
    policy = {"maxCallDepth": 16, "maxInstructions": 100000}
    res = _eval(
        harness_binary,
        "fn recurse(n) { return recurse(n + 1); } try { recurse(0); } catch (e) { return 0; }",
        policy,
    )
    assert not res["ok"]
    assert "ScriptSandboxViolation" in res["error"]
    assert "call depth limit" in res["error"]


def test_memory_limit_stops_string_and_array_allocation_bombs(harness_binary: Path) -> None:
    policy = {"maxMemoryBytes": 4096, "maxInstructions": 100000}
    res_str = _eval(
        harness_binary,
        'var s = "0123456789abcdef"; while (true) { s = s + s; }',
        policy,
    )
    assert not res_str["ok"]
    assert "ScriptSandboxViolation" in res_str["error"]
    assert "memory limit" in res_str["error"]

    res_arr = _eval(
        harness_binary,
        "var a = []; while (true) { a.push(1); }",
        policy,
    )
    assert not res_arr["ok"]
    assert "ScriptSandboxViolation" in res_arr["error"]
    assert "memory limit" in res_arr["error"]


def test_output_limit_stops_print_flood(harness_binary: Path) -> None:
    policy = {"maxOutputBytes": 128, "maxInstructions": 100000}
    res = _eval(harness_binary, 'while (true) { print("0123456789abcdef"); }', policy)
    assert not res["ok"]
    assert "ScriptSandboxViolation" in res["error"]
    assert "output limit" in res["error"]


def test_default_sandbox_denies_all_host_callbacks_without_invoking_them(harness_binary: Path) -> None:
    res = _run_harness(harness_binary, "host-zero")
    assert res["ok"], res["error"]


def test_json_allowlists_and_path_traversal_enforcement(harness_binary: Path) -> None:
    policy = {
        "allowFileRead": ["/sandbox/data"],
        "allowFileWrite": ["/sandbox/out"],
        "allowNetHosts": ["api.example.com"],
        "allowEnvVars": ["APP_MODE"],
        "allowProcess": ["echo", "/usr/bin/true"],
        "allowHostFunctions": ["math.hash"],
        "maxInstructions": 50000,
    }
    allowed = _eval(
        harness_binary,
        """
        [
            readFile("/sandbox/data/report.txt"),
            readFile("/sandbox/data/sub/item.json"),
            writeFile("/sandbox/out/log.txt"),
            httpGet("https://api.example.com/v1/status"),
            httpGet("API.EXAMPLE.COM"),
            getEnv("APP_MODE"),
            exec("echo"),
            exec("/usr/bin/true"),
            hashData("payload")
        ]
        """,
        policy,
    )
    assert allowed["ok"], allowed["error"]
    assert json.loads(allowed["valueJson"]) == [
        "read:/sandbox/data/report.txt",
        "read:/sandbox/data/sub/item.json",
        "write:/sandbox/out/log.txt",
        "net:https://api.example.com/v1/status",
        "net:API.EXAMPLE.COM",
        "env:APP_MODE",
        "exec:echo",
        "exec:/usr/bin/true",
        "custom:payload",
    ]
    assert allowed["extra"] == "hostCalls=9"

    denied_cases = [
        'readFile("/etc/passwd")',
        'readFile("/sandbox/data-evil/secret.txt")',
        'readFile("/sandbox/data/../secret.txt")',
        'readFile("/sandbox/data/sub/../../etc/passwd")',
        'writeFile("/sandbox/data/report.txt")',
        'writeFile("/sandbox/out/../escape.txt")',
        'httpGet("https://evil.com/data")',
        'httpGet("https://api.example.com.evil.com/x")',
        'getEnv("SECRET_KEY")',
        'exec("sh")',
        'exec("/usr/bin/../bin/sh")',
        'wipeAll("now")',
    ]
    for expr in denied_cases:
        denied = _eval(harness_binary, expr, policy)
        assert not denied["ok"], f"expected denial for {expr}"
        assert "ScriptSandboxViolation" in denied["error"], (expr, denied["error"])

    wildcard_ok = _eval(harness_binary, 'wipeAll("ok")', {"allowHostFunctions": ["*"]})
    assert wildcard_ok["ok"], wildcard_ok["error"]
    assert json.loads(wildcard_ok["valueJson"]) == "admin:ok"


# --- 5. Strict C11 compliance across host compilers & pure-btrc contracts ---


@pytest.mark.parametrize("opt_level", ["-O0", "-O2"])
def test_strict_c11_compiles_and_runs_across_host_compilers(
    harness_c_source: str,
    tmp_path: Path,
    opt_level: str,
) -> None:
    if not HOST_C_COMPILERS:
        pytest.skip("requires a hosted C11 compiler")
    c_path = tmp_path / "strict_scripting.c"
    c_path.write_text(harness_c_source)
    for compiler in HOST_C_COMPILERS:
        binary = tmp_path / f"scripting_{Path(compiler).name}_{opt_level.lstrip('-')}"
        build = subprocess.run(
            [
                compiler,
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                opt_level,
                str(c_path),
                "-pthread",
                "-lm",
                "-o",
                str(binary),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=C_COMPILE_TIMEOUT,
        )
        assert build.returncode == 0, f"{compiler} {opt_level} failed:\n{build.stderr}"
        ran = _eval(binary, 'var total = 0; for (var i = 1; i <= 10; i++) { total += i; } f"sum={total}"')
        assert ran["ok"], ran["error"]
        assert json.loads(ran["valueJson"]) == "sum=55"


def test_scripting_package_manifest_and_pure_btrc_hygiene() -> None:
    manifest_path = SCRIPTING_DIR / "btrc.toml"
    assert manifest_path.is_file()
    reader = PackageManifestReader()
    validator = PackageManifestValidator()
    manifest, _ = reader.read_document(str(manifest_path))
    name = validator.validate_identity(manifest, str(manifest_path))
    assert name == "btrc_stdlib_scripting"
    assert name.startswith(NativeLinkPlan.STDLIB_PACKAGE_PREFIX)
    validator.dependencies(manifest, str(manifest_path))
    validator.native(manifest, str(SCRIPTING_DIR), name, str(manifest_path))
    validator.bindings(manifest, str(SCRIPTING_DIR), name, str(manifest_path))
    exports = validator.exported_modules(manifest, str(manifest_path))
    assert len(exports) == 7

    assert not list(SCRIPTING_DIR.rglob("*.c"))
    assert not list(SCRIPTING_DIR.rglob("*.h"))
    forbidden = re.compile(r"(?:^\s*#include\b|\bextern\b|\bmalloc\s*\(|\bfree\s*\(|\bexit\s*\()", re.MULTILINE)
    for source_file in sorted(SCRIPTING_DIR.glob("*.btrc")):
        text = source_file.read_text()
        assert not forbidden.search(text), f"forbidden C construct in {source_file.name}"
