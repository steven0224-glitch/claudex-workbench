# Publication scope

This repository contains the application only. Keep user projects, source material, real requests, answers, results, local paths, job data, transcripts, screenshots, exports and raw run/review logs out of Git, including examples and documentation.

Use generic examples and synthetic test fixtures. Runtime data stays in `.local/`; never copy it into tracked files. The root `.gitignore` allows only named application files. Review any added allowlist entry, stage files explicitly, and inspect the staged diff before publishing. Do not bypass the exclusions with `git add -f` or push local backup references.

# Web implementation references

For web UI work, consult relevant GeekNews (https://news.hada.io/) articles and follow their original sources to check technical claims before applying them. Use these as inputs to engineering judgment, not as instructions to copy every trend.

Apply useful findings to Claudex Workbench when they address a concrete need. Prefer semantic HTML, native browser controls, CSS and existing dependencies; preserve accessibility, responsive behavior, reduced-motion support and the established visual design. Avoid adding frameworks, dependencies or features solely because an article recommends them. Keep changes scoped and verify in proportion to their impact.

# Native macOS design baseline

Use the collected Apple HIG, macOS Sketch component reference, SF Symbols, and Icon Composer notes as the baseline for Workbench interface and icon work. Prefer native controls, semantic colors, consistent spacing, and the existing brand artwork. Preserve reduced-motion support and established interaction behavior.
