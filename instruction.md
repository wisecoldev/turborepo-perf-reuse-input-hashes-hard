## Task

turbo runs against our biggest monorepo feel laggy before any task even
starts — the warm-cache `--profile` trace shows real time piling up
inside file hashing for the packages that pin explicit `inputs` in
turbo.json, and there's also some allocator-shaped time around the
lockfile parser. the runs are correct, just slower than they should be.
trim the pre-task setup work without changing what turbo actually
computes.

## General instructions

- The code repo is at /repo/turborepo.
- You are inside of a Docker container. You may not be able to perform all operations you would normally be able to do on a local machine. Dependencies have not been pre-installed, and you may need to install them yourself.
- You are expected to act autonomously as a software engineer to complete tasks you are given.
- Do not stop until you feel you have completed the task and your code changes can be merged.
- You may need to use software engineering skills like analyzing the codebase, researching technologies, running services, analyzing logs, etc. to complete the task. Not all tasks will be solvable by reading source code alone.
