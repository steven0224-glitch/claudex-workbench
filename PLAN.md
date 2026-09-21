# Claudex Workbench — implementation plan

Status: requirements settled through a Korean, one-question-at-a-time interview; technical plan pending independent Claude review.

## Confirmed product decisions

- Local browser application on this Windows PC; Python backend invokes the existing subscription-authenticated Claude and Codex CLIs. No new API key or hosted model backend.
- Development plus research/document tasks. Multiple jobs may run concurrently. One shared chronological activity stream per job, with provider labels, expandable tool details, prominent questions, and result artifacts.
- Automatically recommend/assign a lead using a transparent task-type rule, with a per-request provider override. Lead owns delivery; the other provider reviews when appropriate. CLI-configured model defaults; never silently substitute a provider or model.
- Ask the user only when a consequential decision or actual permission is needed. Other jobs continue while one waits.
- Edit the selected source project directly, without worktrees. Serialize app-launched modification jobs for the same/overlapping canonical project roots, including child folders. This does not lock external editors or other CLI sessions.
- Reuse installed user/project/local skills, hooks and MCP configuration for the lead. Do not rewrite global configuration. Reviewers use the existing isolated review configuration.
- Small fixes: lead only. Multi-file behavior change: final independent review. Architecture/deployment/data changes: plan and final independent review. Expose the effective review mode; bounded rounds (up to 5 plan rounds, up to 2 final inspections), never manufacture approval.
- Research reads relevant files discovered within the selected project folder. Generic scenario: critical review of supplied research material.
- Research uses supplied/local material. Request new literature with the claim, evidence gap and required source criteria; do not silently search for it. Separate observed evidence, inference and unvalidated hypotheses; cite inspected files/pages and disclose extraction gaps.
- Source project rules must be read. Preserve approved research history and original documents unless the request explicitly asks for edits.
- GitHub private repository for app code, plans, tests and setup. Exclude credentials, local runtime settings, job databases, research sources and run transcripts.

## Approach and boundaries

Use a small Python application, SQLite for durable jobs/events/questions, and static HTML/CSS/JavaScript. Use the official `claude-agent-sdk` only for its established Claude transport/permission/interrupt support; Codex uses the locally generated app-server JSON protocol. Avoid UI frameworks, packaging and a new orchestration framework.

The installed claudex-loop runner is a one-shot independent review worker. It is not an interactive host: Codex exec uses never-approve and Claude has permission prompts disabled. Reuse it for independent review, not for the lead's interactive conversation. Do not edit the installed runner. Locate/configure it by an explicit path with a portable default under the user's home.

The application host owns jobs, scheduling, human questions, artifacts and stage transitions. Leads use interactive transports and inherit CLI configuration. Codex uses `initialize`, `thread/start`, `turn/start`, observed notifications, request/approval replies and interruption. Claude SDK uses the installed CLI path, `setting_sources=[user,project,local]`, the default Claude Code system prompt with appended task instructions, streaming messages, `can_use_tool`, and hooks. Investigate and live-probe compatibility before relying on the transport.

Show only observable assistant messages, tool calls/results, status and review artifacts. Do not expose private reasoning. Only label a skill, MCP tool, or hook as executed when an event actually supports that claim; configuration presence is not execution proof. Redact credential-shaped fields and avoid exporting raw environment/config values.

Tasks have a request, canonical project path, type, lead, review mode, status, current phase and durable event history. An initial request can suggest research/code type; the user can override it. Use conservative visible defaults and let the lead flag a review-level escalation. For development, record initial Git state without stashing/cleaning/resetting user work. Isolate changes already present in the baseline from app-authored changes in manifests and final evidence. Non-Git projects remain supported for task execution; do not claim a Git inspection where none exists.

For research, the lead's final report is a deliverable, not an authority over the independent reviewer. Review input contains the original request, applicable constraints, source/artifact manifest and actual artifacts. Implementer self-assessment is not substituted for evidence. The reviewer checks local sources, cannot run tests or edit files, and reports verdict/findings/coverage/limitations. Unknown or unavailable evidence must remain a limitation or BLOCKED. Final delivery is blocked on material unresolved findings; user-visible failure does not count as approval.

The app should provide a host `ask_user` bridge as needed in addition to native questions, and surface real approval requests. The UI can answer questions or deny approvals, stop a job, and resume an interrupted job using a recorded session when supported. On application restart, formerly running jobs become interrupted, never completed or silently rerun. Preserve completed artifacts and show the resume strategy honestly. Process cancellation must release locks only after the subprocess stops. CLI initialization and output waits have timeouts; user-waiting time is treated separately.

