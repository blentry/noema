# Evidence and Assessment

## A Scoped Claim

A claim defines a `relation`, `scope` and named `arguments`. Bind each argument to the exact input or step value being judged. JSON Pointers can select a field from a larger report. The proposition digest includes those selected values, semantic requirements and assumptions.

`checks` names the process steps that supply observations. `premises` names other claims that must satisfy their expectations. `expected` defaults to `pass`. Set it to `fail` for a required refutation or `any` when either conclusive verdict answers the question. `required` determines whether the claim contributes to overall acceptance.

```json
{
  "id": "within-budget",
  "relation": "urn:example:within-budget",
  "scope": "urn:example:energy-charges-only",
  "arguments": {
    "bill": {"step": "settlement"},
    "budget": {"input": "budget"}
  },
  "checks": ["budget-check"],
  "expected": "pass",
  "required": true
}
```

The check's observation retains the actual result, event, origins, conditions and independence information. Evidence can identify the program and environment that produced it without putting those implementation identities into the proposition itself.

## Verdicts

| Verdict | Meaning |
| --- | --- |
| `pass` | The recorded evidence supports the claim in its stated scope. |
| `fail` | The recorded evidence refutes the claim in its stated scope. |
| `conditional` | A conclusion depends on unresolved conditions or assumptions. |
| `unknown` | Evidence, a required check, an argument or a premise is insufficient. |
| `conflict` | Applicable evidence supports incompatible conclusions. |

Every listed check is required. Missing, skipped or unrecognized results remain unknown. Cyclic or unsatisfied premises leave a visible limit. Multiple copies of the same proof do not constitute independent support. Opposing applicable proofs remain visible together.

Checkers can return a boolean or a verdict report. A report can include `verdict`, `basis`, `conditions` and domain-specific values. Conditions on a passing or failing observation keep its conclusion conditional until adequately supported.

## Status and Acceptance

`status="completed"` means the process finished. The `acceptance` object evaluates required claim expectations and records `satisfied`, `violated`, `conditional`, `unknown` and `conflict` groups. `accepted` is true for satisfied expectations, false for a conclusive violation, and null while unresolved conditions or conflicts prevent acceptance.

A case designed to demonstrate a counterexample can expect `fail`. Correctly establishing that failure satisfies that expectation. An optional descriptive claim uses `required=false` and retains its actual verdict without imposing a passing acceptance requirement.

For a report that contains a domain verdict, bind `result` to that verdict using a step selector and pointer. The listed checks must establish the report's validity before the evaluator uses its conclusion. For example, a verified water allocation report can refute optimality over an interval while leaving optimality at the actual price unknown.

## Independence and Sources

Independence is a claim-specific property with a stated basis. Identify the subject calculation, reference method, shared raw inputs, separately produced results and scope of comparison. A second filename or invocation of the same algorithm is insufficient to establish independent scientific support.

An independent reference can share the original observations while independently deriving the checked quantity. A program that consumes the subject's answer as its reference needs a different justification. Preserve the programs, bindings, reference provenance and actual check events.

Distinguish source evidence from method selection. Choosing a solver records a decision. A factual observation, adopted assumption or proposed evidence carries its own source and limitations. A simulated observation remains simulated through reuse and exchange.

Caller-supplied `sources` preserve a provenance declaration and its conditions. A source name alone supplies no scientific verification. Claims about acquisition, identity or authenticity need their own applicable observations and checks.

`metadata.reference` and `metadata.quoteconditions` preserve cited sources and quoted conditions as supplied. They retain their stated limitations. Scientific support still depends on applicable observations, checks and premises.

## Current Reassessment

`operate(operation="recheck")` takes a `run`, optional `additional` citations and optional `withdrawn` identities. An additional citation is `{run, support}`, where `support` is the `evidence.support_identity` of a recorded finding in the cited run. The evaluator rebuilds that support from its recorded events and materials, checks proposition identity and requires matching simulation mode. Imported reference or evidence materials become active only through an applicable, explicit assessment.

