"""Unit tests for Tier 3 SMT contract verification, Stage 5 --verify-opt, and Lean spec sync."""

from __future__ import annotations

from pathlib import Path

from proofs.lean.check_spec_sync import check_all as check_lean_spec_sync
from tests.proofs.z3.contract_verifier import DEFAULT_MEMORY_TARGETS, ContractVerifier
from tests.proofs.z3.opt_validator import BUILTIN_PROGRAMS, Stage5SmtValidator


def test_memory_pool_contracts_proved_by_smt() -> None:
    verifier = ContractVerifier()
    all_checks = []
    for path in DEFAULT_MEMORY_TARGETS:
        all_checks.extend(verifier.verify_file(path))
    assert len(all_checks) >= 15
    for check in all_checks:
        assert check.status == "proved", f"{check.callable_name} failed: {check.status} {check.counterexample}"
        assert "(set-logic QF_LIA)" in check.smtlib
        assert "(check-sat)" in check.smtlib


def test_contract_verifier_rejects_violated_postcondition_with_counterexample() -> None:
    bad_source = (
        "@requires(x >= 0) @ensures(result > 0)\n"
        "int buggyIdentity(int x) {\n"
        "\treturn x;\n"
        "}\n"
        "int main() { return buggyIdentity(0); }\n"
    )
    verifier = ContractVerifier()
    checks = verifier.verify_source(bad_source, "buggy.btrc")
    assert len(checks) == 1
    assert checks[0].status == "counterexample"
    assert checks[0].counterexample is not None
    assert checks[0].counterexample.get("x") == 0


def test_contract_verifier_proves_guarded_postcondition() -> None:
    good_source = (
        "@requires(x >= 0) @ensures(result > 0)\n"
        "int safeIncrement(int x) {\n"
        "\treturn x + 1;\n"
        "}\n"
        "int main() { return safeIncrement(0); }\n"
    )
    verifier = ContractVerifier()
    checks = verifier.verify_source(good_source, "good.btrc")
    assert len(checks) == 1
    assert checks[0].status == "proved"


def test_stage5_smt_validator_and_negative_mutation() -> None:
    validator = Stage5SmtValidator()
    for name, src in BUILTIN_PROGRAMS.items():
        report = validator.validate_btrc_source(name, src)
        assert report.verified, f"{name} failed: {report.reason}"
        assert "(set-logic QF_UF)" in report.smtlib
        assert "(check-sat)" in report.smtlib
    assert validator.run_negative_mutation_self_test()


def test_lean_core_btrc_spec_sync_and_hygiene() -> None:
    summary = check_lean_spec_sync(run_lean_if_available=False)
    assert "guard_elision_sound" in summary["theorems"]
    assert "cannot_throw_preserves_clean" in summary["theorems"]
    assert "realtime_implies_ui_nonblocking" in summary["theorems"]
    assert "must_close_no_leak" in summary["theorems"]
    assert Path("proofs/lean/lakefile.lean").is_file()
