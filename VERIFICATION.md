# Verification record — 2026-09-21

## Bounded continuation and process cleanup

The offline suite passed 46 tests in 15.538 seconds. Added synthetic checks cover propagation of one-call Claude approval, preservation of the latest feedback and cumulative review count, the six-review ceiling, repeated-findings termination, process-spawn failure, assignment failure, and retained project locks when cleanup cannot be confirmed. Additional checks cover broken-pipe cleanup, BLOCKED resume without a fix call, and persisted verdict recovery after a post-review failure, including rejection of stale approval and explicit-budget re-review of a changed report. Added checks also cover files changed during review, the unchanged read-only budget guard, and silence for retained terminal workers. Ordinary resume rejects a stalled job. Existing tests were retained; their process fixture emits ResourceWarnings about its own open pipes.

A disposable copy passed the approval contract check; restoring the faulty empty approval decision made the same check fail. This is a positive/negative verifier check, not a live-provider result. JavaScript syntax and diff whitespace checks passed. Independent inspection and live evidence for the final snapshot remain in local audit records; these offline results alone do not imply independent approval or full end-to-end coverage.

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

At the initial implementation checkpoint, both permitted inspections and fix rounds had been used. Those corrections were tested but had not yet been independently re-inspected. Subsequent bounded continuation is recorded at the start of this document. The stored reviewer responses in local audit records (excluded from Git) refer to earlier snapshots. The large-packet test uses 5,000 baseline/current entries and 100 large Unicode tool results, verifies the inline size ceiling and full referenced evidence. The watchdog check proves active output survives two hours of elapsed time and idle expiry records its own reason. The final corrections were not subjected to another billed live-provider run.

Remaining boundary: Codex endpoint protection is instruction-based for commands that execute without an approval callback; matching at approval time is a limited additional check, not full command interception. Existing hooks and same-OS-user processes remain trusted/out of isolation scope. This is an initial usable build with explicit verification limits.

Recovery checks now include the repeated-findings stop on a persisted verdict and an extension snapshot running without the shared scheduler lock.

Mixed CRLF, LF and lone-CR report content is preserved byte-for-byte through write, saved verdict and recovery; the recovery regression exercises all three.

Extension requests are queued first. The existing run-time baseline check executes outside the scheduler lock before the pending two-review increment is saved. Detected read-only baseline changes cancel that increment and suppress another extension; capped nonextendable states no longer suggest an unavailable button. The new continuation tests check the pending and confirmed budgets separately.

## Evidence preflight and recovery follow-up

Offline suite: 53 checks passed. Added regressions cover clearing a queued extension on repeated findings, invalidating and restoring deleted/non-UTF-8 reports without resetting counters, excluding invalidated verdicts from repeat detection, required-path validation, and blocking inaccessible files before model invocation or review-count consumption. JavaScript syntax and diff checks passed. Installed Codex 0.155.0 runtime checks accepted `codex -p claudex-review sandbox` without a platform subcommand: supplied files were readable, and a deliberately absent synthetic file blocked review before the model runner started. The preflight now reads only the first 4 KiB per file; full content integrity is outside this gate. Claude preflight establishes OS readability only. Original research results and raw runtime records are not part of this repository.

## Plan retry and diagnostic limits

The final 60-test offline suite passed. New synthetic checks cover persisted-plan reuse, regeneration after project/reference changes or REVISE, bounded error text with a complete downloadable receipt, and the empty CODEX_HOME / timeout cleanup path. Existing tests were unchanged. External reference reuse checks use size/mtime/error state, not content hashes; tests do not establish live-model reasoning quality.

The optional downloadable receipt is excluded from review deliverables and evidence inputs. Synthetic file-lock checks confirm that failure to write this optional copy preserves the primary receipt and the original gate outcome.

