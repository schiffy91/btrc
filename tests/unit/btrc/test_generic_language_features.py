"""Dual-compiler executable, parity, and safety contracts for issue #254.

Covers generic class inheritance, static fields and properties on ordinary and
generic classes, static methods on generic classes, lambdas inside generic
declarations, and spawn expressions inside generic declarations.
"""

from __future__ import annotations

import difflib
import os
import sys
from pathlib import Path

import pytest

from tests.unit.btrc.runtime_ownership_harness import require_sanitizers, sanitized_build_and_run
from tests.unit.btrc.selfhost_snippet_harness import CC, REPO, run_in_repo, strict_build_and_run

COMPILER_ENV = {**os.environ, "BTRC_HOME": str(REPO / "src")}


def _compile_both_same_path(
    compiler: Path,
    tmp_path: Path,
    source: str,
    *,
    strict_imports: bool = True,
    no_stdlib: bool = False,
) -> tuple[tuple[int, str, str], tuple[int, str, str], Path, Path]:
    program = tmp_path / "Main.btrc"
    program.write_text(source)
    py_c = tmp_path / "reference.c"
    cc_c = tmp_path / "selfhost.c"

    flags = ["--strict-imports"] if strict_imports else []
    if no_stdlib:
        flags.append("--no-stdlib")

    py_res = run_in_repo(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            *flags,
            "--no-cache",
            str(program),
            "-o",
            str(py_c),
        ],
        env={**COMPILER_ENV, "BTRC_CACHE_DIR": str(tmp_path / "py-cache")},
        timeout=120,
    )
    cc_res = run_in_repo(
        [str(compiler), *flags, str(program)],
        env=COMPILER_ENV,
        timeout=120,
    )
    if cc_res.returncode == 0:
        cc_c.write_text(cc_res.stdout)
    py_text = py_c.read_text() if py_res.returncode == 0 and py_c.exists() else ""
    cc_text = cc_res.stdout
    return (
        (py_res.returncode, py_text, py_res.stderr),
        (cc_res.returncode, cc_text, cc_res.stderr),
        py_c,
        cc_c,
    )


def _first_error_message(stderr: str) -> str:
    for line in stderr.splitlines():
        if "error:" in line:
            return line.split("error:", 1)[1].strip()
    return stderr.strip()


