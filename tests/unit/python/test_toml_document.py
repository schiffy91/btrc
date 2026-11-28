"""TOMLDocument agrees with Python's tomllib on TOML 1.0 documents.

A small btrc program loads each document with TOMLDocument.load and prints it
as tagged JSON (the toml-test shape: {"type": ..., "value": ...} for scalars),
or `ERROR<TAB>message` when loading throws. Valid documents must produce
exactly what tomllib reads, keys in file order; invalid ones must be refused
by both, with a message that starts with the file path. The positioned
accessor messages are covered by tests/corpus/stdlib/TomlDocument.btrc.

Deliberate differences: btrc strings cannot hold NUL, so a \\u0000 escape is
refused; date-times keep their RFC 3339 text instead of becoming date objects;
and an integer outside 64 bits is an error, as TOML 1.0 requires, where tomllib
keeps Python's unbounded int.
"""

from __future__ import annotations

import datetime
import json
import math
import subprocess
import tomllib
from pathlib import Path

import pytest

from src.compiler.python import Compiler, CompilerOptions
from tests.harness.c_toolchains import HOST_C_COMPILERS
from tests.harness.process_limits import C_COMPILE_TIMEOUT, RUN_TIMEOUT

DUMPER = """
import Library.Core.Data.JSON;
import Library.Core.Data.TOML;
import Library.Core.Math;

JSONValue tagged(string type, string text) {
    var value = JSONValue.makeObject();
    value.set("type", JSONValue.makeString(type));
    value.set("value", JSONValue.makeString(text));
    return value;
}

string floatText(double number) {
    if (number != number) { return "nan"; }
    if (!Math.isFinite(number)) { return number > 0.0 ? "inf" : "-inf"; }
    return JSONNum.format(number, false);
}

JSONValue dumpValue(TOMLValue value) {
    TOMLKind kind = value.kind();
    if (kind == TOMLKind.TOML_STRING) { return tagged("string", value.asString()); }
    if (kind == TOMLKind.TOML_INTEGER) { return tagged("integer", f"{value.asLong()}"); }
    if (kind == TOMLKind.TOML_FLOAT) { return tagged("float", floatText(value.asDouble())); }
    if (kind == TOMLKind.TOML_BOOLEAN) { return tagged("bool", value.asBool() ? "true" : "false"); }
    if (kind == TOMLKind.TOML_DATETIME) { return tagged("datetime", value.asDateTime()); }
    if (kind == TOMLKind.TOML_ARRAY) {
        var items = JSONValue.makeArray();
        for item in value.asArray() { items.push(dumpValue(item)); }
        return items;
    }
    return dumpTable(value.asTable());
}

JSONValue dumpTable(TOMLTable table) {
    var members = JSONValue.makeObject();
    for key in table {
        TOMLValue? value = table.entry(key);
        if (value != null) { members.set(key, dumpValue(value)); }
    }
    return members;
}

int main(Vector<string> args) {
    try {
        TOMLTable root = TOMLDocument.load(args.get(0));
        print(dumpTable(root).stringify());
    } catch (string error) {
        print(f"ERROR\\t{error}");
    }
    return 0;
}
"""

SPEC_DOCUMENT = """# This is a TOML document

title = "TOML Example"

[owner]
name = "Tom Preston-Werner"
dob = 1979-05-27T07:32:00-08:00

[database]
enabled = true
ports = [ 8000, 8001, 8002 ]
data = [ ["delta", "phi"], [3.14] ]
temp_targets = { cpu = 79.5, case = 72.0 }

[servers]

[servers.alpha]
ip = "10.0.0.1"
role = "frontend"

[servers.beta]
ip = "10.0.0.2"
role = "backend"
"""

