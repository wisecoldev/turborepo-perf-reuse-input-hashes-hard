## Reproducing

The image is set up with a working turborepo build environment and the
cargo registry pre-warmed. The first `cargo build`/`cargo test` will
materialize the pinned nightly toolchain and compile the workspace
(roughly 5-10 minutes from cold); subsequent invocations are
incremental.

1. Get a working binary:

       cd /repo/turborepo
       cargo build -p turbo

2. Build a small fixture monorepo in a tempdir and run `turbo run`
   under `--profile=trace.json --skip-infer --force --ui=stream`. The
   `--profile` flag emits a chrome-trace-format JSON file that any
   chrome-trace viewer can render. Do a first-run-then-warm-run dance
   — the second invocation against the same tempdir is the
   representative warm-cache trace.

3. The integration tests under `crates/turborepo/tests/` show how to
   set up fixture monorepos programmatically. Pick a fixture under
   `turborepo-tests/integration/fixtures/` that has at least one
   package using explicit `inputs` (check the `turbo.json` files —
   some fixtures pin them, others don't).

4. The two areas worth digging into:
   - The path that hashes a package's input files when the package
     pins explicit `inputs` in `turbo.json`. The same matched files may
     be getting read more times than necessary across a single run.
   - The lockfile parser, particularly how it builds its in-memory
     dependency lookup tables after parsing.

## What to think about

- The crate that handles file hashing is `turborepo-scm`. Spend some
  time understanding what data it already collects up front about the
  workspace before any per-package hashing call happens. The pieces
  that get computed once and cached for the whole run are worth
  cross-referencing with what the per-package input path is doing.
- A hot file-hashing fix has to handle status correctly. Modified,
  deleted, and untracked files behave differently from clean tracked
  ones; whatever you build must distinguish them. The existing crate
  has the machinery for this distinction — find it and reuse it
  rather than reinventing.
- For the lockfile parser hotspot: standard-library `HashMap` grows
  by doubling when initialized at default capacity. When the input
  has predictable counts already known at parse time, the growth
  pattern shows up as allocator time in profiles. The win is small
  but real.
- The fix must preserve correctness on edge cases. The existing test
  suites exercise tracked-vs-untracked-vs-modified file handling,
  parent-directory inputs, gitignored files explicitly listed in
  inputs, and lockfile parsing edge cases. Keep them green:

       cargo test -p turborepo-scm --lib
       cargo test -p turborepo-lockfiles --lib

## Things to skip

- Bumping the file-read buffer size in the file hasher. The cost is
  not in the buffer size; it's in *whether the read happens at all*.
- Tuning rayon thread counts. The hasher already runs in parallel;
  the per-thread efficiency isn't the bottleneck.
- Caching `hash_objects` results across calls. Cache invalidation on
  file mutation is its own problem and orthogonal to the actual win
  here.
- Adding `tokio` async to the file-hashing path. The hasher is
  CPU+I/O bound and the existing parallelization is correct.
- Replacing the YAML parsing library used by pnpm lockfile parsing.
  The parser library itself is fine; the post-parse work is where the
  allocator time accumulates.
- Reverting any tracing instrumentation. `tracing` spans are nearly
  free when no subscriber is attached, and removing them obscures
  future profiling.

Do NOT just wrap the hashing call in a memoization layer or add a
`tokio::time::timeout` to anything. The opportunity is to *not do*
the redundant work in the first place.
