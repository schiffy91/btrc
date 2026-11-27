# Generated hosted ABI tables

`Tables.btrc` is generated from `src/language/hosted_abi.toml` by
`python -m tools.compiler_codegen.main generate`. It contains immutable data
only; `src/compiler/btrc/analyzer/HostedAbi.btrc` owns query behavior,
including the expansion of a target's availability row along its family chain
(`docs/design/hosted-abi-families.md`).