VALID = {
    "spec-example": SPEC_DOCUMENT,
    "empty": "",
    "comments-only": "# nothing\n   # here\n\n",
    "crlf": 'a = 1\r\nb = "two"\r\n[c]\r\nd = [\r\n  3,\r\n]\r\n',
    "keys": 'key = "value"\nbare_key = 1\nbare-key = 2\n1234 = 3\n"127.0.0.1" = "value"\n'
    '"character encoding" = "value"\n"ʎǝʞ" = "value"\n\'key2\' = "value"\n\'quoted "value"\' = "value"\n'
    '"" = "blank"\n',
    "dotted-keys": 'name = "Orange"\nphysical.color = "orange"\nphysical.shape = "round"\nsite."google.com" = true\n'
    'fruit . flavor = "banana"\n3.14159 = "pi"\n',
    "strings": 'str1 = "I\'m a string. \\"You can quote me\\". Name\\tJos\\u00E9\\nLocation\\tSF."\n'
    'str2 = """\nRoses are red\nViolets are blue"""\n'
    'str3 = """\\\n       The quick brown \\\n\n\n       fox jumps over \\\n         the lazy dog.\\\n       """\n'
    'str4 = """Here are two quotation marks: "". Simple enough."""\n'
    'str5 = """Here are three quotation marks: ""\\"."""\n'
    'str6 = """Here are fifteen quotation marks: ""\\"""\\"""\\"""\\"""\\"."""\n'
    'str7 = """"This," she said, "is just a pointless statement.""""\n'
    "winpath = 'C:\\Users\\nodejs\\templates'\n"
    "quoted = 'Tom \"Dubs\" Preston-Werner'\n"
    "regex = '<\\i\\c*\\s*>'\n"
    "lines = '''\nThe first newline is\ntrimmed in raw strings.\n   All other whitespace\n   is preserved.\n'''\n"
    'quot15 = \'\'\'Here are fifteen quotation marks: """""""""""""""\'\'\'\n'
    "apos15 = \"Here are fifteen apostrophes: '''''''''''''''\"\n"
    "str = ''''That,' she said, 'is still pointless.''''\n"
    'emoji = "\\U0001F600 \\u00e9 é"\n'
    'tab = "a\tb"\n',
    "integers": "int1 = +99\nint2 = 42\nint3 = 0\nint4 = -17\nint5 = 1_000\nint6 = 5_349_221\nint7 = 53_49_221\n"
    "int8 = 1_2_3_4_5\nhex1 = 0xDEADBEEF\nhex2 = 0xdeadbeef\nhex3 = 0xdead_beef\noct1 = 0o01234567\noct2 = 0o755\n"
    "bin1 = 0b11010110\nzero1 = -0\nzero2 = +0\nmax = 9223372036854775807\nmin = -9223372036854775808\n",
    "floats": "flt1 = +1.0\nflt2 = 3.1415\nflt3 = -0.01\nflt4 = 5e+22\nflt5 = 1e06\nflt6 = -2E-2\nflt7 = 6.626e-34\n"
    "flt8 = 224_617.445_991_228\nsf1 = inf\nsf2 = +inf\nsf3 = -inf\nsf4 = nan\nsf5 = +nan\nsf6 = -nan\n"
    "nz = -0.0\npz = +0.0\nexp0 = 1e-0_1\nbig = 1.7976931348623157e308\n",
    "booleans": "bool1 = true\nbool2 = false\n",
    "datetimes": "odt1 = 1979-05-27T07:32:00Z\nodt2 = 1979-05-27T00:32:00-07:00\n"
    "odt3 = 1979-05-27T00:32:00.999999-07:00\nodt4 = 1979-05-27 07:32:00Z\nodt5 = 1979-05-27t07:32:00z\n"
    "ldt1 = 1979-05-27T07:32:00\nldt2 = 1979-05-27T00:32:00.999999\nld1 = 1979-05-27\nleap = 2024-02-29\n"
    "lt1 = 07:32:00\nlt2 = 00:32:00.999999\n",
    "arrays": 'integers = [ 1, 2, 3 ]\ncolors = [ "red", "yellow", "green" ]\n'
    'nested_arrays_of_ints = [ [ 1, 2 ], [3, 4, 5] ]\nnested_mixed_array = [ [ 1, 2 ], ["a", "b", "c"] ]\n'
    "string_array = [ \"all\", 'strings', \"\"\"are the same\"\"\", '''type''' ]\n"
    "numbers = [ 0.1, 0.2, 0.5, 1, 2, 5 ]\n"
    'contributors = [\n  "Foo Bar <foo@example.com>",\n  { name = "Baz Qux", email = "bazqux@example.com", '
    'url = "https://example.com/bazqux" }\n]\n'
    "integers2 = [\n  1, 2, 3\n]\nintegers3 = [\n  1,\n  2, # this is ok\n]\nempty = [ ]\nnested_empty = [[], [[]]]\n",
    "tables": '[table-1]\nkey1 = "some string"\nkey2 = 123\n\n[table-2]\nkey1 = "another string"\nkey2 = 456\n'
    '[dog."tater.man"]\ntype.name = "pug"\n[a.b.c]\n[ d.e.f ]\n[ g .  h  . i ]\n[ j . "ʞ" . \'l\' ]\n'
    "[x.y.z.w]\n[x]\n",
    "dotted-tables": '[fruit]\napple.color = "red"\napple.taste.sweet = true\n[fruit.apple.texture]\nsmooth = true\n',
    "inline-tables": 'name = { first = "Tom", last = "Preston-Werner" }\npoint = { x = 1, y = 2 }\n'
    'animal = { type.name = "pug" }\nempty = {}\nnested = { a = { b = [1, { c = 2 }] } }\n',
    "array-of-tables": '[[products]]\nname = "Hammer"\nsku = 738594937\n\n[[products]]  # empty table within the array\n\n'
    '[[products]]\nname = "Nail"\nsku = 284758393\n\ncolor = "gray"\n',
    "nested-array-of-tables": '[[fruits]]\nname = "apple"\n\n[fruits.physical]  # subtable\ncolor = "red"\n'
    'shape = "round"\n\n[[fruits.varieties]]  # nested array of tables\nname = "red delicious"\n\n'
    '[[fruits.varieties]]\nname = "granny smith"\n\n\n[[fruits]]\nname = "banana"\n\n[[fruits.varieties]]\n'
    'name = "plantain"\n',
    "whitespace": '\t key\t=\t"value"\t# comment\n[ section ]\t\n  inner =   [ 1 ,2 ]  \n',
    "utf8-bom": '\ufeffa = "b"\n',
}

