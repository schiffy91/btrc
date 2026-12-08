"""Dual-compiler parity proofs for private access in arrow lambdas and ternary non-null narrowing."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from tests.harness.toolchains import HOST_C_COMPILERS

REPOSITORY = Path(__file__).resolve().parents[3]


def _reference(
    source: Path,
    output: Path,
    cache: Path,
    extra_args: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(source),
            "--no-cache",
            *extra_args,
            "-o",
            str(output),
        ],
        cwd=REPOSITORY,
        env={**os.environ, "BTRC_CACHE_DIR": str(cache)},
        capture_output=True,
        text=True,
        timeout=120,
    )


def _selfhost(
    compiler: Path,
    source: Path,
    output: Path,
    extra_args: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(compiler), str(source), "--no-cache", *extra_args, "-o", str(output)],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=120,
    )


def _compile_and_run_c11(c_path: Path, exe_path: Path) -> str:
    compiler = HOST_C_COMPILERS[0]
    build = subprocess.run(
        [
            compiler,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(c_path),
            "-o",
            str(exe_path),
            "-lm",
            "-lpthread",
        ],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert build.returncode == 0, f"C11 build failed:\n{build.stderr}"
    run = subprocess.run([str(exe_path)], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, f"program exited {run.returncode}:\nstdout={run.stdout}\nstderr={run.stderr}"
    return run.stdout


def _assert_parity_compile_and_run(
    semantic_btrcc: Path,
    tmp_path: Path,
    source_text: str,
    *,
    expected_stdout: str,
    check_byte_identical: bool = True,
) -> None:
    tmp_path.mkdir(parents=True, exist_ok=True)
    source = tmp_path / "Case.btrc"
    source.write_text(source_text)
    ref_c = tmp_path / "Ref.c"
    self_c = tmp_path / "Self.c"
    ref = _reference(source, ref_c, tmp_path / "ref-cache")
    selfhost = _selfhost(semantic_btrcc, source, self_c)
    assert ref.returncode == 0, f"reference compiler failed:\n{ref.stderr}"
    assert selfhost.returncode == 0, f"self-hosted compiler failed:\n{selfhost.stderr}"
    ref_code = ref_c.read_text()
    self_code = self_c.read_text()
    if check_byte_identical:
        assert ref_code == self_code, "reference and self-hosted C output diverged"
    ref_out = _compile_and_run_c11(ref_c, tmp_path / "ref_bin")
    self_out = _compile_and_run_c11(self_c, tmp_path / "self_bin")
    assert ref_out == self_out == expected_stdout


def _assert_parity_error(
    semantic_btrcc: Path,
    tmp_path: Path,
    source_text: str,
    expected_diagnostic: str,
) -> None:
    tmp_path.mkdir(parents=True, exist_ok=True)
    source = tmp_path / "Bad.btrc"
    source.write_text(source_text)
    ref = _reference(source, tmp_path / "Ref.c", tmp_path / "ref-cache")
    selfhost = _selfhost(semantic_btrcc, source, tmp_path / "Self.c")
    assert ref.returncode != 0, "reference compiler unexpectedly succeeded"
    assert selfhost.returncode != 0, "self-hosted compiler unexpectedly succeeded"
    assert expected_diagnostic in ref.stderr, f"reference stderr missing {expected_diagnostic!r}:\n{ref.stderr}"
    assert expected_diagnostic in selfhost.stderr, (
        f"self-hosted stderr missing {expected_diagnostic!r}:\n{selfhost.stderr}"
    )


def test_arrow_lambda_private_member_access_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    source = """
interface IQAAction {
    void run();
}

interface IStringProvider {
    string provide();
}

interface IIntProvider {
    int get();
}

int applyVault(Vault v, CFunction<int, Vault> fn) {
    return fn(v);
}

class SecretToken {
    private int _code;

    private SecretToken(int code) {
        self._code = code;
    }

    private int doubled() {
        return self._code * 2;
    }

    class IIntProvider makeFactory(int seed) {
        return () => {
            SecretToken tok = SecretToken(seed);
            return tok.doubled();
        };
    }
}

class GenericVault<T> {
    private T _item;

    public GenericVault(T item) {
        self._item = item;
    }

    private T readItem() {
        return self._item;
    }

