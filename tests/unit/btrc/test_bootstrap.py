"""Bootstrap fixed-point test for the self-hosted compiler (btrcc).

The self-hosted compiler is only truly "self-hosting" if it can compile its OWN
source and the result is stable: compiling the compiler with itself, then again
with that output, must yield byte-identical C units and normalized link plans
(a fixed point). This walks the three-stage bootstrap in module-unit mode and
asserts the fixed point:

    btrcc1 = cc(  btrcpy(compiler source) )          # reference-built (stage 1): the suite's cached compiler
    btrcc2 = cc( btrcc1(compiler source --units) )   # self-built     (stage 2, parallel C units)
    btrcc3   =   btrcc2(compiler source --units)     # self-built again (stage 3)
    assert stage2 == stage3                          # FIXED POINT (primary C, normalized plan, all units)

It also confirms the self-built compiler is functional (compiles a sample
program to its golden output). Uses whatever C compiler `BTRC_CC` selects
(default `cc`), so it runs under gcc and clang alike.
"""

from __future__ import annotations

import os
import tempfile
import unittest

from tests.harness.c_toolchains import host_c_compiler
from tests.unit.btrc.bootstrap_harness import (
    EXE_SUFFIX,
    REPO,
    assert_units_identical,
    compile_c,
    compile_units,
    reference_built_compiler,
    run_btrcc,
    run_btrcc_units,
    run_stage,
    snapshot_compiler_inputs,
)


@unittest.skipUnless(host_c_compiler() is not None, "needs a C compiler")
class TestBootstrap(unittest.TestCase):
    def test_bootstrap_fixed_point_and_self_built_compiler_is_functional(self):
        """Prove the fixed point, then exercise that same self-built compiler."""
        with tempfile.TemporaryDirectory(prefix="btrc-bootstrap-") as d:
            project_root, data_root, compiler_source = snapshot_compiler_inputs(d)
            prefix2 = os.path.join(d, "stage2", "btrcc")
            b2 = os.path.join(d, "stage2", f"btrcc2{EXE_SUFFIX}")
            prefix3 = os.path.join(d, "stage3", "btrcc")

            # Stage 1: reference compiler builds btrcc1.
            b1 = reference_built_compiler(project_root, data_root, compiler_source, d)

            # Stage 2: btrcc1 compiles its OWN source -> parallel C units -> btrcc2.
            c2, plan2 = run_btrcc_units(b1, compiler_source, prefix2, data_root=data_root, workdir=project_root)
            compile_units(c2, plan2, b2, compiler=True)

            # Stage 3: btrcc2 compiles its OWN source again.
            run_btrcc_units(b2, compiler_source, prefix3, data_root=data_root, workdir=project_root)

            unit_count = assert_units_identical(prefix2, prefix3)
            self.assertGreater(unit_count, 0)

            sample = os.path.join(REPO, "tests", "corpus", "classes", "InheritedOperatorOverload.btrc")
            prog_c = os.path.join(d, "sample.c")
            prog_bin = os.path.join(d, f"sample{EXE_SUFFIX}")
            run_btrcc(b2, sample, prog_c, data_root=data_root, workdir=project_root)
            compile_c(prog_c, prog_bin, workdir=project_root)
            run = run_stage([prog_bin], cwd=project_root, timeout=30)
            self.assertEqual(run.returncode, 0, f"sample crashed: {run.stderr[:1000]}")
            golden = os.path.join(
                REPO,
                "tests",
                "corpus",
                "classes",
                "expected",
                "InheritedOperatorOverload.stdout",
            )
            with open(golden) as expected:
                self.assertEqual(run.stdout, expected.read(), "self-built compiler output != golden")


if __name__ == "__main__":
    unittest.main()
