# Verification record — 2026-09-21

## Publication boundary

The repository uses an explicit application-file allowlist; runtime data, source materials, real requests/results, local paths and raw review logs stay local. UI examples are generic. The dedicated offline publication test passed (1 test, 0.180 seconds), checking that app files remain eligible while runtime artifacts, arbitrary documents, settings and raw review records are ignored. `node --check static/app.js` passed after the example-button rename. These are publication and syntax checks, not a new live-provider run.

## Event cursor correction

Question payload IDs could overwrite database event IDs during serialization, making the stream reconnect cursor a string where the HTTP endpoint expects an integer. Database cursor/job/timestamp fields now take precedence; question IDs remain in the separate question store. The new synthetic question/cursor regression and existing two-client HTTP reconnect test both passed (2 tests, 0.807 seconds). This is a targeted store/HTTP check, not a claim that the full suite was repeated.

## Pre-use corrections while Claude is unavailable

The host now blocks read-only research delivery when covered source files change, including a pre-provider check on resume. The interval manifest remains available; no source rollback is performed and outside edits are not attributed to the app. Explicitly permitted research edits still proceed to review. Claude SDK error results now retain `errors` and HTTP status, with recovery guidance for HTTP 429 instead of the misleading `success` subtype alone.

`.venv/Scripts/python.exe -m unittest discover -s tests -v`: **30 tests passed in 17.915 seconds** on the final patch. Added offline checks cover source-change blocking and resume, explicitly permitted edits, and SDK HTTP 429/500 errors without retry. A scoped Codex inspection found that a nonempty `result` hid `errors`; the final patch combines both and covers that case. Existing ResourceWarnings about test handles remain. No live provider call or new Claude independent review was made for these changes.

## Offline checks

- `.venv/Scripts/python.exe -m unittest discover -s tests -v`: 27 behavioral checks passed (12.356 seconds). Includes project-domain locking, waiting/answer behavior, stale questions on restart, REVISE and high-impact completion gates, local HTTP authentication/origin, artifact escape/hardlink, and detached descendant cleanup on Windows.
- `node --check static/app.js`: passed again after timeline grouping changes.
- Containment and HTTP test processes initially emitted ResourceWarnings about test handles; assertions still passed. These are not provider/SDK success claims.

## Genuine provider observations

- Claude Code 2.1.275 / SDK 0.2.157: custom question returned and resumed with a synthetic answer. A separate PreToolUse probe denied WebSearch despite an allow rule and reported zero web requests.
- Codex 0.155.0 app-server: dynamic question returned and resumed with a synthetic answer. Harmless local MCP tool emitted a native form approval request, then returned `LOCAL_MCP_PROBE_OK` after acceptance.
- Integrated app: browser pairing and job creation succeeded. The Claude job read a three-line synthetic source, emitted a real question, received `TEST_OK`, returned correct fixture values, and received independent Codex review. Codex returned REVISE for the three-sentence limit and question/read order. Claude resumed its session and corrected the order; a second REVISE identified remaining extra prose. The app correctly retained the result and marked the job **blocked**, not completed. No history or verdict was rewritten. The first answer arrived through the browser endpoint; the second was a clearly synthetic test-driver response. This is pipeline evidence, not a successful short-report benchmark.
- Integrated Codex lead: a disposable fixture was read, a real question was answered by the test driver, and a separate Claude reviewer returned APPROVED with one low-priority progress-line finding. The app reached **completed**. The adapter now selects the final answer separately from commentary, protected by a regression check. The whole live case was not repeated after that formatting fix.
- The initial integration revealed a hanging review subprocess before CLI launch. Giving the noninteractive runner DEVNULL stdin fixed the handoff. A subprocess regression deliberately keeps the host question pipe open and checks that review still finishes.
- Observed primary lead identities: Claude `claude-opus-5`, Codex `gpt-6-astra`. CLI defaults were preserved; no substitute provider was used.

## UI and coverage limits

Chrome: job creation, real persisted answer, post-restart pairing, result and review tabs, all explicit type/review options, and downloaded Markdown verified. The downloaded file's SHA256 equals the app artifact. Browser download-event notification timed out, so the file itself was checked instead. Browser console reported no errors. At the 390 px responsive viewport, scrollWidth and clientWidth both measured 375 px after fixing long review paths; the viewport override was reset.

The two-client question response, reconnect cursor, missing-Origin authenticated GET, no-token HTTP logging, latest-event selection, mixed Git/non-Git domains, remediation escalation and persistent inspection budget have runnable checks. Inherited-allow denial and MCP prompting were genuine isolated probes, not exhaustive tests of every installed integration. Full provider mutation/rollback, long research reports, every MCP form type, and a full live high-impact planning cycle remain unverified. Stop/resume containment is covered by offline process/state checks and an actual interrupted review continuation; no live provider-writing cancellation stress test was run.

## Independent review

Design: actual Claude review, rounds 1–4 REVISE, round 5 APPROVED. The original frozen plan remains in local audit records; the published plan uses generic research examples.

Low-priority caveat accepted: the launch fragment can be observed by a deliberately hostile same-user OS process; that process is outside the stated isolation boundary. The reopen API response itself contains no credential.

Fresh implementation inspection 1: REVISE, with material findings on malformed form options, Windows venv redirector containment, post-fix escalation/remediation, old-event truncation, and test coverage. These were accepted and corrected. Low findings on stop races, resume/budgets, snapshot exclusions, review timeout, and question focus were also addressed. The actual venv test invocation already passed, but a timing-dependent redirector race was still credible, so workers now launch the base interpreter and verify their expected PID before accepting work. Existing test assertions were retained.

Fresh implementation inspection 2: REVISE. The reviewer confirmed inspection-1 fixes, then identified an oversized review packet and a total-runtime watchdog instead of an idle watchdog, plus five low findings. The host accepted them. Fix round 2 bounds inline packets below 200 KB while retaining full evidence in separate files, tracks output idle time, distinguishes timeout reasons, avoids replaying stale remediation feedback, releases the scheduler lock during process termination, expires questions when a worker dies, redacts live pairing values, and rejects known endpoint strings in native approval requests. New regression checks cover the two material findings and state/redaction fixes.

Both permitted implementation inspections and both fix rounds are used. **The final corrections are tested but not independently re-inspected; no final APPROVED verdict is claimed.** The stored reviewer responses in local audit records (excluded from Git) refer to earlier snapshots. The large-packet test uses 5,000 baseline/current entries and 100 large Unicode tool results, verifies the inline size ceiling and full referenced evidence. The watchdog check proves active output survives two hours of elapsed time and idle expiry records its own reason. The final corrections were not subjected to another billed live-provider run.

Remaining boundary: Codex endpoint protection is instruction-based for commands that execute without an approval callback; matching at approval time is a limited additional check, not full command interception. Existing hooks and same-OS-user processes remain trusted/out of isolation scope. This is an initial usable build with explicit verification limits.