    public IIntProvider makeReader(CFunction<int, T> toInt) {
        return () => toInt(self.readItem());
    }
}

class Vault {
    private class int _staticBias = 100;
    private int _secret;
    private string _label;

    public Vault(int secret, string label) {
        self._secret = secret;
        self._label = label;
    }

    private class int staticOffset() {
        return Vault._staticBias + 5;
    }

    private int secretProp {
        get { return self._secret * 3; }
        set { self._secret = value; }
    }

    private int helper(int delta) {
        return self._secret + delta;
    }

    public IQAAction makeMutator(int step) {
        return () => {
            self._secret = self.helper(step);
        };
    }

    public IStringProvider makeLabelProvider() {
        return () => self._label;
    }

    public IQAAction makeNestedAction(int a, int b) {
        return () => {
            IQAAction inner = () => {
                self._secret = self.helper(a);
            };
            inner.run();
            IStringProvider tag = () => f"{self._label}:{self._secret + b}";
            self._label = tag.provide();
        };
    }

    public IIntProvider makeMixedCFunctionAndSam() {
        return () => {
            int viaCfn = applyVault(self, (v) => v._secret + v.helper(2));
            int viaLocal = (() => self.secretProp + Vault.staticOffset())();
            return viaCfn + viaLocal;
        };
    }

    public IIntProvider makePeerReader(Vault other) {
        return () => other._secret + other.helper(1);
    }

    public int runLocalClosure() {
        var f = () => self.helper(4) + self._secret;
        return f();
    }

    public int readSecret() {
        return self._secret;
    }

    public string readLabel() {
        return self._label;
    }
}

int main() {
    Vault v = Vault(10, "ok");
    IQAAction mut = v.makeMutator(7);
    mut.run();
    IStringProvider lbl = v.makeLabelProvider();
    string firstLabel = lbl.provide();

    IQAAction nested = v.makeNestedAction(3, 1);
    nested.run();

    IIntProvider mixed = v.makeMixedCFunctionAndSam();
    int mixedVal = mixed.get();

    Vault peer = Vault(4, "peer");
    IIntProvider peerReader = v.makePeerReader(peer);
    int peerVal = peerReader.get();

    int localClosure = v.runLocalClosure();

    IIntProvider tokenFactory = SecretToken.makeFactory(21);
    int tokVal = tokenFactory.get();

    GenericVault<int> gv = GenericVault(33);
    IIntProvider gvReader = gv.makeReader((x) => x + 9);
    int gvVal = gvReader.get();

    print(f"s={v.readSecret()}|l0={firstLabel}|l1={v.readLabel()}|mix={mixedVal}|peer={peerVal}|loc={localClosure}|tok={tokVal}|gv={gvVal}");
    return 0;
}
"""
    _assert_parity_compile_and_run(
        semantic_btrcc,
        tmp_path,
        source,
        expected_stdout="s=20|l0=ok|l1=ok:21|mix=207|peer=9|loc=44|tok=42|gv=42\n",
    )


def test_unrelated_class_and_toplevel_lambda_cannot_access_private_members_parity(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    base_decls = """
interface IQAAction {
    void run();
}

class Vault {
    private int _secret = 7;
    public Vault() {}
    private int helper() { return self._secret; }
}

class SecretBox {
    private int _x;
    private SecretBox(int x) { self._x = x; }
}
"""

    unrelated_field = (
        base_decls
        + """
class Outsider {
    public Outsider() {}
    public IQAAction peek(Vault v) {
        return () => { int x = v._secret; };
    }
}
int main() { Outsider().peek(Vault()).run(); return 0; }
"""
    )
    _assert_parity_error(
        semantic_btrcc,
        tmp_path / "unrelated_field",
        unrelated_field,
        "Cannot access private field '_secret' of class 'Vault'",
    )

    unrelated_method = (
        base_decls
        + """
class Outsider {
    public Outsider() {}
    public IQAAction callHidden(Vault v) {
        return () => { int x = v.helper(); };
    }
}
int main() { Outsider().callHidden(Vault()).run(); return 0; }
"""
    )
    _assert_parity_error(
        semantic_btrcc,
        tmp_path / "unrelated_method",
        unrelated_method,
        "Cannot access private method 'helper' of class 'Vault'",
    )

    toplevel_lambda = (
        base_decls
        + """
