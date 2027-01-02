# ALPHA Test Execution Request Contract v1

## Purpose

This contract prepares a deterministic request for a future isolated test runner.
It binds a registered component source snapshot, its acceptance-test plan, and
a validator-issued declarative test-design receipt.

It is a request descriptor only. It is not a runner, sandbox, Guardian approval,
execution token, or evidence of test results.

## Inputs

The caller must supply:

- Registered component identity: component ID, version, and source SHA-256.
- Acceptance-test plan generated for that component.
- Test-design receipt produced by `alpha_test_design_validator.validate_test_design`.
- Explicit identifiers for the intended runtime, test runner, and isolation profile.
- Bounded timeout, memory, and output limits.

The contract independently revalidates the design against the supplied plan and
checks the design receipt digest. It does not infer steps, expected outcomes,
assertions, or executable code from natural-language requirements.

## Output invariants

The generated request is deterministic and includes:

- Component snapshot digest.
- Acceptance plan digest and validated design digest.
- Exact planned test case identifiers.
- Runtime, runner, and isolation profile identifiers.
- Explicit resource limits.
- SHA-256 request digest.

The following fields are always false:

- `network_enabled`
- `host_fallback_allowed`
- `test_code_execution_permitted`
- `process_spawn_permitted`
- `execution_authorized`
- `execution_performed`
- `results_claimed`
- `coverage_claimed`

Runtime, test runner, and isolation identifiers are declarations, not proof that
those facilities exist or have been verified. Their readiness flags remain false.
The request status remains
`BLOCKED_PENDING_TRUSTED_RUNTIME_AND_GUARDIAN_ADMISSION`.

## Not implemented

This contract does not implement process creation, test-code loading, assertion
evaluation, output collection, timeout enforcement, cgroups, namespaces, seccomp,
network isolation, artifact storage, Guardian signature verification, nonce
consumption, or production trust composition.

Execution remains prohibited until a real isolation runtime and its recovery and
negative-kernel tests are implemented, production trust providers are provisioned,
and Guardian admission is connected to independently verified live bindings.
