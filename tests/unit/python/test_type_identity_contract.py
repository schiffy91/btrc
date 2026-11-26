"""Canonical generic type identity, diagnostics, and strict runtime contracts."""

import pytest

from src.compiler.python.analyzer.analyzer import SemanticAnalyzer
from src.compiler.python.analyzer.types import TypeIdentity, TypeShapeError, TypeSystem
from src.compiler.python.ir.lowering.generics import TypeSubstitution
from src.compiler.python.ir.lowering.lowerer import IRLowerer
from src.compiler.python.ir.lowering.session import LoweringSession
from src.compiler.python.ir.lowering.types import CodegenError, CTypeLowerer
from src.compiler.python.ir.nodes import IRModule
from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import Parser
from src.compiler.python.syntax.ast.generated import TypeExpr
from tests.unit.python.reference_pipeline import emit_c


def _type(base: str, **kwargs) -> TypeExpr:
    return TypeExpr(base=base, **kwargs)


def _analyze(source: str):
    program = Parser(Lexer(source, "<type-identity>").tokenize()).parse()
    return SemanticAnalyzer().analyze(program)


def test_shape_key_distinguishes_recursive_pointer_nullable_and_array_shape():
    scalar = _type("int")
    pointer = _type("int", pointer_depth=1)
    nullable = _type("int", pointer_depth=1, is_nullable=True)
    array = _type("int", is_array=True)
    nested = _type("Box", generic_args=[array])

    keys = {IDENTITY.shape_key(item) for item in (scalar, pointer, nullable, array, nested)}

    assert len(keys) == 5
    assert IDENTITY.shape_key(_type("Box", generic_args=[scalar])) != IDENTITY.shape_key(nested)


@pytest.mark.parametrize("flag, bit", [("is_register", 16), ("is_auto", 32)])
def test_storage_classes_survive_substitution_and_identity_but_not_callable_values(flag, bit):
    plain = _type("int")
    declared = _type("int", **{flag: True})
    assert IDENTITY.shape_key(declared) != IDENTITY.shape_key(plain)
    assert IDENTITY.symbol_component(declared) == f"ZQtb6_696e74p0n0o0a0q{bit}k0"
    assert IDENTITY.ordinary_identifier(declared) is None
    assert TypeSystem.function_signature_component(declared) == plain
    assert getattr(declared, flag)
    substituted = IDENTITY.substitute(_type("T", **{flag: True}), {"T": plain})
    assert substituted == declared
    nested = IDENTITY.substitute(_type("Box", generic_args=[_type("T", **{flag: True})]), {"T": plain})
    assert nested.generic_args == [declared]
    problem, rejected = IDENTITY.generic_argument_problem(declared)
    assert problem == f"generic arguments cannot be {flag.removeprefix('is_')}-qualified"
    assert rejected is declared


def test_safe_legacy_symbols_and_simple_shape_suffixes_are_stable():
    assert IDENTITY.specialization_symbol("Vector", [_type("int")]) == "btrc_Vector_int"
    assert IDENTITY.specialization_symbol("Map", [_type("string"), _type("int")]) == "btrc_Map_string_int"
    assert IDENTITY.specialization_symbol("Vector", [_type("int", is_array=True)]) == "btrc_Vector_int_a"
    assert (
        IDENTITY.specialization_symbol("Vector", [_type("int", pointer_depth=1, is_array=True)])
        == "btrc_Vector_int_p1_a"
    )
    assert (
        IDENTITY.specialization_symbol(
            "Vector",
            [_type("int", pointer_depth=1, is_nullable=True, is_array=True)],
        )
        == "btrc_Vector_int_p1_n_a"
    )


def test_reserved_encoding_separates_nested_underscore_and_ambiguous_shapes():
    nested = _type(
        "A",
        generic_args=[_type("int")],
        pointer_depth=1,
    )
    legacy_collision = _type("A_int_p1")
    assert IDENTITY.symbol_component(nested).startswith("ZQt")
    assert IDENTITY.specialization_symbol("Holder", [nested]) != IDENTITY.specialization_symbol(
        "Holder", [legacy_collision]
    )

    assert IDENTITY.specialization_symbol("Holder_A", [_type("int")]) != IDENTITY.specialization_symbol(
        "Holder", [_type("A_int")]
    )
    ambiguous_left = [
        _type("int", pointer_depth=1),
        _type("a"),
    ]
    ambiguous_right = [
        _type("int"),
        _type("p1", is_array=True),
    ]
    left = IDENTITY.specialization_symbol("Pair", ambiguous_left)
    right = IDENTITY.specialization_symbol("Pair", ambiguous_right)
    assert left.startswith("btrc_ZQg")
    assert right.startswith("btrc_ZQg")
    assert left != right


def test_multiword_c_bases_use_injective_identifier_safe_components():
    multiword = IDENTITY.symbol_component(_type("unsigned int"))
    underscored = IDENTITY.symbol_component(_type("unsigned_int"))

    assert multiword == "ZQtb24_756e7369676e656420696e74p0n0o0a0q0k0"
    assert underscored == "ZQtb24_756e7369676e65645f696e74p0n0o0a0q0k0"
    assert multiword != underscored
    assert " " not in multiword


