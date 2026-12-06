"""Source diagnostics for GPU entry points, helpers, resources, and typed calls."""

from pathlib import Path

import pytest

from src.compiler.python.analyzer.analyzer import SemanticAnalyzer
from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import Parser

# The vertical bar marks the token named by the diagnostic.
CASES = {
    "D05": (
        """@gpu(compute)
¦void k(WorkgroupPosition p, ReadWriteBuffer<float> a) {
	a[0] = 1.0;
}
int main() { return 0; }
""",
        "@gpu function 'k': a WorkgroupPosition kernel must state its size: '@gpu(compute, workgroup = [x, y, z])'",
    ),
    "D06b": (
        """@gpu(compute)
¦void k(ElementIndex e, ReadWriteBuffer<float> a, float s = 2.0) {
	a[e.index] = s;
}
int main() { return 0; }
""",
        "@gpu function 'k': an entry point must be a free function or a static method with a body",
    ),
    "D07": (
        """@gpu(compute)
void other(ElementIndex e, ReadWriteBuffer<float> a) {
	a[e.index] = 1.0;
}
@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<float> a) {
	¦other(e, a);
}
int main() { return 0; }
""",
        "@gpu function 'other' cannot be called; dispatch it through GPUCommandBatch or draw it through GPURenderPass",
    ),
    "D08": (
        """float down(float x) {
	return x > 0.0 ? ¦down(x - 1.0) : x;
}
@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<float> a) {
	a[e.index] = down(a[e.index]);
}
int main() { return 0; }
""",
        "@gpu function 'k': 'down' is recursive, and GPU code cannot recurse",
    ),
    "D09a": (
        """@gpu(compute)
¦void k(ReadWriteBuffer<float> a, ElementIndex e) {
	a[e.index] = 1.0;
}
int main() { return 0; }
""",
        "@gpu function 'k': the first parameter of a compute entry must be ElementIndex, PixelCoordinate or WorkgroupPosition",
    ),
    "D09b": (
        """@gpu(compute)
¦int k(ElementIndex e, ReadWriteBuffer<float> a) {
	return 1;
}
int main() { return 0; }
""",
        "@gpu function 'k': a compute entry must return void",
    ),
    "D09c": (
        """struct V { Float4 p; }
@gpu(vertex)
¦V k(VertexContext c) {
	V v;
	return v;
}
int main() { return 0; }
""",
        "@gpu function 'k': a vertex entry must return a struct with one '@position Float4' field",
    ),
    "D09d": (
        """struct V { @position Float4 p; }
@gpu(pixel)
¦Float4 k(Float4 p) {
	return p;
}
int main() { return 0; }
""",
        "@gpu function 'k': the first parameter of a pixel entry must be the struct its vertex stage returns",
    ),
    "D09e": (
        """struct V { @position Float4 p; }
@gpu(pixel)
¦Float3 k(V v) {
	return v.p.xyz;
}
int main() { return 0; }
""",
        "@gpu function 'k': a pixel entry must return Float4 or a struct of color targets",
    ),
    "D10": (
        """struct S { float a; string ¦name; }
@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<S> a) {
	a[e.index].a = 1.0;
}
int main() { return 0; }
""",
        "struct 'S' crosses the GPU boundary but field 'S.name' has type 'string'; a GPU struct holds only bool, int, uint, float, Float16, BFloat16, 64-bit integers, vectors, matrices, fixed arrays and GPU structs",
    ),
    "D11": (
        """¦union U { float a; int b; };
@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<U> a) {
	a[e.index].a = 1.0;
}
int main() { return 0; }
""",
        "struct 'U' crosses the GPU boundary but is a union, is packed, or has an anonymous member, a bit-field or a flexible array member",
    ),
    "D12": (
        """struct S { float ¦values[sizeof(int)]; float b; }
@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<S> a) {
	a[e.index].b = 1.0;
}
int main() { return 0; }
""",
        "struct 'S' crosses the GPU boundary but its array field 'S.values' has no constant extent",
    ),
    "D13a": (
        """@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<float> a) {
	¦double d = 1.0;
	a[e.index] = (float)d;
}
int main() { return 0; }
""",
        "@gpu function 'k': 'double' is not a GPU type; use 'float'",
    ),
    "D13b": (
        """float h(¦double d) {
	return (float)d;
}
@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<float> a) {
	a[e.index] = h(1.0);
}
int main() { return 0; }
""",
        "function 'h', called from @gpu function 'k': 'double' is not a GPU type; use 'float'",
    ),
    "D13c": (
        """float h(float d) {
	¦double x = 2.0;
	return d;
}
@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<float> a) {
	a[e.index] = h(1.0);
}
int main() { return 0; }
""",
        "function 'h', called from @gpu function 'k': 'double' is not a GPU type; use 'float'",
    ),
    "D14a": (
        """@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<float> a) {
	¦string s = "x";
	a[e.index] = 1.0;
}
int main() { return 0; }
""",
        "@gpu function 'k': a string is not allowed in GPU code",
    ),
    "D14b": (
        """@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<float> a) {
	¦for x in [1, 2] {
		a[e.index] = 1.0;
	}
}
int main() { return 0; }
""",
        "@gpu function 'k': for-in is not allowed in GPU code",
    ),
    "D14c": (
        """float g = 1.0;
@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<float> a) {
	a[e.index] = ¦g;
}
int main() { return 0; }
""",
        "@gpu function 'k': a global variable is not allowed in GPU code",
    ),
    "D14d": (
        """@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<float> a) {
	switch (e.index) {
		¦case 0:
			a[0] = 1.0;
		case 1:
			a[1] = 2.0;
			break;
	}
}
int main() { return 0; }
""",
        "@gpu function 'k': a switch case that falls through is not allowed in GPU code",
    ),
    "D14e": (
        """@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<float> a) {
	¦int* p = null;
	a[e.index] = 1.0;
}
int main() { return 0; }
""",
        "@gpu function 'k': a pointer is not allowed in GPU code",
    ),
    "D15": (
        """float h(float b) {
	return 1.0;
}
@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<float> a) {
	a[e.index] = h(¦a);
}
int main() { return 0; }
""",
        "@gpu function 'k': 'ReadWriteBuffer<float>' is only allowed as a parameter of an entry point",
    ),
    "D16": (
        """struct V { @position Float4 p; }
@gpu(vertex)
V k(VertexContext c, ¦ReadWriteBuffer<float> a) {
	V v;
	v.p = Float4(a[0]);
	return v;
}
int main() { return 0; }
""",
        "@gpu function 'k': parameter 'a' is a ReadWriteBuffer, which only a compute entry may take",
    ),
    "D17": (
        """@gpu(compute)
void k(ElementIndex e, SampledTexture2D t, ReadWriteBuffer<Float4> a) {
	a[e.index] = ¦t.sample(Float2(0.5));
}
int main() { return 0; }
""",
        "@gpu function 'k': 'sample' needs screen-space derivatives and is only available in a pixel stage; use 'sampleLevel'",
    ),
    "D18a": (
        """@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<float> a, float s) {
	¦s = 2.0;
	a[e.index] = s;
}
int main() { return 0; }
""",
        "@gpu function 'k': parameter 's' is a uniform and cannot be assigned",
    ),
    "D18b": (
        """@gpu(compute)
void k(ElementIndex e, ReadBuffer<float> a) {
	¦a[e.index] = 1.0;
}
int main() { return 0; }
""",
        "@gpu function 'k': parameter 'a' is a ReadBuffer and cannot be written",
    ),
    "D19": (
        """@gpu(compute)
¦void k(ElementIndex e, ReadWriteBuffer<float> a0, ReadBuffer<float> a1, ReadBuffer<float> a2, ReadBuffer<float> a3, ReadBuffer<float> a4, ReadBuffer<float> a5, ReadBuffer<float> a6, ReadBuffer<float> a7, ReadBuffer<float> a8, ReadBuffer<float> a9, ReadBuffer<float> a10, ReadBuffer<float> a11, ReadBuffer<float> a12, ReadBuffer<float> a13, ReadBuffer<float> a14, ReadBuffer<float> a15) {
	a0[e.index] = a15[e.index];
}
int main() { return 0; }
""",
        "@gpu function 'k' needs 17 binding slots; the limit is 16",
    ),
    "D20a": (
        """float h(float x);
@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<float> a) {
	a[e.index] = ¦h(1.0);
}
int main() { return 0; }
""",
        "@gpu function 'k': call to 'h' cannot be compiled for the GPU because it has no body",
    ),
    "D20b": (
        """class Box {
	public float v;
	public float get() { return self.v; }
}
@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<float> a) {
	a[e.index] = ¦Box.get();
}
int main() { return 0; }
""",
        "@gpu function 'k': call to 'get' cannot be compiled for the GPU because it is a method of a class instance",
    ),
    "D20c": (
        """float h(string s) {
	return 1.0;
}
@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<float> a) {
	a[e.index] = ¦h(1.0);
}
int main() { return 0; }
""",
        "@gpu function 'k': call to 'h' cannot be compiled for the GPU because its signature uses the non-GPU type 'string'",
    ),
    "D21": (
        """@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<Float3> a) {
	a[e.index] = ¦a[e.index] * 2;
}
int main() { return 0; }
""",
        "@gpu function 'k': operator '*' is not defined for 'Float3' and 'int'",
    ),
    "D22": (
        """struct V { @position Float4 p; int ¦id; }
@gpu(vertex)
V k(VertexContext c) {
	V v;
	v.p = Float4(0.0);
	v.id = 1;
	return v;
}
int main() { return 0; }
""",
        "struct 'V': varying 'V.id' has an integer type and must be '@flat'",
    ),
    "D24": (
        """struct In { Matrix4x4 m; }
struct V { @position Float4 p; }
@gpu(vertex)
V k(¦@vertex_input In i) {
	V v;
	v.p = i.m[0];
	return v;
}
int main() { return 0; }
""",
        "@gpu function 'k': '@vertex_input' parameter 'i' must be a struct of float, int, uint and vector fields",
    ),
    "D30": (
        """struct V { @position Float4 p; }
@gpu(pixel)
Float4 k(V v) {
	¦workgroupBarrier();
	return v.p;
}
int main() { return 0; }
""",
        "@gpu function 'k': workgroupBarrier and SharedMemory are only available in a compute entry",
    ),
    "D31": (
        """@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<float> a) {
	¦discardPixel();
	a[e.index] = 1.0;
}
int main() { return 0; }
""",
        "@gpu function 'k': discardPixel is only available in a pixel stage",
    ),
    "D31b": (
        """void stop() {
	discardPixel();
}
@gpu(compute)
¦void k(ElementIndex e, ReadWriteBuffer<float> a) {
	stop();
	a[e.index] = 1.0;
}
int main() { return 0; }
""",
        "@gpu function 'k': discardPixel is only available in a pixel stage",
    ),
    "D32": (
        """@gpu(compute)
void k(ElementIndex e, ReadWriteBuffer<Atomic<int>> a) {
	¦a[e.index].compareExchangeStrong(1, 2);
}
int main() { return 0; }
""",
        "@gpu function 'k': 'compareExchangeStrong' is not available on a GPU Atomic",
    ),
}

