# Review: `turborepo-perf-reuse-input-hashes` (hard) task submission

> A SWE-bench-style **task-authoring submission**, reverse-engineered from a real merged PR
> (vercel/turborepo #12199). This reviews the authored benchmark task (spec, Rust oracle, verifier,
> rubrics, trajectories), not a solution to it.

## What this is

An authored agentic-coding **performance** task. The brief: `turbo run` feels laggy before tasks
start; a warm-cache `--profile` trace shows time in (1) file-hashing for packages that pin explicit
`inputs` in `turbo.json`, and (2) allocator churn around the pnpm lockfile parser. The fix is a
two-part optimization that must not change what turbo computes:

1. **Reuse git-index OIDs** — on the explicit-`inputs` path, clean tracked files already have a blob
   OID in the repo-wide `RepoGitIndex`; stop re-reading their contents to recompute the same OID.
   Only dirty/untracked/absent files get real hashing.
2. **Presize pnpm lockfile `HashMap`s** — `with_capacity` from the already-known snapshot/package/
   dependency counts to avoid double-and-rehash growth.

Oracle: 137 SLOC across 3 files (`turborepo-scm/src/{repo_index,package_deps}.rs`,
`turborepo-lockfiles/src/pnpm/data.rs`). Verified by a Rust behavioral perf test
(`verify_perf_test.rs`) plus `cargo test` regression guards (`verify.py`) plus a non-gating LLM
rubric. There is **no `tests/validate/` layer** (this is an investigation task).

## Verdict

**Strong task with the best-engineered deterministic verifier in this family.** The perf check
measures *bytes read* via `/proc/self/io`, not wall-clock — a robust, non-flaky way to assert "this
fix stops reading the files," and it correctly discriminates the real fix from red-herrings. The
trajectories prove the task is genuinely solvable *and* discriminating (one solver passed, one
failed the perf gate despite clean-looking code). The main structural finding is that the binary
reward gates only **hotspot #1**; **hotspot #2 (lockfile presize) is semantically invisible and
gated only by the non-gating rubric** — a gap the author handles transparently rather than hides.

---

## Strengths

**1. Exceptional deterministic performance verification.**
[verify_perf_test.rs](tests/verify/verify_perf_test.rs) is the standout. It reads `rchar` from
`/proc/self/io` (cumulative bytes the process pulled through `read()`-family syscalls) immediately
before and after the with-index call, over a fixed workload of 200 tracked files × 4 KB. Pre-fix the
explicit-input branch streams every matched file → `rchar` grows ~832 KB; post-fix it reuses known
OIDs → ~116 bytes. The threshold is `total/10` = 80 KB, leaving >10× margin from pre-fix and >700×
from post-fix, and it takes the **min over 3 iterations after 2 warmups** to absorb page-cache and
allocator noise. This is exactly how to verify a perf fix without flaky timing, and it is
*discriminating by construction*: a bigger `BUF_SIZE` or rayon tuning still reads the bytes and
still fails. It also targets the right branch — it calls `get_package_file_hashes(..., /*include_default_files=*/ false, ...)`,
so a solver who only fixes the `_and_index` (defaults) branch fails.