int main() {
    Vault v = Vault();
    IQAAction a = () => { int x = v._secret; };
    a.run();
    return 0;
}
"""
    )
    _assert_parity_error(
        semantic_btrcc,
        tmp_path / "toplevel_lambda",
        toplevel_lambda,
        "Cannot access private field '_secret' of class 'Vault'",
    )

    subclass_lambda = (
        base_decls
        + """
class ChildVault extends Vault {
    public ChildVault() { super(); }
    public IQAAction steal() {
        return () => { int x = self._secret; };
    }
}
int main() { ChildVault().steal().run(); return 0; }
"""
    )
    _assert_parity_error(
        semantic_btrcc,
        tmp_path / "subclass_lambda",
        subclass_lambda,
        "Cannot access private field '_secret' of class 'Vault'",
    )

    private_ctor = (
        base_decls
        + """
class Outsider {
    public Outsider() {}
    public IQAAction forge() {
        return () => { SecretBox b = SecretBox(1); };
    }
}
int main() { Outsider().forge().run(); return 0; }
"""
    )
    _assert_parity_error(
        semantic_btrcc,
        tmp_path / "private_ctor",
        private_ctor,
        "Cannot call private constructor of class 'SecretBox'",
    )


def test_ternary_nonnull_narrowing_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    source = """
interface IStringProvider {
    string provide();
}

class Widget {
    public string name;
    public int score;

    public Widget(string name, int score) {
        self.name = name;
        self.score = score;
    }

    public string describe() {
        return f"{self.name}({self.score})";
    }
}

class SpecialWidget extends Widget {
    public SpecialWidget(string name, int score) { super(name, score); }
}

class Holder {
    public Widget? item;

    public Holder(Widget? item) {
        self.item = item;
    }

    public string pickSelfField(Widget fallback) {
        var chosen = self.item != null ? self.item : fallback;
        var chosenEq = self.item == null ? fallback : self.item;
        return f"{chosen.name}/{chosenEq.name}";
    }
}

Widget? maybeWidget(bool present, string name, int score) {
    if (present) { return Widget(name, score); }
    return null;
}

string? maybeText(bool present, string value) {
    if (present) { return value; }
    return null;
}

string runProvider(IStringProvider p) {
    return p.provide();
}

int main() {
    Widget fallback = Widget("fb", 0);
    Widget? some = maybeWidget(true, "alpha", 5);
    Widget? none = maybeWidget(false, "never", 0);

    // Direct != null and == null narrowing into explicit non-null and var.
    Widget explicitNe = some != null ? some : fallback;
    Widget explicitEq = none == null ? fallback : none;
    var narrowedNe = some != null ? some : fallback;
    var narrowedEq = some == null ? fallback : some;
    var reversedNe = null != some ? some : fallback;
    var reversedEq = null == none ? fallback : none;
    var negatedNe = !(some == null) ? some : fallback;
    var negatedEq = !(none != null) ? fallback : none;

    // Member access directly on the narrowed ternary result and inside the guarded branch.
    string directMember = (some != null ? some : fallback).name;
    string branchAccess = some != null ? some.name : "none";
    string branchAccessEq = some == null ? "none" : some.describe();

    // Compound conditions with && and ||.
    Widget? low = maybeWidget(true, "low", -1);
    var compoundAnd = some != null && some.score > 0 ? some : fallback;
    var compoundAndLow = low != null && low.score > 0 ? low : fallback;
    var compoundOr = some == null || some.score <= 0 ? fallback : some;

    // Nested ternaries and outer-to-inner narrowing propagation.
    Widget? second = maybeWidget(true, "beta", 9);
    var nestedChain = none != null ? none : (second != null ? second : fallback);
    var nestedEq = none == null ? (second == null ? fallback : second) : none;
    var outerPropagated = some != null ? (some.score > 10 ? fallback : some) : fallback;

    // Holder field path narrowing.
    Holder h = Holder(second);
    string fieldNarrowed = h.pickSelfField(fallback);

    // Nullable string narrowing.
    string? sSome = maybeText(true, "hello");
    string? sNone = maybeText(false, "x");
    var strNe = sSome != null ? sSome : "empty";
    var strEq = sNone == null ? "empty" : sNone;

    // Nullable local initialized from narrowed ternary is proved non-null.
    Widget? provedLocal = some != null ? some : fallback;
    string provedName = provedLocal.name;

    // SAM lambda capturing a var inferred from a narrowed ternary.
    string capturedName = runProvider(() => narrowedNe.name);

    // Subclass narrowing to base class.
    SpecialWidget? sub = SpecialWidget("spec", 11);
    var baseNarrowed = sub != null ? sub : fallback;

    print(
        f"{explicitNe.name},{explicitEq.name},{narrowedNe.name},{narrowedEq.name},"
        + f"{reversedNe.name},{reversedEq.name},{negatedNe.name},{negatedEq.name},"
        + f"{directMember},{branchAccess},{branchAccessEq},"
        + f"{compoundAnd.name},{compoundAndLow.name},{compoundOr.name},"
        + f"{nestedChain.name},{nestedEq.name},{outerPropagated.name},"
        + f"{fieldNarrowed},{strNe}({strNe.length}),{strEq}({strEq.length}),"
        + f"{provedName},{capturedName},{baseNarrowed.describe()}"
    );
    return 0;
}
"""
    _assert_parity_compile_and_run(
        semantic_btrcc,
        tmp_path,
        source,
        expected_stdout=(
            "alpha,fb,alpha,alpha,alpha,fb,alpha,fb,"
            "alpha,alpha,alpha(5),"
            "alpha,fb,alpha,"
            "beta,beta,alpha,"
            "beta/beta,hello(5),empty(5),"
            "alpha,alpha,spec(11)\n"
        ),
    )


def test_ternary_unguarded_nullable_stays_nullable_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    prelude = """
class Widget {
    public string name;
    public Widget(string name) { self.name = name; }
}
"""

    var_wrong_branch = (
        prelude
        + """
