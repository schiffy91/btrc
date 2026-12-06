import Lake
open Lake DSL

package core_btrc where
  leanOptions := #[
    ⟨`autoImplicit, false⟩
  ]

@[default_target]
lean_lib CoreBtrc where
  roots := #[`CoreBtrc]
