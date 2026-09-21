# Publication scope

This repository contains the application only. Keep user projects, source material, real requests, answers, results, local paths, job data, transcripts, screenshots, exports and raw run/review logs out of Git, including examples and documentation.

Use generic examples and synthetic test fixtures. Runtime data stays in `.local/`; never copy it into tracked files. The root `.gitignore` allows only named application files. Review any added allowlist entry, stage files explicitly, and inspect the staged diff before publishing. Do not bypass the exclusions with `git add -f` or push local backup references.