string read(Widget? x, Widget fallback) {
    var y = x != null ? fallback : x;
    return y.name;
}
int main() { return 0; }
"""
    )
    _assert_parity_error(
        semantic_btrcc,
        tmp_path / "var_wrong_branch",
        var_wrong_branch,
        "Non-optional access '.name' on nullable type 'Widget?'",
    )

    store_wrong_branch = (
        prelude
        + """
Widget pick(Widget? x, Widget fallback) {
    Widget y = x != null ? fallback : x;
    return y;
}
int main() { return 0; }
"""
    )
    _assert_parity_error(
        semantic_btrcc,
        tmp_path / "store_wrong_branch",
        store_wrong_branch,
        "Possibly-null value stored in non-nullable variable 'y' of type 'Widget'",
    )

    direct_member_wrong_branch = (
        prelude
        + """
string read(Widget? x, Widget fallback) {
    return (x != null ? fallback : x).name;
}
int main() { return 0; }
"""
    )
    _assert_parity_error(
        semantic_btrcc,
        tmp_path / "direct_member_wrong_branch",
        direct_member_wrong_branch,
        "Non-optional access '.name' on nullable type 'Widget?'",
    )

    eq_wrong_branch = (
        prelude
        + """
string read(Widget? x, Widget fallback) {
    var y = x == null ? x : fallback;
    return y.name;
}
int main() { return 0; }
"""
    )
    _assert_parity_error(
        semantic_btrcc,
        tmp_path / "eq_wrong_branch",
        eq_wrong_branch,
        "Non-optional access '.name' on nullable type 'Widget?'",
    )

    member_in_unguarded_arm = (
        prelude
        + """
string read(Widget? x) {
    return x != null ? "ok" : x.name;
}
int main() { return 0; }
"""
    )
    _assert_parity_error(
        semantic_btrcc,
        tmp_path / "member_in_unguarded_arm",
        member_in_unguarded_arm,
        "Non-optional access '.name' on nullable type 'Widget?'",
    )

    unrelated_flag = (
        prelude
        + """
string read(bool flag, Widget? x, Widget fallback) {
    var y = flag ? fallback : x;
    return y.name;
}
int main() { return 0; }
"""
    )
    _assert_parity_error(
        semantic_btrcc,
        tmp_path / "unrelated_flag",
        unrelated_flag,
        "Non-optional access '.name' on nullable type 'Widget?'",
    )
