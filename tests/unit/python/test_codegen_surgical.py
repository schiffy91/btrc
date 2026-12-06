"""Surgical coverage: list-literal array initializers (`[...]`), GPU dispatch
over a runtime-sized Vector (->len/->data), operator overloading on generic
class instances, and the exported AnalyzerError exception."""

from src.compiler.python.analyzer.program import AnalyzerError
from tests.unit.python.reference_pipeline import emit_c


def test_array_list_literal_initializer():
    # `[...]` on an array type → C aggregate initializer.
    c = emit_c("int main() { float[] w = [1.0, 2.0, 3.0]; return 0; }")
    assert "{" in c and "1.0" in c


def test_gpu_dispatch_over_runtime_sized_vector():
    # Dispatching a compute entry with a buffer wrapper routes through driverBuffer().
    c = emit_c(
        "class GPUBuffer<T> { public int len; public GPUBuffer(int len) { self.len = len; }\n"
        "  public BtrcGpuBuffer* driverBuffer() { return null; } }\n"
        "class GPUCommandBatch { public void dispatch(GPUComputeShader kernel, int count, GPUArguments arguments) {} }\n"
        "@gpu(compute)\n"
        "void scale(ElementIndex e, ReadWriteBuffer<float> xs, float k) { int i = e.index; xs[i] = xs[i] * k; }\n"
        "int main() {\n"
        "  GPUBuffer<float> v = new GPUBuffer<float>(3);\n"
        "  GPUCommandBatch batch = new GPUCommandBatch();\n"
        "  batch.dispatch(scale, v.len, v, 2.0f);\n"
        "  return 0;\n"
        "}"
    )
    assert "->len" in c and "driverBuffer" in c


def test_operator_overload_on_generic_instances():
    c = emit_c(
        "class Vec2<T> { public T x; public T y; public Vec2(T a, T b) { self.x = a; self.y = b; } }\n"
        "int main() { Vec2<int> a = new Vec2<int>(1, 2); Vec2<int> b = new Vec2<int>(3, 4);\n"
        "             bool eq = a == b; return eq ? 1 : 0; }"
    )
    assert "Vec2_int" in c


def test_analyzer_error_construction():
    err = AnalyzerError("bad thing", 3, 5)
    assert err.line == 3 and err.col == 5
    assert "bad thing at 3:5" in str(err)