INVALID = {
    "duplicate-key": "name = 'Tom'\nname = 'Pradyun'\n",
    "duplicate-dotted": 'spelling = "favorite"\n"spelling" = "favourite"\n',
    "table-twice": "[fruit]\napple = 'red'\n\n[fruit]\norange = 'orange'\n",
    "table-over-value": "[fruit]\napple = 'red'\n\n[fruit.apple]\ntexture = 'smooth'\n",
    "header-over-dotted": '[fruit]\napple.color = "red"\napple.taste.sweet = true\n[fruit.apple]\n',
    "dotted-over-header": "[a.b.c]\n  z = 9\n[a]\n  b.c.t = 'x'\n",
    "dotted-into-value": "a = 1\na.b = 2\n",
    "extend-inline": "[product]\ntype = { name = 'Nail' }\ntype.edible = false\n",
    "header-into-inline": "[product]\ntype = { name = 'Nail' }\n[product.type.extra]\n",
    "array-table-over-static": "fruits = []\n[[fruits]]\n",
    "table-over-array-table": "[[fruits]]\nname = 'apple'\n[fruits]\n",
    "leading-zero": "x = 012\n",
    "leading-zero-float": "x = 03.14\n",
    "trailing-underscore": "x = 1_\n",
    "double-underscore": "x = 1__000\n",
    "signed-hex": "x = +0xFF\n",
    "uppercase-prefix": "x = 0XFF\n",
    "bad-octal": "x = 0o8\n",
    "float-no-leading": "x = .7\n",
    "float-no-trailing": "x = 7.\n",
    "float-exponent-only": "x = 3.e+20\n",
    "float-empty-exponent": "x = 1e\n",
    "no-value": "key =\n",
    "no-equals": "key\n",
    "no-key": "= 1\n",
    "two-on-a-line": "first = 'Tom' last = 'Preston-Werner'\n",
    "after-header": "[a] b = 1\n",
    "unclosed-header": "[a\n",
    "unclosed-array-table": "[[a]\n",
    "unterminated-string": 'a = "open\n',
    "unterminated-multiline": 'a = """open\n',
    "invalid-escape": 'a = "\\q"\n',
    "short-unicode": 'a = "\\u12"\n',
    "surrogate": 'a = "\\uD800"\n',
    "newline-in-literal": "a = 'one\ntwo'\n",
    "control-in-string": 'a = "bell\x07"\n',
    "control-in-comment": "a = 1 # bell\x07\n",
    "array-missing-comma": "a = [1 2]\n",
    "array-unclosed": "a = [1, 2\n",
    "inline-unclosed": "a = { b = 1\n",
    "bad-month": "d = 1979-13-01\n",
    "bad-day": "d = 2023-02-29\n",
    "bad-hour": "t = 25:00:00\n",
    "bad-offset": "d = 1979-05-27T07:32:00+25:00\n",
    "time-offset": "t = 07:32:00Z\n",
    "bare-word": "a = yes\n",
    "true-suffix": "a = truex\n",
    "multiline-key": '"""key""" = 1\n',
}