Two Claude inspections returned APPROVED with low findings. The final small correction uses unique host-reserved receipt names, exclusive creation and per-run source pointers; new regression coverage verifies preservation of user preflight.json and historical receipts. That last correction was tested locally but not sent through a third model inspection because the inspection cap was two.

## Per-job model controls and bounded delegation

The full offline suite passed 67 tests in 31.789 seconds. After adding a timeout regression, the focused execution suite passed 8 tests in 1.739 seconds. The final focused run also checks MCP approval prompting for read-only code helpers. Coverage includes persisted validation, provider-specific settings for work/review, start/resume/turn protocol arguments, child session isolation, the two-call cap, recursion/off gates, cancellation and timeout cleanup. Synthetic Codex config responses also cover null apps and tool maps. JavaScript syntax and diff whitespace checks passed.

Disposable live probes exercised Codex-to-Claude file reading and result return, and Claude-to-Codex tool-free result return. Both returned the expected synthetic marker and retained the parent session ID. A separate reverse file-read probe reached the child's MCP approval request and stopped without answering it. Codex reported the requested model and low effort; Claude reported the requested model but no effective-effort field. These probes do not certify every model/effort combination, every MCP integration, or OS-level isolation for Claude.

The workbench settings form was inspected in Chrome. An invalid model ID submitted through the form was rejected before job creation. Model suggestions are editable examples, not an account availability catalogue. Runtime requests, paths and raw probe records are excluded from publication.

## Compact layout and glass controls

The visual refinement changes HTML/CSS only. Chrome inspection covered the desktop work view, two-column composer, and a 390 by 844 viewport. The desktop composer fit without scrolling (726 px client and scroll height); the narrow composer had no horizontal overflow and retained a visible sticky submit action. Native Space toggled the subagent switch on and off, all 12 existing form controls retained their IDs, and the small-screen question link reached the question section. The source/visual reading order now agrees, with the policy section retained at narrow widths. No job was submitted during this visual check.

JavaScript syntax, diff whitespace, and the existing eight execution-settings tests passed. A mechanical design assessment informed typography and alignment corrections; its remaining generic shadow and padding heuristics are not accessibility certification. Reduced-motion, reduced-transparency, increased-contrast and forced-colors styles are included, but OS preference emulation and screen-reader testing were not performed. Browser console inspection reported no errors. Screenshots, real task text, local paths and runtime records remain outside the repository.


## Follow-up workflows and Science handoff

The current offline suite passed 77 tests. Checks cover decision persistence, read-only follow-ups, conflict-checked restoration, evidence hashes, time/call limits, and Science result preservation and duplicate-child prevention. Science CLI status checks cover missing installation, stopped/running state, detached launch, timeout, malformed output, and redaction of CLI failure output. A subsequent boundary correction preserves the full original request in a required source file and reserves two internal evidence slots; the focused workflow suite passed 10 tests, including a maximum-length request with 100 existing required files. JavaScript syntax and staged whitespace checks passed. Existing tests emitted ResourceWarning messages; no test failed.

The Science CLI launch/status check succeeded locally. This confirms daemon availability only, not authentication or model readiness. Science task submission remains an explicit manual handoff; no private task-submission API is used. Saved request text can be reopened through the existing authenticated artifact endpoint. The live roundtrip was attempted in a separate synthetic Science project, but Windows Computer Use stopped because it could not establish the browser URL for policy enforcement. No Science response was imported and no live Claude-to-Codex continuation was started. The three-party model roundtrip remains unverified; the offline handoff tests do not substitute for it.

The current UI also includes decorative WebGL surfaces, opaque result tabs, a full-width report, and collapsed follow-up/history controls. Earlier Chrome checks covered tab switching and scrolling; this run does not claim fresh performance benchmarks or accessibility certification for those prior changes. Runtime fixtures and raw results stay outside Git.


## Scoped Science MCP bridge