def test_declared_one_letter_class_does_not_capture_shadowed_type_parameter():
    source = """
        class T {}
        class Inner<U> { public U value; }
        class Outer<T> { public Inner<T> child; }
        int main() { Outer<int> value; return 0; }
    """
    result = _analyze(source)

    assert result.errors == []
    assert [args[0].base for args in result.generic_instances["Inner"]] == ["int"]
    assert all(args[0].base != "T" for args in result.generic_instances["Inner"])
    assert [args[0].base for args in result.generic_instances["Outer"]] == ["int"]
    c_source = emit_c(source)
    assert "btrc_Inner_int" in c_source
    assert "btrc_Inner_T" not in c_source


def test_nullable_and_explicit_pointer_method_instances_do_not_collide():
    pointer = _type("int", pointer_depth=1)
    nullable = _type("int", pointer_depth=1, is_nullable=True)

    assert IDENTITY.symbol_component(pointer) == "int_p1"
    assert IDENTITY.symbol_component(nullable) == "int_p1_n"
    assert IDENTITY.method_instance_symbol("Picker", (), "identity", (pointer,)) == "Picker_identity_int_p1"
    assert IDENTITY.method_instance_symbol("Picker", (), "identity", (nullable,)) == "Picker_identity_int_p1_n"


def test_string_classification_accepts_only_collapsed_scalar_strings():
    assert IDENTITY.is_scalar_string(_type("string"))
    assert IDENTITY.is_scalar_string(_type("string", pointer_depth=1, is_nullable=True))
    assert not IDENTITY.is_scalar_string(_type("string", is_array=True))
    assert not IDENTITY.is_scalar_string(_type("string", pointer_depth=1))
    assert not IDENTITY.is_scalar_string(_type("string", pointer_depth=2, is_nullable=True))


def test_nested_array_composition_is_analyzer_error_and_codegen_guard():
    result = _analyze("""
        class Buffer<T> { public T[] data; }
        void run() { Buffer<int[]> invalid; }
    """)

    assert any("nested array composition" in error.lower() for error in result.errors)
    with pytest.raises(TypeShapeError, match="nested array composition"):
        TypeSubstitution(
            arguments={"T": _type("int", is_array=True)},
            typedefs={},
            identity=IDENTITY,
        ).resolve(_type("T", is_array=True))
    with pytest.raises(CodegenError, match="nested array composition"):
        IRLowerer(result).lower()


@pytest.mark.parametrize("qualifier", ("const", "static", "extern", "volatile"))
def test_qualified_class_generic_arguments_are_rejected(qualifier: str):
    result = _analyze(f"""
        class Box<T> {{ public Box() {{}} }}
        void run() {{ Box<{qualifier} int> invalid; }}
    """)

    assert any(f"cannot be {qualifier}-qualified" in error.lower() for error in result.errors)
    with pytest.raises(TypeShapeError, match=f"{qualifier}-qualified"):
        IDENTITY.specialization_symbol("Box", [_type("int", **{f"is_{qualifier}": True})])


def test_qualified_method_generic_argument_is_rejected():
    result = _analyze("""
        class Picker {
            public U identity<U>(U value) { return value; }
        }
        void run() {
            Picker picker = Picker();
            const int value = 7;
            picker.identity(value);
        }
    """)

    assert any("cannot be const-qualified" in error.lower() for error in result.errors)


def test_qualified_nested_class_specialization_is_rejected():
    result = _analyze("""
        class Box<T> { public T value; }
        class Envelope<T> { public Box<const T> value; }
        void run() { Envelope<int> invalid; }
    """)

    assert any("cannot be const-qualified" in error.lower() for error in result.errors)


def test_qualified_structural_type_arguments_remain_supported():
    qualified = _type("int", is_const=True)
    fn_ptr = _type(
        "__fn_ptr",
        generic_args=[_type("void"), qualified],
    )
    tuple_type = _type(
        "Tuple",
        generic_args=[qualified, _type("int")],
    )

    result = _analyze("""
        void consume(__fn_ptr<void, const int> callback,
                     Tuple<const int, int> values) {}
    """)

    assert result.errors == []
    assert result.generic_instances == {}
    renderer = CTypeLowerer(
        LoweringSession(module=IRModule(), node_types=result.node_types),
        result,
        type_identity=IDENTITY,
    )
    assert renderer.render(fn_ptr).startswith("__btrc_fn_ZQf")
    assert IDENTITY.specialization_symbol("BorrowedClosure", [fn_ptr]).startswith("btrc_ZQg")
    assert IDENTITY.generic_symbol("Tuple", tuple_type.generic_args).startswith("btrc_ZQg")
    assert len(renderer.consume_function_pointer_typedefs()) == 1


def test_structural_wrapper_does_not_hide_a_qualified_writable_specialization():
    result = _analyze("""
        class Box<T> { public T value; }
        class Envelope<T> { public T value; }
        void run() {
            Envelope<Tuple<Box<const int>, int>> invalid;
        }
    """)

    assert any("cannot be const-qualified" in error.lower() for error in result.errors)
    nested_writable = _type(
        "Tuple",
        generic_args=[
            _type("Box", generic_args=[_type("int", is_const=True)]),
            _type("int"),
        ],
    )
    with pytest.raises(TypeShapeError, match="const-qualified"):
        IDENTITY.specialization_symbol("Envelope", [nested_writable])


IDENTITY = TypeIdentity()