BINDINGS = (Path(__file__).resolve().parents[2] / "fixtures/gpu/typed_calls/Bindings.btrc").read_text()
SHADERS = """
struct V { @position Float4 clip; Float4 color; }
struct W { @position Float4 clip; Float2 uv; }
@gpu(compute) void k(ElementIndex e, float s, ReadBuffer<float> a, ReadWriteBuffer<float> b) { b[e.index] = a[e.index] * s; }
@gpu(vertex) V vs(VertexContext c, float s) { V v; v.clip = Float4(s); v.color = Float4(1.0f); return v; }
@gpu(vertex) W ws(VertexContext c) { W w; w.clip = Float4(0.0f); w.uv = Float2(0.0f); return w; }
@gpu(pixel) Float4 ps(V v, int s) { return v.color; }
@gpu(pixel) Float4 qs(V v, Float4 tint) { return v.color * tint; }
"""
CASES["D23-CREATE"] = (
    BINDINGS + SHADERS + "int main() { var q = ¦GPURenderPipeline.create(ws, qs); return 0; }",
    "vertex shader 'ws' returns 'W' but pixel shader 'qs' takes 'V'; a pipeline's stages must share one interface struct",
)
CASES["D25"] = (
    BINDINGS
    + SHADERS
    + "int main() { var b = GPUCommandBatch(); var x = new GPUBuffer<float>(1); b.dispatch(¦vs, 1, 1.0f, x, x); return 0; }",
    "the kernel of a typed GPU call must be the name of a '@gpu(compute)' function",
)
CASES["D26"] = (
    BINDINGS
    + SHADERS
    + "int main() { var p = GPURenderPass(); GPURenderPipeline q = GPURenderPipeline(); p.draw(¦q, 3, 1, 1.0f); return 0; }",
    "the shaders of this pipeline are not known here; declare it as 'GPURenderPipeline<vertexFunction, pixelFunction>'",
)
CASES["D27"] = (
    BINDINGS
    + SHADERS
    + "int main() { var p = GPURenderPass(); var q = GPURenderPipeline.create(vs, ps); p.draw(¦q, 3, 1, 1.0f); return 0; }",
    "parameter 's' has type 'float' in vertex shader 'vs' and 'int' in pixel shader 'ps'; a parameter shared by both stages must have one type",
)
CASES["D28-COUNT"] = (
    BINDINGS
    + SHADERS
    + "int main() { var b = GPUCommandBatch(); var x = new GPUBuffer<float>(1); ¦b.dispatch(k, 1, 1.0f, x); return 0; }",
    "'k' expects 3 GPU arguments (s, a, b), got 2",
)
CASES["D29"] = (
    BINDINGS
    + SHADERS
    + "int main() { var b = GPUCommandBatch(); var x = new GPUBuffer<float>(1); b.dispatch(k, 1, 1.0f, x, ¦x); return 0; }",
    "'x' is bound to ReadWriteBuffer 'b' and to 'a' of 'k' in one call",
)


def diagnostic_case(name):
    marked, message = CASES[name]
    prefix, suffix = marked.split("¦")
    line = prefix.count("\n") + 1
    col = len(prefix.rsplit("\n", 1)[-1]) + 1
    return prefix + suffix, (message, line, col)


@pytest.mark.parametrize("name", CASES)
def test_gpu_source_diagnostic(name):
    source, expected = diagnostic_case(name)
    result = SemanticAnalyzer().analyze(Parser(Lexer(source, "Shader.btrc").tokenize()).parse())
    assert expected in [(diag.message, diag.line, diag.col) for diag in result.diags if diag.severity == "error"]