Existing CLI configuration is trusted local configuration, not an OS security boundary. The app enforces its own HTTP/path/approval boundaries. Research source policy requires prompt instructions and available tool gates; do not claim arbitrary inherited MCP/hooks/commands are fully sandboxed by the browser app. The independent reviewers retain their stronger existing restrictions. A quota/auth/compatibility failure is shown with a recovery action; no provider fallback without the user's choice.

## Local web boundary

- Bind only 127.0.0.1. Validate Host and Origin; same-origin requests only. Require a per-launch random token for APIs/events (bootstrap via same-origin page with no CORS). Never print the token in logs or include it in Git artifacts.
- Validate JSON size/type/enums and existing absolute project directories. Parameterized SQL, bounded event payloads, no arbitrary shell-command API.
- Resolve artifact downloads under the job artifact directory and reject traversal/symlink escape. Render text with DOM textContent, no unsanitized model HTML. User files are not publicly served as static app assets. HTML artifacts may be downloadable initially rather than executed in the app origin.
- Store job data in gitignored `.local/`. Defaults and environment-specific CLI paths are separate from tracked source.
- A fake provider is test-only, clearly labeled, and must never be reported as a live Claude/Codex result.

## Screen and behavior

Subject: a personal development/research workbench. Main job: see work and intervene without copying messages between agents.

Left column: app identity, new request, running/waiting/completed jobs. Center: request header, phase/lead/reviewer labels, chronological activity. Right context rail: pending questions and generated artifacts/review evidence. Responsive collapse on narrow screens; keyboard focus and reduced-motion behavior.

Visual tokens: cool fog #F3F5FA, white #FFFFFF, ink #263047, muted #6D7890, Claude clay #B36548, Codex teal #187C78. Use Segoe UI Variable / Malgun Gothic for Korean body, restrained Bahnschrift for English identity, Consolas for tool data. Signature: paired provider activity markers along one shared timeline. No decorative metrics, fake sample runs or invented success states in the default view.

Initial proof is a working vertical slice: create a job, observe genuine provider events, receive a real question, answer, resume, independent cross-review, inspect artifacts. Research benchmark itself is not pre-filled with fabricated content; do not execute a real research review until the app workflow is ready and a concrete source folder is selected.

## Files and proof

Expected small layout: `app.py` (HTTP/store/scheduler), `providers.py` (provider transports + isolated review), `static/` UI, `tests/test_app.py`, `requirements.txt`, `start.ps1`, README and this plan. Split a file only where it makes the actual flow easier to audit.

Exit proof:

1. `.venv/Scripts/python.exe -m unittest discover -s tests -v`: behavioral checks for overlapping project locks, pending-question isolation/one-time answers, cancellation/restart states, review failure/REVISE gates, and HTTP origin/path/input boundaries; mocked transport transcript checks are labeled offline.
2. `node --check static/app.js`: JavaScript syntax, plus browser interaction checks for job creation, selection, answer, stop/resume, reconnect and responsive layout.
3. A disposable local fixture with a genuine short Claude and Codex exchange and an actual user-question bridge; record provider/session identity, actual outcome and gaps. No real research mutation or remote publication in smoke tests.
4. Independent fresh Claude inspection of the actual app diff after the main checks; preserve findings/coverage/limitations. Any unreviewed changes are disclosed.
5. Git tracked-file and secret-pattern checks before private GitHub push; verify remote commit afterwards. No live jobs/data/credentials in tracked files.

## Evidence inspected during design

- Local installed `claudex-loop/scripts/runner.py`: command(), execute(), review/build prompt and manifest generation.
- Local CLI versions: Claude Code 2.1.275 and npm Codex 0.155.0. `claude --help` confirms streaming input/output and host permission prompts. Codex app-server exports JSON schemas, generated into scratch work/protocol.
- Official Claude Python SDK and permission docs: https://code.claude.com/docs/en/agent-sdk/python and https://code.claude.com/docs/en/agent-sdk/permissions . Setting sources and CLI path are explicit options; live subscription compatibility still needs a probe.

## Open technical checks (not user preference questions)

Prove Claude SDK subscription login + custom question callbacks with installed CLI; Codex native/dynamic question and approval response support; which hook/MCP lifecycle events are actually observable; cancellation and restart semantics. If any required capability fails, report it and revise the plan instead of substituting a simulated success.
