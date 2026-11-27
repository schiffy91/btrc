# Generated hosted ABI tables

`Tables.btrc` is generated from `src/language/hosted_abi.toml` and
`src/language/targets.toml` by `python3 -m src.compiler.codegen.main generate`.
It contains immutable data only; `src/compiler/btrc/analyzer/HostedAbi.btrc`
owns query behavior. That includes two things the tables do not spell
(`docs/design/hosted-abi-families.md`): the expansion of a target's
availability row along its family chain, and the owned names, which are the
union of the function, macro, object and type names.
