"""Regression-test verifier for `turborepo-perf-reuse-input-hashes`.

The headline behavioral signal lives in the Rust integration test
(`verify_perf_test.rs`): it asserts through the pre-existing public
`SCM::get_package_file_hashes` API that the with-index explicit-input
path no longer reads file contents for clean tracked files. That test
catches the discriminating perf signature.

This file runs the existing crate-level unit-test suites for
`turborepo-scm` and `turborepo-lockfiles` to guard against:

- Sweeping fixes that, e.g., reuse ls-tree OIDs unconditionally
  without checking status entries — they would silently produce stale
  hashes for modified or deleted files. The pre-existing
  `package_deps::tests::test_get_package_deps`,
  `git_index_regression_tests::test_modified_tracked_files_detected`,
  and friends regress in that case.
- Lockfile presize formulas that undersize the HashMap and drop
  entries on grow — the pre-existing pnpm parsing tests
  (`test_pnpm_subgraph` etc.) catch this.

Tests through pre-existing public interfaces (the two `cargo test
--lib` runners). The reward agent does NOT inject any source files for
these checks; the runners exercise tests that already exist in the
pre-fix repo.

Stack/runner notes:
- `cargo` materializes the workspace's pinned nightly toolchain
  (rust-toolchain.toml at /repo/turborepo) on first invocation.
- The Docker image pre-warms the registry via `cargo fetch`, and
  tests/test-setup.sh runs `cargo test --lib --no-run` for both crates
  before the verifier starts so the per-crate `target/` cache is hot
  when these subprocesses run.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest


REPO_DIR = Path(f"/repo/{os.environ.get('REPO_NAME', 'turborepo')}")


def _run_cargo_test(package: str, *extra: str, timeout: int = 540) -> subprocess.CompletedProcess:
    """Invoke `cargo test -p {package} --lib` from the workspace root.

    The pinned nightly toolchain (rust-toolchain.toml at /repo/turborepo)
    auto-materializes on first cargo run.
    """
    cmd = ["cargo", "test", "-p", package, "--lib", *extra]
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=str(REPO_DIR),
        check=False,
    )


_RESULT_LINE = re.compile(
    r"^test result: (ok|FAILED)\. (\d+) passed; (\d+) failed",
    re.MULTILINE,
)


def _assert_cargo_lib_tests_pass(package: str, *, hint: str) -> None:
    """Run `cargo test -p {package} --lib` and assert all tests passed.

    Aggregates ALL `test result: …` lines (cargo emits one per test
    binary; the workspace can produce several) and asserts the total
    failure count is zero and the total pass count is positive.
    """
    proc = _run_cargo_test(package)
    combined = proc.stdout + "\n" + proc.stderr

    summaries = _RESULT_LINE.findall(combined)

    assert proc.returncode == 0, (
        f"cargo test -p {package} --lib exited with {proc.returncode}.\n"
        f"{hint}\n"
        f"--- last stdout ---\n{proc.stdout[-2000:]}\n"
        f"--- last stderr ---\n{proc.stderr[-2000:]}"
    )
    assert summaries, (
        f"expected to see 'test result: …' summary lines from cargo test, "
        f"got none.\n--- stdout ---\n{proc.stdout[-2000:]}"
    )

    total_passed = sum(int(p) for _, p, _ in summaries)
    total_failed = sum(int(f) for _, _, f in summaries)

    assert total_failed == 0, (
        f"{total_failed} {package} unit tests FAILED — {hint}\n"
        f"--- last stdout ---\n{proc.stdout[-2000:]}\n"
        f"--- last stderr ---\n{proc.stderr[-2000:]}"
    )
    assert total_passed > 0, (
        f"expected at least one {package} unit test to pass; saw zero. "
        f"Did the test binary fail to compile?\n"
        f"--- last stdout ---\n{proc.stdout[-2000:]}"
    )


# --------------------------------------------------------------------------- #
# Regression checks
# --------------------------------------------------------------------------- #


def test_turborepo_scm_lib_tests_pass() -> None:
    """All `turborepo-scm` unit tests must still pass.

    The crate's test surface covers the trickiest interaction points
    for an input-hashing optimization: tracked-vs-modified-vs-deleted
    classification (`git_index_regression_tests::test_modified_tracked_files_detected`,
    `test_deleted_tracked_files_excluded`), parent-directory glob
    handling (`test_inputs_explicit_include_finds_gitignored_files`,
    `test_turbo_default_plus_include_finds_gitignored_files`), config-
    file inclusion (`package_deps::tests::test_get_package_deps`),
    and the `RepoGitIndex` partition invariants.

    Pre-fix: passes. Post-fix (the canonical fix): passes — the
    optimization is added behind the same status-precedence rule the
    existing tests already enforce. A naive overcorrection that, for
    example, reuses ls-tree OIDs without checking status entries
    regresses several of these tests.
    """
    _assert_cargo_lib_tests_pass(
        "turborepo-scm",
        hint=(
            "the agent's input-hashing fix likely broke an invariant the "
            "existing tests already pin down (e.g., reused a stale ls-tree "
            "OID for a modified or deleted file, or mishandled untracked / "
            "parent-directory glob matches)."
        ),
    )


def test_turborepo_lockfiles_lib_tests_pass() -> None:
    """All `turborepo-lockfiles` unit tests must still pass.

    Pnpm parsing + subgraph extraction is exercised by
    `pnpm::tests::*` and parser-roundtrip tests. The lockfile presize
    optimization is purely an allocator hint — these tests assert the
    semantics of the resulting maps and so must continue to pass
    regardless of whether the agent added presize calls. A buggy
    presize formula (e.g., one that undersizes the map and silently
    drops entries on grow) would fail multiple of these tests.
    """
    _assert_cargo_lib_tests_pass(
        "turborepo-lockfiles",
        hint=(
            "the agent's lockfile presize fix likely altered pnpm parsing "
            "semantics (e.g., undersized a HashMap that then dropped "
            "entries during grow, or perturbed iteration order in a way "
            "that breaks subgraph extraction)."
        ),
    )


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v", "--tb=short"]))
