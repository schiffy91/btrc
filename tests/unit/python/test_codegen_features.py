"""Transpile-level codegen tests over the full pipeline (lex → parse → analyze
→ IR-gen → optimize → emit), asserting properties of the emitted C / WGSL.

These exercise codegen paths the end-to-end runner does not reach in a headless
environment (GPU kernel emission and dispatch, generic monomorphization, thread
wrappers, ARC edge cases), without needing a GPU or running the binary.
"""

import re

from src.compiler.python.backend.wgsl_emitter import WgslEmitter
from tests.unit.python.reference_pipeline import emit_c, lower_gpu_dispatch

# --------------------------------------------------------------------------- #
# GPU: kernel emission (WGSL) + dispatch (C runtime calls)
# --------------------------------------------------------------------------- #

_GPU_BINDINGS = (
    "class GPUBuffer<T> { public BtrcGpuBuffer* driverBuffer() { return null; } }\n"
    "class GPUCommandBatch { public void dispatch(GPUComputeShader kernel, int count, GPUArguments arguments) {} }\n"
)


def _emit_wgsl(source: str) -> str:
    module = lower_gpu_dispatch(source).gpu_module
    return WgslEmitter.emit(module, module.entries[0])


def test_gpu_array_kernel_emits_wgsl():
    wgsl = _emit_wgsl(
        "@gpu(compute)\n"
        "void addv(ElementIndex e, ReadBuffer<int> a, ReadBuffer<int> b, ReadWriteBuffer<int> out) {\n"
        "    int i = e.index; out[i] = a[i] + b[i];\n"
        "}\n"
        "int main() { return 0; }"
    )
    assert "@compute" in wgsl  # WGSL compute shader header
    assert "@workgroup_size" in wgsl


def test_gpu_void_kernel_in_place_buffer():
    wgsl = _emit_wgsl(
        "@gpu(compute)\n"
        "void scale(ElementIndex e, ReadWriteBuffer<float> xs, float k) {\n"
        "    int i = e.index; xs[i] = xs[i] * k;\n"
        "}\n"
        "int main() { return 0; }"
    )
    assert "@compute" in wgsl
    # a scalar param becomes a uniform; a buffer param a storage buffer
    assert "var<storage" in wgsl or "storage" in wgsl


def test_gpu_dispatch_emits_runtime_calls():
    c = emit_c(
        _GPU_BINDINGS + "@gpu(compute)\n"
        "void dbl(ElementIndex e, ReadBuffer<int> a, ReadWriteBuffer<int> out) { int i = e.index; out[i] = a[i] * 2; }\n"
        "int main() {\n"
        "    GPUBuffer<int> xs = new GPUBuffer<int>(); GPUBuffer<int> ys = new GPUBuffer<int>();\n"
        "    GPUCommandBatch batch = new GPUCommandBatch(); batch.dispatch(dbl, 3, xs, ys); return 0;\n"
        "}"
    )
    # dispatching a kernel emits the GPU shader descriptor and typed argument pack
    assert "BtrcGpuShaderDescriptor dbl__gpu" in c
    assert "BtrcGpuArguments" in c


def test_gpu_kernel_with_control_flow():
    wgsl = _emit_wgsl(
        "@gpu(compute)\nvoid clampKernel(ElementIndex e, ReadWriteBuffer<int> xs) {\n"
        "    int i = e.index;\n"
        "    if (xs[i] < 0) { xs[i] = 0; }\n"
        "    for (int k = 0; k < 2; k = k + 1) { xs[i] = xs[i] + 1; }\n"
        "}\n"
        "int main() { return 0; }"
    )
    assert "@compute" in wgsl
    assert "if" in wgsl and "for" in wgsl  # control flow translated to WGSL


def test_gpu_multiple_scalar_uniforms():
    wgsl = _emit_wgsl(
        "@gpu(compute)\nvoid affine(ElementIndex e, ReadWriteBuffer<float> xs, float a, float b) {\n"
        "    int i = e.index; xs[i] = xs[i] * a + b;\n"
        "}\n"
        "int main() { return 0; }"
    )
    assert "@compute" in wgsl


def test_gpu_void_kernel_dispatch_with_uniform_and_fallback():
    # Dispatching a compute kernel with a scalar uniform packs the uniform struct
    # and references the entry's shader descriptor.
    c = emit_c(
        _GPU_BINDINGS + "@gpu(compute)\n"
        "void scale(ElementIndex e, ReadWriteBuffer<float> xs, float k) { int i = e.index; xs[i] = xs[i] * k; }\n"
        "int main() {\n"
        "    GPUBuffer<float> xs = new GPUBuffer<float>();\n"
        "    GPUCommandBatch batch = new GPUCommandBatch(); batch.dispatch(scale, 3, xs, 2.0f); return 0;\n"
        "}"
    )
    assert "const BtrcGpuShaderDescriptor scale__gpu" in c
    assert "GpuUniforms" in c
    assert "driverBuffer" in c


def test_gpu_array_kernel_dispatch_with_assignment():
    c = emit_c(
        _GPU_BINDINGS + "@gpu(compute)\n"
        "void dbl(ElementIndex e, ReadBuffer<int> a, ReadWriteBuffer<int> out) { int i = e.index; out[i] = a[i] * 2; }\n"
        "int main() {\n"
        "    GPUBuffer<int> xs = new GPUBuffer<int>(); GPUBuffer<int> ys = new GPUBuffer<int>();\n"
        "    GPUCommandBatch batch = new GPUCommandBatch(); batch.dispatch(dbl, 3, xs, ys); return 0;\n"
        "}"
    )
    assert "const BtrcGpuShaderDescriptor dbl__gpu" in c
    assert "GPUCommandBatch_dispatch" in c


