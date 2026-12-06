"""Array assignment follows runtime storage provenance in both frontends."""

from pathlib import Path

import pytest

from tests.unit.btrc.selfhost_snippet_harness import compile_reference_source, compile_source, strict_build_and_run


def _compile_both(semantic_btrcc: Path, tmp_path: Path, source: str):
    selfhost, selfhost_source = compile_source(semantic_btrcc, tmp_path, source)
    reference, reference_source = compile_reference_source(tmp_path, source)
    return (selfhost, selfhost_source), (reference, reference_source)


def test_pointer_backed_array_bindings_rebind_and_index_in_both_frontends(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
        class Buffer<T> {
            public T[] data;
            public Buffer(T[] data) { self.data = data; }
            public void reset(T[] data) { self.data = data; }
            public T get(int index) { return self.data[index]; }
        }

        class StaticSlot {
            class int[] values;
        }

        class View {
            public int[] values { get; set; }
        }

        // P1 refuses `int[] data` in a struct body; the typedef keeps
        // btrc's pointer-valued array field.
        typedef int[] Values;

        struct Slice { Values data; };

        int reboundFirst(int target[2], int[] source) {
            target = source;
            var alias = target;
            alias = source;
            return alias[0];
        }

        int main() {
            int first[2] = {7, 3};
            int second[2] = {42, 9};
            Buffer<int> values = new Buffer<int>(first);
            values.reset(second);
            Slice slice;
            slice.data = first;
            slice.data = second;
            StaticSlot.values = first;
            StaticSlot.values = second;
            View view = new View();
            view.values = first;
            view.values = second;
            bool valid = values.get(0) == 42
                && slice.data[1] == 9
                && StaticSlot.values[0] == 42
                && view.values[1] == 9
                && reboundFirst(first, second) == 42;
            delete view;
            delete values;
            return valid ? 0 : 1;
        }
    """
    for index, (result, generated) in enumerate(_compile_both(semantic_btrcc, tmp_path, source)):
        assert result.returncode == 0, result.stderr
        strict_build_and_run(generated, tmp_path / f"array-pointer-slots-{index}")


def test_array_typedefs_are_pointer_values_across_storage_boundaries(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
        typedef int[] Values;

        int defaults[2] = {5, 6};
        Values globalValues = defaults;

        Values choose(Values values) { return values; }
        int defaultSecond(Values values = defaults) { return values[1]; }

        class AliasBox {
            public Values data;
            public AliasBox(Values data) { self.data = data; }
            public void reset(int* data) { self.data = data; }
            public Values get() { return self.data; }
        }

        struct AliasSlice { Values data; };

        int first(Values values) {
            Values local = values;
            int* raw = local;
            local = raw;
            return local[0];
        }

        int main() {
            int firstBacking[2] = {7, 3};
            int secondBacking[2] = {42, 9};
            Values selected = firstBacking;
            selected = secondBacking;
            Values returned = choose(selected);
            AliasBox box = new AliasBox(firstBacking);
            box.reset(secondBacking);
            AliasSlice slice = {firstBacking};
            slice.data = secondBacking;
            bool valid = globalValues[0] == 5
                && defaultSecond() == 6
                && returned[1] == 9
                && box.get()[0] == 42
                && slice.data[1] == 9
                && first(selected) == 42;
            delete box;
            return valid ? 0 : 1;
        }
    """
    for index, (result, generated) in enumerate(_compile_both(semantic_btrcc, tmp_path, source)):
        assert result.returncode == 0, result.stderr
        strict_build_and_run(generated, tmp_path / f"array-typedef-values-{index}")


@pytest.mark.parametrize(
    ("source", "diagnostic"),
    (
        (
            "int main() { int[] source = {1}; int[] copy = source; return 0; }",
            "array initializer",
        ),
        (
            "int main() { int source[1] = {1}; int copy[1] = {0}; copy = source; return 0; }",
            "array",
        ),
        (
            "int main() { int[] source = {1}; int[] target = {0}; target = source; return 0; }",
            "array",
        ),
        (
            "int source[] = {1}; int target[] = {0}; int main() { target = source; return 0; }",
            "array",
        ),
        (
            "class Slots { class int[] target = {0}; } "
            "int main() { int source[1] = {1}; Slots.target = source; return 0; }",
            "array",
        ),
        (
            "extern int target[]; int main() { int source[1] = {1}; target = source; return 0; }",
            "array",
        ),
        (
            "int main() { int values[]; return 0; }",
            "requires an array bound or initializer",
        ),
        (
            "int values[]; int main() { return 0; }",
            "requires an array bound or initializer",
        ),
        (
            "typedef int[] Values; Values slots[2]; int main() { return 0; }",
            "nested array composition",
        ),
        (
            "typedef int[] Values; int main() { Values values = {1}; return 0; }",
            "initializer",
        ),
        (
            "typedef int[] Values; class Slots { class Values values = {1}; } int main() { return 0; }",
            "array",
        ),
        (
            "class Slots { public int[] values = {1}; } int main() { return 0; }",
            "array",
        ),
        (
            "typedef int[] Values; struct Slice { Values data; }; int main() { Slice slice = {{1}}; return 0; }",
            "aggregate",
        ),
        (
            "int first(int[] values = {1}) { return values[0]; } int main() { return first(); }",
            "parameter",
        ),
        (
            "@gpu(compute) int[] copy(ElementIndex e, ReadBuffer<int> values) { return values; } "
            "int main() { return 0; }",
            "a compute entry must return void",
        ),
        (
            "@gpu(compute) void copy(ElementIndex e, ReadBuffer<int> src, ReadWriteBuffer<int> dst) { "
            "dst[e.index] = src[e.index]; } "
            "int main() { int values[1] = {1}; copy(values); return 0; }",
            "cannot be called; dispatch it through gpucommandbatch",
        ),
        (
            "@gpu(compute) void inspect(ElementIndex e, int[] values) { int x = values[e.index]; } "
            "int main() { return 0; }",
            "has the non-gpu type 'int[]'",
        ),
    ),
    ids=(
        "declaration-copy",
        "fixed-array-assignment",
        "inferred-local-array-object",
        "inferred-global-array-object",
        "inferred-static-field-array-object",
        "extern-array-object",
        "unbacked-local-array",
        "unbacked-global-array",
        "typedef-nested-array",
        "typedef-aggregate-local",
        "typedef-aggregate-static-field",
        "instance-field-aggregate-default",
        "typedef-aggregate-struct-element",
        "array-parameter-aggregate-default",
        "gpu-compute-array-return",
        "gpu-direct-call",
        "gpu-raw-array-parameter",
    ),
)
def test_invalid_array_storage_operations_are_rejected_by_both_frontends(
    semantic_btrcc: Path,
    tmp_path: Path,
    source: str,
    diagnostic: str,
) -> None:
    for result, _ in _compile_both(semantic_btrcc, tmp_path, source):
        assert result.returncode == 1
        assert diagnostic in result.stderr.lower()