Active workspace withdrawals are added to every `recheck` and `inspect(current=true)` assessment. `operate(operation="impact")` can locate exact identity references in runs and delivery receipts from explicitly connected project records before a withdrawal is made, including pinned dependency revisions in new receipts. It returns candidate record and JSON Pointer locations and does not infer that evidence has failed. A delivery receipt records what Noema wrote and does not establish current file presence or external installation. `withdraw` and `restore` append a workspace audit history. Restoring an identity permits new use. It does not rewrite the original run, its finding or an existing delivery receipt.

The result contains `then`, `now`, `changes`, `integrity` and `reexecuted=false`. It preserves the original findings and appends a `judgment_rechecked` event. No component or checker is executed. Missing, changed or withdrawn support remains visible in the current result. `inspect(current=true)` uses the same reassessment and includes it under `current`.

### Read Work Within a Reassessment

One reassessment shares successfully verified content-object identities, decoded program snapshots and file-content digests across the evidence it actually reaches. Every use still checks withdrawal identities, expected digests, provenance, bindings, conditions and verification responsibility. Snapshot validation compares each use's expected fingerprint and component revisions. File verification compares each use's expected digest, including when different runs name the same path with different expected contents.

Ordinary object bytes are discarded after integrity verification. Decoded snapshots are retained separately and copied before applying recorded method selections. If a snapshot was first encountered as an ordinary artifact, decoding it requires an additional read. Failed object reads are retried for later dependent claims so their individual limits remain visible. The cache retains no large ordinary artifact payloads and stores no persistent verification results. A later reassessment rereads actual files and objects, including after withdrawal, restoration or file replacement. Filesystem reads within a reassessment do not form an atomic filesystem snapshot.

The test-side measurement harness observes SQLite SELECT statements and returned records, file reads and bytes, object reads, and SHA-256 input bytes. It does not add a production telemetry API. Run the reproducible comparison from the repository root.

```bash
uv run --locked python -m tests.release.measure_recheck
```

The comparison disables only these read caches while retaining the current validation rules. It checks the entire returned result for equality, including `then`, `now`, `changes`, `integrity` and `verified_steps`. Each measurement rolls back its audit append so the next comparison reads the same records.

In a local synthetic process with three nested invocations, two checks per invocation and a shared three-byte material, the measured work was as follows. Byte totals depend on the pinned Python executable and generated program records.

| Measured Work | Caches Disabled | Caches Enabled |
| --- | --- | --- |
| Object reads | 55 | 3 |
| Fixed file reads | 12 | 2 |
| Fixed file bytes | 48,084,684 | 8,014,114 |
| SHA-256 input bytes | 48,187,072 | 8,116,031 |
| SQLite SELECT statements | 14 | 14 |
| Returned records | 45 | 45 |

With an explicit cross-run citation, object reads changed from 110 to 3 and fixed file reads from 24 to 2. Seven compared scenarios retained identical complete results, covering shared material, cross-run and repeated citations, withdrawn material and events, corrupt material and a changed checker. Separate regressions verify shared outputs, snapshot-as-material ordering, per-use expected digests, missing and restored objects, and changed package, runtime and tool files. Adding 40 unrelated runs with events, frames and findings left the measured target result, database reads, file reads and checksum work unchanged. Repeating one citation eight times left I/O unchanged, with additional in-memory support deduplication work.

These measurements establish reduced reading work for the tested shapes. They do not establish a general latency improvement, a database-query optimization or a large-history benchmark. No domain program or scientific qualification case was changed for this optimization.

## Qualification

Qualification runs declared fixed cases against the exact component revision. Check the original request, additional inputs, reference, tolerances, scientific basis, outputs and checker behavior. Preserve actual oracle calculations and reference-sensitivity checks where the method requires them.

Each case supplies `id`, `inputs`, `basis` and a `checker` driver. `checker_inputs` can select a declared input or use `{"output":"peak"}` to select the returned peak. The case's `expected_outcome` is `pass` by default or `fail` for an expected acceptance violation. The case checker must return true in either case. A descriptive field inside a verified report may itself be `unknown`.

A manifest, successful publication or a count of cases cannot establish qualification. Read the resulting run records and claim findings. Qualification supports the cases and environment actually tested. Wider application needs its own evidence.