POSITIVE_PARITY_CASES = [
    pytest.param(
        """
        class Base {
            public int baseTag;
            public int count { get; set; }
            public Base(int tag) {
                self.baseTag = tag;
                self.count = tag * 2;
            }
            public int describe() { return self.baseTag; }
        }

        class Box<T> extends Base {
            public T value;
            public T prop { get; set; }
            public Box(int tag, T value) {
                super(tag);
                self.value = value;
                self.prop = value;
            }
            public override int describe() { return super.describe() + 10; }
        }

        class TaggedBox<U> extends Box<U> {
            public string label;
            public TaggedBox(int tag, U value, string label) {
                super(tag, value);
                self.label = label;
            }
            public override int describe() { return super.describe() + 100; }
        }

        class IntSub extends Box<int> {
            public IntSub(int tag, int value) { super(tag, value); }
            public override int describe() { return super.describe() + 1000; }
        }

        int main() {
            TaggedBox<string> tb = new TaggedBox<string>(5, "hello", "lbl");
            Box<string> upBox = tb;
            Base upBase = tb;
            IntSub isub = new IntSub(7, 99);
            Box<int> upIntBox = isub;
            if (upBase.baseTag != 5 || upBase.count != 10) { return 1; }
            if (upBox.value != "hello" || upBox.prop != "hello") { return 2; }
            if (tb.describe() != 115 || upBox.describe() != 15 || upBase.describe() != 5) { return 3; }
            if (isub.value != 99 || upIntBox.value != 99 || isub.describe() != 1017) { return 4; }
            if (upBox != tb || !(tb == upBox) || upIntBox != isub) { return 5; }
            return 0;
        }
        """,
        id="generic-inheritance-concrete-and-param",
    ),
    pytest.param(
        """
        interface Describable {
            string describe();
        }

        class Pair<A, B> implements Describable {
            public A first;
            public B second;
            public Pair(A a, B b) {
                self.first = a;
                self.second = b;
            }
            public string describe() { return f"{self.first}:{self.second}"; }
        }

        class Flip<X, Y> extends Pair<Y, X> {
            public int tag;
            public Flip(X x, Y y, int tag) {
                super(y, x);
                self.tag = tag;
            }
            public override string describe() { return f"{super.describe()}#{self.tag}"; }
        }

        int main() {
            Flip<string, int> fl = new Flip<string, int>("hi", 42, 7);
            Pair<int, string> up = fl;
            Describable iface = fl;
            if (up.first != 42 || up.second != "hi") { return 1; }
            if (up != fl || !(fl == up)) { return 2; }
            if (fl.describe() != "42:hi#7") { return 3; }
            if (iface.describe() != "42:hi#7") { return 4; }
            return 0;
        }
        """,
        id="generic-inheritance-remapped-and-interface",
    ),
    pytest.param(
        """
        class Root {
            public int baseId;
            public int rootProp { get; set; }
            public Root(int id) {
                self.baseId = id;
                self.rootProp = id * 10;
            }
            public int score() { return self.baseId; }
        }

        class Mid<T> extends Root {
            public T payload;
            public T midProp { get; set; }
            public Mid(int id, T p) {
                super(id);
                self.payload = p;
                self.midProp = p;
            }
            public override int score() { return super.score() + 100; }
            public U pick<U>(U u) { return u; }
        }

        class Leaf<U> extends Mid<U> {
            public int bonus;
            public Leaf(int id, U p, int b) {
                super(id, p);
                self.bonus = b;
            }
            public override int score() { return super.score() + self.bonus; }
        }

        class FinalLeaf extends Leaf<string> {
            public FinalLeaf(int id, string s, int b) { super(id, s, b); }
            public override int score() { return super.score() + 1; }
        }

        int main() {
            FinalLeaf f = new FinalLeaf(3, "ok", 20);
            Leaf<string> l = f;
            Mid<string> m = f;
            Root r = f;
            if (r.baseId != 3 || r.rootProp != 30) { return 1; }
            if (m.payload != "ok" || m.midProp != "ok") { return 2; }
            if (l.score() != 123 || f.score() != 124 || m.score() != 103) { return 3; }
            if (f.pick(99) != 99) { return 4; }
            return 0;
        }
        """,
        id="generic-inheritance-four-tier-and-inherited-generic-method",
    ),
    pytest.param(
        """
        class Log {
            public class int destroyed = 0;
        }

        class NodeBase<T> {
            public T label;
            public NodeBase<T>? peer;
            public NodeBase(T label) {
                self.label = label;
                self.peer = null;
            }
            public void __del__() { Log.destroyed += 1; }
        }

        class LeafNode<U> extends NodeBase<U> {
            public int code;
            public LeafNode(U label, int code) {
                super(label);
                self.code = code;
            }
        }

        class IntNode extends NodeBase<int> {
            public IntNode(int n) { super(n); }
        }

        void makeCycles() {
            LeafNode<string> a = new LeafNode<string>("a", 1);
            LeafNode<string> b = new LeafNode<string>("b", 2);
            a.peer = b;
            b.peer = a;
            IntNode c = new IntNode(10);
            IntNode d = new IntNode(20);
            c.peer = d;
            d.peer = c;
        }

        int main() {
            makeCycles();
            if (Log.destroyed != 4) { return 1; }
            return 0;
        }
        """,
        id="generic-inheritance-arc-destructors-and-cycles",
    ),
    pytest.param(
        """
        class GlobalConfig {
            public class int scale { get; set; }
            private class string rawName = "";
            public class string name {
                get { return GlobalConfig.rawName; }
                set { GlobalConfig.rawName = value; }
            }
        }

        class Store<T> {
            public class int hits = 0;
            public class T current { get; set; }
            public class int halfCustom {
                get;
                set { Store<T>.halfCustom = value * 2; }
            }
            public T value;
            public Store(T v) {
                self.value = v;
                Store<T>.hits += 1;
                Store<T>.current = v;
            }
        }

        int main() {
            GlobalConfig.scale = 5;
            GlobalConfig.scale += 3;
            GlobalConfig.name = "first";
            GlobalConfig.name = "second";
            if (GlobalConfig.scale != 8 || GlobalConfig.name != "second") { return 1; }

            Store<int> si1 = new Store<int>(10);
            Store<int> si2 = new Store<int>(20);
            Store<string> ss = new Store<string>("alpha");
            Store<string>.current = "beta";
            Store<int>.halfCustom = 6;
            Store<string>.halfCustom = 9;

            if (Store<int>.hits != 2 || Store<string>.hits != 1) { return 2; }
            if (Store<int>.current != 20 || Store<string>.current != "beta") { return 3; }
            if (Store<int>.halfCustom != 12 || Store<string>.halfCustom != 18) { return 4; }
            if (si1.value != 10 || si2.value != 20 || ss.value != "alpha") { return 5; }
            return 0;
        }
        """,
        id="static-fields-and-properties-per-specialization",
    ),
    pytest.param(
        """
        class Box<T> {
            public T value;
            public Box(T v) { self.value = v; }
            public class Box<T> make(T v) { return new Box<T>(v); }
            public class Box<T> makeWithDefault(T v, int unused = 0) {
                (void)unused;
                return new Box<T>(v);
            }
            public class U pairPick<U>(T first, U second) {
                (void)first;
                return second;
            }
        }

        int main() {
            Box<int> a = Box<int>.make(42);
            Box<string> b = Box<string>.makeWithDefault("ok");
            __fn_ptr<Box<int>, int> ctorFn = Box<int>.make;
            Box<int> c = ctorFn(77);
            int pickedInt = Box<string>.pairPick("x", 88);
            string pickedStr = Box<int>.pairPick(1, "yes");
            if (a.value != 42 || b.value != "ok" || c.value != 77) { return 1; }
            if (pickedInt != 88 || pickedStr != "yes") { return 2; }
            return 0;
        }
        """,
        id="static-methods-and-function-values-on-generics",
    ),
    pytest.param(
        """
        class Runner<T> {
            public T seed;
            public Runner(T s) { self.seed = s; }

            public int compute(int k) {
                int nums[3] = {10, 20, 30};
                var outer = (int a) => {
                    var inner = int function(int b) {
                        int sum = 0;
                        for n in nums { sum += n; }
                        return sum + a + b;
                    };
                    return inner(k);
                };
                return outer(5);
            }

            public T echoTwice(T extra) {
                var fn = T function(T x) { return x; };
                var arrow = () => fn(self.seed);
                T a = arrow();
                if (a == self.seed) { return extra; }
                return self.seed;
            }

            public U transform<U>(U val) {
                var wrap = U function(U x) { return x; };
                var call = () => wrap(val);
                return call();
            }
        }

        int main() {
            Runner<int> ri = new Runner<int>(7);
            Runner<string> rs = new Runner<string>("alpha");
            if (ri.compute(1) != 66 || rs.compute(2) != 67) { return 1; }
            if (ri.echoTwice(9) != 9 || rs.echoTwice("beta") != "beta") { return 2; }
            if (ri.transform("hello") != "hello" || rs.transform(55) != 55) { return 3; }
            return 0;
        }
        """,
        id="lambdas-arrow-function-literal-nested-and-array-capture-in-generics",
    ),
    pytest.param(
        """
        void* rawWorker(void* arg) { return arg; }

        class Item {
            public int code;
            public Item(int code) { self.code = code; }
        }

        class Spawner<T> {
            public T item;
            public Spawner(T v) { self.item = v; }

            public T runSelf() {
                T copy = self.item;
                var th = spawn(() => copy);
                return th.join();
            }

            public U runMethod<U>(U val) {
                var th = spawn(() => val);
                return th.join();
            }

            public bool runRaw() {
                var th = spawn(rawWorker);
                void* r = th.join();
                return r == null;
            }
        }

        int main() {
            Spawner<int> si = new Spawner<int>(42);
            Spawner<string> ss = new Spawner<string>("hello");
            Spawner<Item> sm = new Spawner<Item>(new Item(7));
            if (si.runSelf() != 42) { return 1; }
            if (ss.runSelf() != "hello") { return 2; }
            if (sm.runSelf().code != 7) { return 3; }
            if (si.runMethod("world") != "world") { return 4; }
            if (ss.runMethod(99) != 99) { return 5; }
            (int, int) pair = si.runMethod((3, 4));
            if (pair._0 != 3 || pair._1 != 4) { return 6; }
            if (!si.runRaw()) { return 7; }
            return 0;
        }
        """,
        id="spawn-lambda-and-fnptr-inside-generics",
    ),
]