# TOML 1.0 requires an error for an integer outside 64 bits; tomllib keeps
# Python's unbounded int, so only btrc is held to these.
OUT_OF_RANGE = {
    "overflow": "x = 9223372036854775808\n",
    "underflow": "x = -9223372036854775809\n",
    "hex-overflow": "x = 0x8000000000000000\n",
}


def _tagged(value):
    if isinstance(value, bool):
        return {"type": "bool", "value": "true" if value else "false"}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    if isinstance(value, str):
        return {"type": "string", "value": value}
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return {"type": "datetime", "value": value}
    if isinstance(value, list):
        return [_tagged(item) for item in value]
    return {key: _tagged(item) for key, item in value.items()}


def _datetime(text: str):
    normalized = text.replace("t", "T").replace("z", "Z")
    if ":" not in normalized:
        return datetime.date.fromisoformat(normalized)
    if "-" not in normalized[:5]:
        return datetime.time.fromisoformat(normalized)
    return datetime.datetime.fromisoformat(normalized.replace(" ", "T", 1))


def _same(expected, actual, path: str) -> None:
    if isinstance(expected, list):
        assert isinstance(actual, list) and len(actual) == len(expected), (path, expected, actual)
        for index, (left, right) in enumerate(zip(expected, actual, strict=True)):
            _same(left, right, f"{path}[{index}]")
        return
    if set(expected) != {"type", "value"} or not isinstance(expected.get("type"), str):
        assert isinstance(actual, dict), (path, actual)
        assert list(actual) == list(expected), (path, list(expected), list(actual))
        for key in expected:
            _same(expected[key], actual[key], f"{path}.{key}")
        return
    assert actual.get("type") == expected["type"], (path, expected, actual)
    if expected["type"] == "float":
        number = float(actual["value"])
        if math.isnan(expected["value"]):
            assert math.isnan(number), (path, actual)
        else:
            assert number == expected["value"] and math.copysign(1.0, number) == math.copysign(
                1.0, expected["value"]
            ), (path, expected, actual)
    elif expected["type"] == "datetime":
        assert _datetime(actual["value"]) == expected["value"], (path, expected, actual)
    else:
        assert actual["value"] == expected["value"], (path, expected, actual)


@pytest.fixture(scope="module")
def dumper(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if not HOST_C_COMPILERS:
        pytest.skip("requires a hosted C11 compiler")
    directory = tmp_path_factory.mktemp("toml-document")
    result = Compiler().compile(DUMPER, "toml_dumper.btrc", CompilerOptions(use_cache=False))
    assert result.failure is None, result.failure
    assert result.analyzed is None or not result.analyzed.errors, result.analyzed.errors
    source = directory / "dumper.c"
    source.write_text(result.c_source)
    executable = directory / "dumper"
    flags = ["-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-O1"]
    build = subprocess.run(
        [HOST_C_COMPILERS[0], *flags, str(source), "-pthread", "-lm", "-o", str(executable)],
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    assert build.returncode == 0, build.stderr
    return executable


def _load(dumper: Path, directory: Path, name: str, text: str) -> tuple[Path, str]:
    path = directory / f"{name}.toml"
    path.write_bytes(text.encode("utf-8"))
    run = subprocess.run([str(dumper), str(path)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert run.returncode == 0, run.stderr
    return path, run.stdout.rstrip("\n")


@pytest.mark.parametrize("name", sorted(VALID))
def test_valid_document_matches_tomllib(dumper: Path, tmp_path: Path, name: str) -> None:
    text = VALID[name]
    _, output = _load(dumper, tmp_path, name, text)
    assert not output.startswith("ERROR"), output
    _same(_tagged(tomllib.loads(text.removeprefix("\ufeff"))), json.loads(output), "<root>")


@pytest.mark.parametrize("name", sorted(INVALID))
def test_invalid_document_is_refused_with_its_line(dumper: Path, tmp_path: Path, name: str) -> None:
    text = INVALID[name]
    with pytest.raises(tomllib.TOMLDecodeError):
        tomllib.loads(text)
    path, output = _load(dumper, tmp_path, name, text)
    assert output.startswith(f"ERROR\t{path}:"), output


@pytest.mark.parametrize("name", sorted(OUT_OF_RANGE))
def test_integer_outside_64_bits_is_refused(dumper: Path, tmp_path: Path, name: str) -> None:
    path, output = _load(dumper, tmp_path, name, OUT_OF_RANGE[name])
    assert output.startswith(f"ERROR\t{path}:1: ") and output.endswith("does not fit a 64-bit integer"), output