The full offline suite passed 80 tests. A later crash-recovery correction reuses a child persisted before its parent link was saved; its focused three-test MCP suite passed, including an injected crash followed by restart and identical submission. A real stdio MCP client initialized the connector, enumerated its three tools, retrieved an explicitly shared synthetic request, submitted a Unicode multiline report twice, and observed one read-only follow-up. Provider launch was stubbed: this proves the transport/state boundary, not Science model execution. Tests also reject unpublished/revoked requests, changed-result overwrite, incorrect credentials, cross-origin requests, and use of the bridge key on normal application endpoints. JavaScript syntax checks passed.

The bridge uses the existing authenticated loopback application with a separate persistent handoff-only credential. Only user-shared handoffs can be read or submitted. Results are persisted before optional continuation; identical retries reuse the original child. No Science credentials, private database modification, automatic tool approvals, or sandbox disabling are used. The installed SDK is explicitly pinned to MCP 2.2.0 and uses MCPServer. Science registration and its sandbox permissions still require a real connector smoke test; local stdio testing does not establish those permissions.

### Science sandbox-compatible transport preparation

Actual Science registration rejected the external workbench Python path as unreadable in its Windows sandbox. The installed Science runtime has Python and MCP 1.27.1. A new optional mailbox transport uses that runtime and a narrowly authorized local exchange directory; it needs neither loopback networking nor a second database manager. The existing HTTP transport remains available to other clients. Setup now uses the accepted connector name and the actual command-line / KEY=value field formats.

Four focused tests passed, including a real stdio client launching Science's bundled Python outside its sandbox. With an unusable HTTP URL, the mailbox retrieved a synthetic shared request, stored a multiline Unicode result twice without launching a child when disabled, and rejected unshared/revoked requests, changed results, and malformed credentials. No provider calls occurred. This verifies runtime compatibility and the mailbox, not Science's sandbox grants or a live Science analysis. Applying the displayed path permissions, restarting Science, and calling the connector from Science remain required.

The subsequent Science sandbox attempt rejected a single-file read grant: its Windows policy requires an existing directory. Setup now exports only the connector source to a dedicated private directory and proposes that directory as the read grant. Export byte equality and directory contents were checked; the corrected Science sandbox connection is not yet verified.

A subsequent live synthetic roundtrip completed: Science loaded the local connector, called get_request, returned its report through submit_result, and automatically created a read-only Claude synthesis followed by Codex final review. The final job reached completed/done with one APPROVED review and no findings. The arithmetic was sum 12 and mean 4, with synthetic-input and execution-evidence limitations retained. Earlier attempts remain recorded: one fixture included unrelated old runtime files, and one programmatic setup passed an unexpanded model alias to the CLI. The successful review used the canonical model ID. This establishes the exercised handoff path, not general security certification or scientific validation. Raw reports, IDs and runtime records remain private.


### Direct conversation requests and joined Science history

The offline suite passed 84 tests. Focused workflow checks cover idempotent message submission, changed-payload rejection, inherited read-only/model settings, ordered dependency acquisition, failure blocking, lineage isolation, and Science report hash changes. Headless Chrome checks cover the composer and retry ID, joined chronological Science/Claude/Codex messages, stable message DOM, state updates, expandable panels, and mobile overflow. A separate replay rendered the previously persisted synthetic Science report, Claude synthesis and Codex approval together, without additional model calls. An independent review reproduced and then verified fixes for stale Science cards after integrity failure and loss of a draft edited during submission. Runtime records, replay inputs and screenshots remain local and excluded from Git.


### Composer model controls and account usage

The offline suite passed 87 tests, including settings inheritance and permission preservation, absent quota values, cache reuse, and timeout during subprocess cleanup. Headless Chrome verified model candidate selection, effort updates, request payloads, quota bars, unavailable windows and mobile width. Live read-only control requests through the installed Claude and Codex CLIs returned account quotas without starting model turns. Both probe process trees use Windows Job containment; no credential files are read and only normalized quota fields reach the browser. An independent check confirmed the cancellation cleanup correction.