@pytest.mark.parametrize("source", POSITIVE_PARITY_CASES)
def test_generic_language_features_compile_strictly_run_and_match_c_output(
    semantic_btrcc: Path,
    tmp_path: Path,
    source: str,
) -> None:
    (py_rc, py_c, py_err), (cc_rc, cc_c, cc_err), py_path, cc_path = _compile_both_same_path(
        semantic_btrcc,
        tmp_path,
        source,
    )
    assert py_rc == 0, f"reference compiler failed:\n{py_err}"
    assert cc_rc == 0, f"self-hosted compiler failed:\n{cc_err}"
    if py_c != cc_c:
        diff = "\n".join(
            list(difflib.unified_diff(py_c.splitlines(), cc_c.splitlines(), "python", "btrcc", n=2, lineterm=""))[:60]
        )
        pytest.fail(f"generated C diverged between reference and self-hosted compiler:\n{diff}")
    strict_build_and_run(py_path, tmp_path / "reference-exe", optimization="-O2")
    strict_build_and_run(cc_path, tmp_path / "selfhost-exe", optimization="-O2")


def test_generic_arc_cycles_static_props_and_callables_pass_sanitizers(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    sanitizer = require_sanitizers(tmp_path)
    source = """
    class Log {
        public class int destroyed = 0;
    }

    class NodeBase<T> {
        public class T latest { get; set; }
        public T label;
        public NodeBase<T>? peer;
        public NodeBase(T label) {
            self.label = label;
            self.peer = null;
            NodeBase<T>.latest = label;
        }
        public void __del__() { Log.destroyed += 1; }
        public T echoViaLambda() {
            var fn = T function(T x) { return x; };
            var arrow = () => fn(self.label);
            return arrow();
        }
        public T echoViaSpawn() {
            T copy = self.label;
            var th = spawn(() => copy);
            return th.join();
        }
    }

    class LeafNode<U> extends NodeBase<U> {
        public LeafNode(U label) { super(label); }
    }

    void exercise() {
        LeafNode<string> a = new LeafNode<string>("alpha");
        LeafNode<string> b = new LeafNode<string>("beta");
        a.peer = b;
        b.peer = a;
        if (a.echoViaLambda() != "alpha") { exit(1); }
        if (b.echoViaSpawn() != "beta") { exit(2); }
        NodeBase<string>.latest = "cleared";
    }

    int main() {
        exercise();
        if (Log.destroyed != 2) { return 3; }
        if (NodeBase<string>.latest != "cleared") { return 4; }
        return 0;
    }
    """
    (py_rc, py_c, py_err), (cc_rc, cc_c, cc_err), py_path, cc_path = _compile_both_same_path(
        semantic_btrcc,
        tmp_path,
        source,
    )
    assert py_rc == 0, py_err
    assert cc_rc == 0, cc_err
    assert py_c == cc_c
    sanitized_build_and_run(py_path, tmp_path / "reference-san", sanitizer)
    sanitized_build_and_run(cc_path, tmp_path / "selfhost-san", sanitizer)


def test_generic_language_features_module_units_parity(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    (tmp_path / "BaseMod.btrc").write_text(
        """
        class Root {
            public int id;
            public Root(int id) { self.id = id; }
            public int tag() { return self.id; }
        }

        class Box<T> extends Root {
            public class int created = 0;
            public class T lastProp { get; set; }
            public T value;
            public Box(int id, T v) {
                super(id);
                self.value = v;
                Box<T>.created += 1;
                Box<T>.lastProp = v;
            }
            public class Box<T> make(int id, T v) { return new Box<T>(id, v); }
            public T applyLambda(T fallback) {
                var f = () => self.value;
                T got = f();
                return got == self.value ? got : fallback;
            }
            public T applySpawn() {
                T copy = self.value;
                var th = spawn(() => copy);
                return th.join();
            }
        }
        """
    )
    (tmp_path / "SubMod.btrc").write_text(
        """
        import ./BaseMod.btrc;

        class TaggedBox<U> extends Box<U> {
            public string label;
            public TaggedBox(int id, U v, string label) {
                super(id, v);
                self.label = label;
            }
            public override int tag() { return super.tag() + 50; }
        }
        """
    )
    main_path = tmp_path / "Main.btrc"
    main_path.write_text(
        """
        import ./BaseMod.btrc;
        import ./SubMod.btrc;

        int main() {
            TaggedBox<int> ti = new TaggedBox<int>(5, 100, "num");
            Box<string> bs = Box<string>.make(6, "hello");
            Box<int> up = ti;
            if (up.value != 100 || ti.tag() != 55) { return 1; }
            if (Box<int>.created != 1 || Box<string>.created != 1) { return 2; }
            if (Box<int>.lastProp != 100 || Box<string>.lastProp != "hello") { return 3; }
            if (ti.applyLambda(0) != 100 || bs.applyLambda("x") != "hello") { return 4; }
            if (ti.applySpawn() != 100 || bs.applySpawn() != "hello") { return 5; }
            return 0;
        }
        """
    )
    for tag in ("reference", "selfhost"):
        unit_dir = tmp_path / f"units-{tag}"
        unit_dir.mkdir()
        prefix = unit_dir / "prog"
        if tag == "reference":
            cmd = [
                sys.executable,
                "-m",
                "src.compiler.python.main",
                "--strict-imports",
                "--no-cache",
                "--emit-units",
                str(prefix),
                "--module-units",
                str(main_path),
            ]
        else:
            cmd = [
                str(semantic_btrcc),
                "--strict-imports",
                "--emit-units",
                str(prefix),
                "--module-units",
                str(main_path),
            ]
        emitted = run_in_repo(
            cmd,
            env={**COMPILER_ENV, "BTRC_CACHE_DIR": str(tmp_path / f"{tag}-cache")},
            timeout=120,
        )
        assert emitted.returncode == 0, f"{tag} module-units failed:\n{emitted.stderr}"
        c_files = sorted(unit_dir.glob("*.c"))
        assert len(c_files) >= 3, c_files
        binary = tmp_path / f"module-units-{tag}"
        build = run_in_repo(
            [
                *CC,
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-I",
                str(unit_dir),
                *[str(path) for path in c_files],
                "-lm",
                "-lpthread",
                "-o",
                str(binary),
            ],
            timeout=60,
        )
        assert build.returncode == 0, f"{tag} strict C11 link failed:\n{build.stderr}"
        run = run_in_repo([str(binary)], timeout=30)
        assert run.returncode == 0, f"{tag} runtime exit {run.returncode}: {run.stderr}"


EXACT_DIAGNOSTIC_CASES = [
    pytest.param(
        "class Base<T> { public Base() {} }\nclass Child<T> extends Base { public Child() {} }\nint main() { return 0; }\n",
        "Parent class 'Base' expects 1 generic argument(s), got 0",
        id="generic-parent-missing-args",
    ),
    pytest.param(
        "class Base<A, B> { public Base() {} }\nclass Child<T> extends Base<T> { public Child() {} }\nint main() { return 0; }\n",
        "Parent class 'Base' expects 2 generic argument(s), got 1",
        id="generic-parent-wrong-arity",
    ),
    pytest.param(
        "class Base { public Base() {} }\nclass Child<T> extends Base<T> { public Child() {} }\nint main() { return 0; }\n",
        "Parent class 'Base' is not generic and takes no generic arguments",
        id="non-generic-parent-with-args",
    ),
    pytest.param(
        "abstract class Base<T> { public abstract T get(); }\nint main() { Base<int> b = new Base<int>(); return b.get(); }\n",
        "Cannot instantiate abstract class 'Base'",
        id="abstract-generic-instantiation",
    ),
    pytest.param(
        "class Base<T> { public T v; public Base(T v) { self.v = v; } }\n"
        "class Child<T> extends Base<T> { public Child(T v) { super(v); } public override int nope() { return 1; } }\n"
        "int main() { return 0; }\n",
        "Method 'Child.nope' is marked override but no inherited method exists",
        id="override-missing-in-generic-parent",
    ),
    pytest.param(
        "class Base<T> { private T secret; public Base(T v) { self.secret = v; } }\n"
        "class Child<T> extends Base<T> { public Child(T v) { super(v); } public T leak() { return self.secret; } }\n"
        "int main() { Child<int> c = new Child<int>(1); return c.leak(); }\n",
        "Cannot access private field 'secret' of class 'Base'",
        id="private-parent-field-in-generic-subclass",
    ),
    pytest.param(
        "class Base<T> { public int f() { return 1; } }\n"
        "class Child<T> extends Base<T> { public class int bad() { return super.f(); } }\n"
        "int main() { return Child<int>.bad(); }\n",
        "'super' cannot be used in a class (static) method",
        id="super-in-static-generic-method",
    ),
    pytest.param(
        "class Box<T> { public class int count = 0; }\nint main() { return Box.count; }\n",
        "Generic class 'Box' requires type arguments to access static member 'count'",
        id="bare-generic-static-field",
    ),
    pytest.param(
        "class Box<T> { public class int val { get; set; } }\nint main() { return Box.val; }\n",
        "Generic class 'Box' requires type arguments to access static member 'val'",
        id="bare-generic-static-property",
    ),
    pytest.param(
        "class Box<T> { public class int make() { return 1; } }\nint main() { return Box.make(); }\n",
        "Generic class 'Box' requires type arguments to access static member 'make'",
        id="bare-generic-static-method-call",
    ),
    pytest.param(
        "class Box<T> { public class int make() { return 1; } }\nint main() { __fn_ptr<int> f = Box.make; return f(); }\n",
        "Generic class 'Box' requires type arguments to access static member 'make'",
        id="bare-generic-static-method-value",
    ),
    pytest.param(
        "class Box<T> { public class U id<U>(U x) { return x; } }\n"
        "int main() { __fn_ptr<int, int> f = Box<int>.id; return f(1); }\n",
        "Generic static method 'Box.id' cannot be used as a value without a call",
        id="generic-static-method-as-value",
    ),
    pytest.param(
        "class Box<T> { public class int val { get; set; } }\n"
        "int main() { Box<int> b = new Box<int>(); return b.val; }\n",
        "Class property 'val' must be accessed on 'Box', not on an instance",
        id="instance-access-to-static-generic-property",
    ),
    pytest.param(
        "class Holder<T> { public class T m; }\nint main() { Holder<Mutex<int>> h = new Holder<Mutex<int>>(); return 0; }\n",
        "Static field 'Holder.m' cannot own a Mutex handle until managed global teardown is supported",
        id="static-field-mutex-on-generic",
    ),
    pytest.param(
        "class Holder<T> { public class T m { get; set; } }\n"
        "int main() { Holder<Mutex<int>> h = new Holder<Mutex<int>>(); return 0; }\n",
        "Static property 'Holder.m' cannot own a Mutex handle until managed global teardown is supported",
        id="static-property-mutex-on-generic",
    ),
    pytest.param(
        "class Box<T> { public class const int val { get; set; } }\n"
        "int main() { Box<int> b = new Box<int>(); (void)b; return 0; }\n",
        "Property 'Box.val' cannot have a setter for scalar const storage",
        id="static-property-const-setter-on-generic",
    ),
    pytest.param(
        "class Box<T> {\n"
        "    public T v;\n"
        "    public Box(T v) { self.v = v; }\n"
        "    public int bad(Span<int> sp) {\n"
        "        var fn = () => sp.length;\n"
        "        return fn();\n"
        "    }\n"
        "}\n"
        "int main() { Box<int> b = new Box<int>(1); (void)b; return 0; }\n",
        "A lambda cannot capture nonescaping Span 'sp'",
        id="lambda-in-generic-captures-local-span",
    ),
    pytest.param(
        "class Box<T> {\n"
        "    public T v;\n"
        "    public Box(T v) { self.v = v; }\n"
        "    public int bad(Span<int> sp) {\n"
        "        var th = spawn(() => sp.length);\n"
        "        return th.join();\n"
        "    }\n"
        "}\n"
        "int main() { Box<int> b = new Box<int>(1); (void)b; return 0; }\n",
        "A lambda cannot capture nonescaping Span 'sp'",
        id="spawn-in-generic-captures-local-span",
    ),
    pytest.param(
        "class Box<T> {\n"
        "    public T v;\n"
        "    public Box(T v) { self.v = v; }\n"
        "    public int bad() {\n"
        "        int a[2] = {1, 2};\n"
        "        var th = spawn(() => a[0]);\n"
        "        return th.join();\n"
        "    }\n"
        "}\n"
        "int main() { Box<int> b = new Box<int>(1); return b.bad(); }\n",
        "spawn cannot capture array storage through 'a'; copy it into a scalar-only struct or managed collection",
        id="spawn-in-generic-captures-array",
    ),
    pytest.param(
        "struct Bad { string s; };\n"
        "class Worker {\n"
        "    public Worker() {}\n"
        "    public int go<T>(T x) {\n"
        "        var th = spawn(() => x);\n"
        "        th.join();\n"
        "        return 0;\n"
        "    }\n"
        "}\n"
        'int main() { Worker w = new Worker(); Bad b = {"hi"}; return w.go(b); }\n',
        "Generic argument 1 for method 'go' cannot contain nonescaping struct 'Bad'",
        id="spawn-in-generic-method-rejects-nonescaping-struct",
    ),
    pytest.param(
        "class Worker {\n"
        "    public Worker() {}\n"
        "    public int go<T>(T x) {\n"
        "        var th = spawn(() => x);\n"
        "        th.join();\n"
        "        return 0;\n"
        "    }\n"
        "}\n"
        'int main() { Worker w = new Worker(); (string, int) pair = ("hi", 1); return w.go(pair); }\n',
        "spawn cannot capture shallow aggregate 'x' containing string or class references; capture managed values directly",
        id="spawn-in-generic-method-rejects-non-sendable-tuple",
    ),
    pytest.param(
        "class Spawner<T> {\n"
        "    public T v;\n"
        "    public Spawner(T v) { self.v = v; }\n"
        "    public T run() {\n"
        "        T local = self.v;\n"
        "        var th = spawn(() => local);\n"
        "        return th.join();\n"
        "    }\n"
        "}\n"
        'int main() { Spawner<(string, int)> s = new Spawner<(string, int)>(("hi", 1)); (void)s.run(); return 0; }\n',
        "spawn cannot capture shallow aggregate 'local' containing string or class references; capture managed values directly",
        id="spawn-in-generic-class-rejects-non-sendable-tuple",
    ),
    pytest.param(
        "class Box<T> {\n"
        "    public T v;\n"
        "    public Box(T v) { self.v = v; }\n"
        "    public @realtime int bad() {\n"
        "        var th = spawn(() => 1);\n"
        "        return th.join();\n"
        "    }\n"
        "}\n"
        "int main() { Box<int> b = new Box<int>(1); return b.bad(); }\n",
        "@realtime callable 'Box.bad' reaches forbidden blocking operation 'thread spawn' via Box.bad",
        id="realtime-generic-method-rejects-spawn",
    ),
    pytest.param(
        "class Box<T> {\n"
        "    public T v;\n"
        "    public Box(T v) { self.v = v; }\n"
        "    public int bad() {\n"
        "        var fn = () => { Box<(T, int)>? n = null; (void)n; return 1; };\n"
        "        return fn();\n"
        "    }\n"
        "}\n"
        "int main() { Box<int> b = new Box<int>(1); return b.bad(); }\n",
        "Generic class 'Box' grows its own type arguments through this use, so its specializations never end",
        id="growing-type-inside-lambda-in-generic",
    ),
]


@pytest.mark.parametrize("source, expected_error", EXACT_DIAGNOSTIC_CASES)
def test_generic_language_safety_checks_match_exact_diagnostic(
    semantic_btrcc: Path,
    tmp_path: Path,
    source: str,
    expected_error: str,
) -> None:
    (py_rc, _, py_err), (cc_rc, _, cc_err), _, _ = _compile_both_same_path(
        semantic_btrcc,
        tmp_path,
        source,
    )
    assert py_rc != 0, f"reference unexpectedly accepted:\n{source}"
    assert cc_rc != 0, f"self-hosted unexpectedly accepted:\n{source}"
    py_msg = _first_error_message(py_err)
    cc_msg = _first_error_message(cc_err)
    assert py_msg == expected_error, f"reference diagnostic mismatch:\n{py_err}"
    assert cc_msg == expected_error, f"self-hosted diagnostic mismatch:\n{cc_err}"


REFUSAL_PARITY_CASES = [
    pytest.param(
        "class A<T> extends B<T> { public A() {} }\nclass B<T> extends A<T> { public B() {} }\nint main() { return 0; }\n",
        "Circular inheritance",
        "inheritance cycle",
        id="indirect-generic-inheritance-cycle",
    ),
    pytest.param(
        "abstract class Base<T> { public abstract T get(); }\n"
        "class Child<T> extends Base<T> { public Child() {} }\n"
        "int main() { return 0; }\n",
        "must implement abstract method 'get'",
        "does not implement abstract method 'get'",
        id="abstract-generic-missing-override",
    ),
    pytest.param(
        "class Base<T> { public T get() { T x; return x; } }\n"
        'class Child extends Base<int> { public override string get() { return "no"; } }\n'
        "int main() { return 0; }\n",
        "incompatible return type",
        "does not match inherited signature",
        id="override-incompatible-return-type-generic",
    ),
    pytest.param(
        "class Box<T> { public T v; public Box(T v) { self.v = v; } public class T bad() { return self.v; } }\n"
        "int main() { return 0; }\n",
        "'self' cannot be used",
        "'self' used outside",
        id="self-in-static-generic-method",
    ),
    pytest.param(
        "class Base<T> { public Base() {} }\n"
        "class Child<T> extends Base<T> { public Child() {} }\n"
        "int main() { Base<int> a = new Base<int>(); Child<string> b = new Child<string>(); return a == b ? 1 : 0; }\n",
        "mismatched positional specialization",
        "Operator '==' is not defined",
        id="incompatible-generic-inheritance-equality",
    ),
    pytest.param(
        "class Box<T> {\n"
        "    public T v;\n"
        "    public Box(T v) { self.v = v; }\n"
        "    public int bad(int k) {\n"
        "        CFunction<int, int> fp = (int x) => x + k;\n"
        "        return fp(1);\n"
        "    }\n"
        "}\n"
        "int main() { Box<int> b = new Box<int>(1); return b.bad(2); }\n",
        "capturing lambda",
        "environment-requiring callable value",
        id="capturing-lambda-in-generic-escapes-to-cfunction",
    ),
]


@pytest.mark.parametrize("source, py_fragment, cc_fragment", REFUSAL_PARITY_CASES)
def test_generic_language_safety_refusals_reject_in_both_compilers(
    semantic_btrcc: Path,
    tmp_path: Path,
    source: str,
    py_fragment: str,
    cc_fragment: str,
) -> None:
    (py_rc, _, py_err), (cc_rc, cc_out, cc_err), _, _ = _compile_both_same_path(
        semantic_btrcc,
        tmp_path,
        source,
    )
    assert py_rc != 0, f"reference unexpectedly accepted:\n{source}"
    assert cc_rc != 0, f"self-hosted unexpectedly accepted:\n{source}"
    assert py_fragment.lower() in py_err.lower(), py_err
    assert cc_fragment.lower() in (cc_out + cc_err).lower(), cc_out + cc_err