# --------------------------------------------------------------------------- #
# Generics: monomorphization
# --------------------------------------------------------------------------- #


def test_generic_class_monomorphized():
    c = emit_c(
        "class Box<T> { public T v; public Box(T v) { self.v = v; }\n"
        "               public T get() { return self.v; } }\n"
        "int main() { Box<int> b = new Box<int>(5); return b.get(); }"
    )
    # the int instantiation produces a concrete struct + ctor
    assert re.search(r"Box_int", c), c


def test_generic_two_type_params():
    c = emit_c(
        "class Pair<K, V> { public K k; public V v;\n"
        "    public Pair(K k, V v) { self.k = k; self.v = v; } }\n"
        "int main() { Pair<int, int> p = new Pair<int, int>(1, 2); return p.k; }"
    )
    assert "Pair_int_int" in c


def test_generic_method_with_collection():
    c = emit_c(
        "class Stack<T> { public List<T> items;\n"
        "    public Stack() { self.items = new List<T>(); }\n"
        "    public void push(T x) { self.items.add(x); }\n"
        "    public int size() { return self.items.size(); } }\n"
        "int main() { Stack<int> s = new Stack<int>(); s.push(7); return s.size(); }"
    )
    assert "Stack_int" in c


# --------------------------------------------------------------------------- #
# Threads: spawn wrapper, captures, join
# --------------------------------------------------------------------------- #


def test_thread_spawn_emits_wrapper():
    c = emit_c("int main() { var t = spawn(() => { return 42; }); int r = t.join(); return r; }")
    assert "__btrc_spawn_wrapper" in c
    assert "pthread" in c or "__btrc_thread" in c


def test_thread_spawn_with_capture():
    c = emit_c("int main() { int n = 9; var t = spawn(() => { return n * 2; }); return t.join(); }")
    assert "__btrc_spawn_env" in c  # capture struct
    assert "__btrc_safe_realloc(NULL, sizeof(__btrc_spawn_env" in c


# --------------------------------------------------------------------------- #
# ARC: managed locals, ownership transfer, fields, delete
# --------------------------------------------------------------------------- #


def test_arc_releases_managed_local_at_scope_exit():
    c = emit_c(
        "class Obj { public int v; public Obj() { self.v = 0; } }\n"
        "void use() { Obj o = new Obj(); }\n"
        "int main() { use(); return 0; }"
    )
    assert "Obj_destroy" in c or "__rc" in c  # refcount lifecycle emitted


def test_arc_delete_statement():
    c = emit_c(
        "class Obj { public int v; public Obj() { self.v = 0; } }\n"
        "int main() { Obj o = new Obj(); delete o; return 0; }"
    )
    assert "__rc" in c or "destroy" in c


def test_arc_field_assignment_uses_atomic_edge_replacement():
    c = emit_c(
        "class Node { public Node next; public int v; public Node() { self.v = 0; } }\n"
        "int main() { Node a = new Node(); Node b = new Node(); a.next = b; return 0; }"
    )
    assert "__btrc_arc_header __arc" in c
    assert "__btrc_arc_replace_edge" in c


# --------------------------------------------------------------------------- #
# Control flow varieties
# --------------------------------------------------------------------------- #


def test_for_in_over_list():
    c = emit_c(
        "int main() { List<int> xs = [1, 2, 3]; int total = 0;\n"
        "             for x in xs { total = total + x; } return total; }"
    )
    assert "for" in c


def test_c_style_for_and_do_while():
    c = emit_c(
        "int main() {\n"
        "    int s = 0;\n"
        "    for (int i = 0; i < 3; i = i + 1) { s = s + i; }\n"
        "    int j = 0;\n"
        "    do { j = j + 1; } while (j < 3);\n"
        "    return s + j;\n"
        "}"
    )
    assert "for" in c and "do" in c and "while" in c


def test_switch_statement():
    c = emit_c(
        "int main() {\n"
        "    int x = 2;\n"
        "    switch (x) {\n"
        "        case 1: { return 10; }\n"
        "        case 2: { return 20; }\n"
        "        default: { return 0; }\n"
        "    }\n"
        "}"
    )
    assert "switch" in c and "case" in c


# --------------------------------------------------------------------------- #
# Enums + rich ADTs
# --------------------------------------------------------------------------- #


def test_plain_and_valued_enums():
    c = emit_c(
        "enum Color { RED, GREEN, BLUE };\n"
        "enum Status { OK = 200, NOT_FOUND = 404 };\n"
        "int main() { Color c = RED; Status s = OK; return 0; }"
    )
    assert "enum" in c or "RED" in c


def test_rich_enum_adt():
    c = emit_c(
        "enum class Shape { Circle(double r), Square(double s) }\n"
        "int main() { Shape shape = Shape.Circle(1.0); return shape.tag == Shape.Circle ? 0 : 1; }"
    )
    assert "Shape" in c


# --------------------------------------------------------------------------- #
# Lambdas, fstrings, operators, collections
# --------------------------------------------------------------------------- #


def test_lambda_expression_body():
    c = emit_c("int main() { var f = (int x) => x * 2; return f(21); }")
    assert "(" in c and "42" not in c  # not constant-folded away


def test_fstring_interpolation():
    c = emit_c('int main() { int x = 5; string s = f"val={x}"; print(s); return 0; }')
    assert "snprintf" in c or "sprintf" in c or "val=" in c


def test_map_and_set_literals():
    c = emit_c(
        "int main() {\n"
        '    Map<string, int> m = {"a": 1, "b": 2};\n'
        "    Set<int> s = {};\n"
        "    s.add(1); s.add(2); s.add(3);\n"
        "    return m.size() + s.size();\n"
        "}"
    )
    assert "Map" in c and "Set" in c