**2. Genuinely investigation-shaped framing.** [instruction.md](instruction.md) gives only the
*symptom* ("feel laggy… real time piling up inside file hashing… allocator-shaped time around the
lockfile parser") and asks to "trim the pre-task setup work without changing what turbo computes."
It names no function and no fix — the solver must localize the hotspots. The hint layer
([details.md](details.md)) and [task.toml](task.toml) then steer with a strong red-herring list
(globwalk, `hash_file` buffer size, git subprocess, `tracing` overhead, the YAML parser) and a
"things to skip" list, plus concrete pre/post profile numbers. That's the right division: terse
solver-facing brief, rich reviewer-facing rationale.

**3. Clean, correct oracle.** [oracle.patch](solution/oracle.patch) extracts a single DRY helper
`extend_hashes_from_candidates` and threads it through **all three** redundant-hashing call sites
(the no-defaults branch plus the literal-paths and glob-paths branches of `_and_index`), so coverage
doesn't stop at one path. The new `partition_existing_paths_for_hashing` checks `status_entries`
*first* so modified/deleted files conservatively re-hash instead of inheriting stale OIDs — the key
correctness property. `reserve()`/`with_capacity` hints are used consistently. The lockfile presize
uses correct upper bounds (`snapshots.len() + packages.len()`, and `dependencies + optional`).

**4. Anti-overfit verification.** The perf test asserts only externally-observable behavior through
the *pre-existing public* `SCM::get_package_file_hashes` API and never references the agent's helper
by name, so any mechanism passes (partition helper, inline check, skip-list). [verify.py](tests/verify/verify.py)
reuses the crate's *own* pre-existing unit suites (`cargo test -p turborepo-scm/-lockfiles --lib`)
rather than injecting new assertions. [rubric.json](tests/judge/rubric.json) explicitly accepts
alternative formulas and identifiers.

**5. The task is demonstrably solvable and discriminating.** Trajectory 2 solved it (reward 1.0,
`verifier_score 1.0`, `rubric_all 1.0` — both hotspots). Trajectory 1 **failed** (reward 0.0,
`verifier_score 0.75` — one native test failed) *despite* a high `practice_alignment` of 3.8: clean
code that didn't actually achieve the perf win. The tight `rchar` gate rejecting a plausible-but-
non-achieving solution is precisely the behavior you want from a perf benchmark.

---

## Weaknesses

**1. (Headline, structural) Hotspot #2 is required by the task but gated by nothing in the reward.**
The reward is native-verifier-only: with no `validation_spec`, [run_aggregate.py](tests/run_aggregate.py)
line 119 computes `reward = 1.0 if verifier_ok else 0.0`, and the rubric/taste are informational
(do not affect reward). The native verifier is the `rchar` perf test (hotspot #1 only) plus
`cargo test` correctness guards. The lockfile presize is a pure allocator optimization with **no
observable output change** — `cargo test -p turborepo-lockfiles` passes *pre-fix*, and the perf test
never touches the lockfile crate. So **a solution that does hotspot #1 and entirely skips the
lockfile presize earns reward 1.0**; only the non-gating `rubric.json`
(`agent_addressed_lockfile_allocator_churn`) would notice. *Mitigation:* the author is transparent
about this — `rubric.json` states skipping the presize is "a partial solve, not a regression," an
honest and defensible call given an allocator-only change has no clean behavioral test. *Note on
evidence:* neither trajectory actually exploits this (traj 2 did both hotspots; traj 1 failed
hotspot #1's gate), so this is a structural gap proven from the harness, not an observed pass — but
it means the binary reward overstates completion for a task the brief frames as two-part.

**2. (Medium) The oracle relies on an unstated sortedness invariant.**
`RepoGitIndex::partition_existing_paths_for_hashing` ([oracle.patch](solution/oracle.patch), repo_index.rs)
uses `binary_search_by` over **both** `self.status_entries` and `self.ls_tree_hashes`. That is only
correct if both vectors are sorted by path string — a precondition the helper neither documents nor
asserts, and whose establishment lives outside the patch (in `RepoGitIndex` construction). If a
future change ever leaves either vector unsorted, the binary search silently returns wrong results —
reusing a stale/incorrect OID or missing a status entry — i.e. silent hash corruption, with no test
catching it unless a fixture happens to hit the unsorted path. The reference solution should carry a
`debug_assert!` (or at least a doc comment) pinning the "sorted by path" contract.

**3. (Low–medium) The perf test doesn't self-validate its baseline, and is Linux-only.** It asserts
the with-index call reads `< 80 KB` but never asserts the *without-index* baseline reads *much more*.
In a degenerate environment where nothing reads file contents, the assertion would pass vacuously.
A paired assertion (`without_index_rchar >> with_index_rchar`) would harden the discrimination.
Separately, `/proc/self/io` is Linux-only — fine for the Docker image, but an undocumented
portability constraint.

**4. (Low) The headline correctness fixture is thin on the highest-risk case.** Test 2
(`with_index_matches_without_index_for_explicit_inputs`) mixes one clean-tracked, one untracked, and
one parent-directory file — but **not** a *modified-tracked* or *deleted-tracked* file, which are
exactly where "status wins over ls-tree" matters most. Those cases are covered indirectly by the
crate's own regression suite (`test_modified_tracked_files_detected`) via `verify.py`, so the
property isn't unguarded — but the task's own behavioral test stops short of its riskiest path.

---

## Dimension summary

| Dimension | Assessment |
|---|---|
| **Code quality** | High. Clean DRY oracle, all three hashing call sites covered, correct status-precedence. One latent unstated sortedness invariant in the partition helper. |
| **Testing approach** | Best-in-family deterministic perf verifier (`rchar` bytes-read, robust thresholds, red-herring-proof) + reused pre-existing regression suites. Gaps: hotspot #2 ungated; no baseline self-check; thin modified/deleted correctness fixture. |
| **Problem-solving** | Strong investigation framing — symptom-only brief forcing genuine fault-localization; authentic source (PR #12199); tightly scoped. |
| **Maintainability** | Tightly scoped (137 SLOC/3 files), anti-overfit verification. The unstated `binary_search` precondition is the wart. |
| **Communication** | Strong. Terse solver brief, rich red-herring/skip guidance, concrete profile numbers, and transparent about the hotspot-#2 gating limitation. |

## If I were to prioritize fixes

1. **Gate hotspot #2 deterministically or de-scope it explicitly.** Add a source/structural check
   (e.g. ast-grep for a `with_capacity` presize in `pnpm/data.rs`, or an allocation-count micro-
   assertion) so the binary reward reflects the full two-part brief — or state outright that the
   presize is bonus and the input-hash reuse is the scored deliverable.
2. **Document/assert the sortedness precondition** in the oracle's `partition_existing_paths_for_hashing`
   (`debug_assert!` that `status_entries`/`ls_tree_hashes` are sorted by path).
3. **Harden the perf test**: add a paired assertion that the without-index baseline reads
   ≫ the with-index call (self-validates the measurement), and add a modified-tracked file to the
   correctness fixture.
4. **Note the Linux-only `/proc/self/io` dependency** in the verifier header.

Net: a high-quality, well-communicated performance task whose gated half is verified about as well as
a perf fix can be verified deterministically. The reservations are the structurally-ungated second
hotspot (handled transparently) and one latent invariant in the reference solution.
