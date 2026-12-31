# Changelog

## v0.14.4 — 2026-12-31

- Explain how to inject the master password at launch and protect process environments, legacy files and backups. Recommend trusted certificates and verified TLS for remote connections.
- Documentation and release metadata only. Runtime behavior and governance are unchanged.

## v0.14.3 — 2026-12-29

- Reject empty, null or undecodable JSON reads with an explicit API error. Keep legitimate empty write acknowledgements.
- Keep empty write acknowledgements and stop quoting unreadable response bodies in the diagnostic.

## v0.14.2 — 2026-12-29

- Add bounded `secret set --stdin` input, retain hidden prompts and legacy `--value` compatibility, and warn about command-line exposure on stderr. Reject invalid or conflicting stdin before unlocking the credential store.
- Default current setup examples to TLS certificate verification and clarify encrypted-store scope and legacy plaintext cleanup.
- Clarify current audit persistence boundaries and retain historical verification evidence.

- Add layered PR/push CI, weekly full/compatibility runs, and full release checks with verified wheel artifacts.

## v0.14.1 — 2026-12-27

- Fixed execution failures and unknown outcomes being returned with a successful MCP envelope. Governance completes on the original result before one SDK conversion; the operation executes once.
- Explicit legacy list/text failure carriers preserve JSON shapes while recording truthful error/unknown audit summaries and avoiding false undo records. Ordinary business lists, nested item errors and literal text remain successful.
- Added direct and actual stdio regressions for outcome flags, audit results, a single durable intent, one execution, success boundaries and raw value compatibility. Authorization, durable-intent enforcement, budgets and undo policy are unchanged.

## v0.14.0 — 2026-10-30

### Security and observability (BREAKING)
- **BREAKING:** Writes now require a durable audit intent before contacting the upstream platform. If the audit database cannot accept the intent, the write fails closed; a failed final audit update leaves an unresolved `pending` intent.
- Real writes now commit a durable `pending` audit intent before the upstream call. If audit storage is unavailable, the write does not start; a failed final update leaves a visible pending intent and blocks further writes in that process.
- Audit rows retain outcome metadata instead of full business responses. `AIOPS_WORKFLOW_ID` links calls across a workflow; optional `AIOPS_TELEMETRY=1` emits metadata-only JSON events and `AuditEngine.health()` reports audit failures and pending intents.


## v0.13.0 — 2026-10-15

### Fixed
- The MCP server moved from a top-level `mcp_server` package to
  `truenas_aiops.mcp_server`. Every AIops tool used to ship its own top-level
  `mcp_server`, so installing two of them into one environment merged the two
  into one package: `truenas-aiops-mcp` could start another tool's server, and
  `truenas-aiops undo` wrote audit and undo rows into the other tool's home
  directory. Installs through `uvx`, the Claude Code plugin or the OpenClaw
  bundle were isolated and unaffected. The `truenas-aiops-mcp` command is
  unchanged; only code that imported `mcp_server` directly must now import
  `truenas_aiops.mcp_server`.

## v0.12.0 — 2026-10-15

### Added
- MCP tool annotations derived from each tool's governance `risk_level`, so
  clients can gate approval from `tools/list` alone. `low` tools advertise
  `readOnlyHint: true`; every other tool advertises `readOnlyHint: false` and
  `destructiveHint: true`. The `medium` tier includes deletes and hard
  power-offs, so a tool is never advertised as non-destructive on the strength
  of its tier. `idempotentHint` only repeats an explicit declaration. The exact
  level is published in `_meta` under `io.github.AIops-tools/riskLevel`. These
  are hints for the client; audit and undo are unchanged.

## v0.11.5 — 2026-09-17

### Fixed
- The truncation row attributed a `snapshots` list to `undo_list`, which returns `undos`.

## v0.11.4 — 2026-09-16

### Fixed
- Connections opened by the CLI were never closed at exit. `cli/_common.get_connection` builds
  a connection manager, returns only the connection and drops the manager, and the registry the
  atexit hook reads held managers weakly — so the manager was collected and the hook found
  nothing to close. Nothing server-side leaked, because closing a local socket is all this
  tool's teardown does, but the hook could not tell "nothing to close" from "everything was
  collected", and a teardown that ever does more would have been skipped just as silently. The
  registry now holds a strong reference, pinned by a test that drops the manager the way the
  CLI does.

## v0.11.3 — 2026-09-15

### Fixed
- CLI commands that read the engine without calling an MCP tool now write an
  audit row, as every MCP call does: they run through the same `@governed_tool`
  harness, budget and runaway guard included. Before, an operator's CLI reads
  left no trace in `audit.db`, contrary to the documented guarantee that MCP
  and CLI are audited alike. A test fails if any engine command escapes it.

## v0.11.2 — 2026-09-12

### Changed
- **The ClawHub bundle plugin moved from `@aiops-tools/truenas-aiops` to
  `@zw008/truenas-aiops`**, matching the publisher the skill has always been under.
  ClawHub cannot move a package between scopes — the scope is the publisher
  identity — so this is a republish under the new name; the old name is
  withdrawn. Install with:
  `openclaw plugins install clawhub:@zw008/truenas-aiops`. Nothing about the Python
  package, the CLI, the MCP server or the Claude Code plugin changes.

## v0.11.1 — 2026-09-12

### Added
- **The OpenClaw install path is documented.** The ClawHub bundle channel went
  live but neither the README nor this skill said how to install from it:
  `openclaw plugins install clawhub:@aiops-tools/truenas-aiops`. States the `uvx`
  prerequisite (without it the skill installs but reports `Visible to model:
  no`) and that the MCP server is pinned to this exact release.
- **Where an exported master password lives** is now stated next to the
  instruction to export it: readable by every process the shell starts, and
  kept in shell history.

## v0.11.0 — 2026-09-12

### Added
- **Installable as a Claude Code plugin.** `.claude-plugin/plugin.json` plus a
  root `.mcp.json` make this repo a plugin, so `/plugin install truenas-aiops@aiops-tools`
  delivers the skill and registers the MCP server in one step. The server is
  pinned to the exact package version the manifest declares, so an audit row
  stays traceable to the code that produced it. Nothing about the tool itself
  changed — the CLI and the standalone MCP server work exactly as before.
- **Installable from ClawHub as an OpenClaw bundle plugin** (`@aiops-tools/truenas-aiops`): one install delivers the skill *and* its MCP
  server, pinned to this exact release. `clawhub.ai/plugins`.

### Fixed
- **The skill was invisible to the model in OpenClaw.** Its metadata
  declared `requires.config` (OpenClaw reads that as config *keys*, not file
  paths, so it can never be satisfied), `requires.env` and `requires.bins`
  naming our own CLI — which a plugin user never has on PATH — plus a
  `primaryEnv` that turned a config path into an API-key prompt. Measured on
  OpenClaw 2026.6.35: `Visible to model: no`. It now requires
  `anyBins: [truenas-aiops, uvx]` — either one suffices — with every variable kept
  in `optional.env` (still declared, no longer a load gate), which the same
  command reports as `Visible to model: yes`.
## v0.10.0 — 2026-08-10

### Fixed
- **An undetermined outcome no longer exits as a plain failure.** A write whose response was lost carries *both* `error` and `outcomeUnknown`, and the harness deliberately judges unknown first when writing the audit row — the change may have taken effect, so a blind retry could apply it twice. The CLI guard judged `error` first, so the audit said "may have taken effect" while the exit status told a script it had not happened. The two layers now agree (exit 2, not 1), and a test pins the ordering so it cannot silently flip back.

## v0.9.0 — 2026-08-03

### Fixed
- **`undo apply` replays against the target the original write ran on.** It dispatched the inverse against whatever target the *caller* named — in practice the config's first entry — while the write's own target sat unused in the undo record. On a multi-target config the inverse therefore ran against the wrong host; it only looks harmless because the resource usually is not there, but two hosts holding the same name and the inverse **succeeds on the wrong one, silently**. An explicitly named target still wins. Line-wide: all 24 copies had the identical defect. Caught live in container-host-aiops, where a stop recorded against a Podman target replayed against a Portainer one.

## v0.8.1 — 2026-08-02

### Fixed
- **Docs claimed the tool had never been run against a real appliance.** The skill description, the installer notes, and all three reference guides still said "mock-validated only, not yet verified against a live appliance" — the text published to the skill registries — while reads, governed writes with audit and undo, the WebSocket transport, degraded-pool RCA, replication and cloud-sync had all been exercised against live TrueNAS SCALE 25.04 and 26 appliances. They now point at `docs/VERIFICATION.md`, which records what was checked and what is still open (real S.M.A.R.T. on failing media).

## v0.8.0 — 2026-08-02

### Fixed
- **A replication task's state is read from the task, not from the generic job.** `list_replication` reported `job.state`, which is wrong twice over: `job` does not exist until a run has been triggered in the middleware's current lifetime — so a task the appliance plainly calls `PENDING` came back as `null` — and when it does exist it speaks the job vocabulary (`SUCCESS`/`FAILED`) rather than the replication one (`PENDING`/`RUNNING`/`FINISHED`/`ERROR`), so no reported value ever matched what the appliance and its UI show. Verified against a live TrueNAS SCALE 25.04.2.1 pair replicating over SSH, in all three states. `list_cloudsync` is deliberately unchanged: a cloud-sync record carries **no** top-level state at all, so the job record really is its only outcome signal — verified on the same appliance with a real S3 task.

### Added
- Replication rows carry `error`, `lastSnapshot` and `lastRun`. A failed replication's `error` is the sentence that names what to fix ("Dataset 'tank/empty' does not have any matching snapshots to replicate.") and was being dropped entirely.

## v0.7.0 — 2026-08-02

### Changed (BREAKING)
- **Requires MCP SDK 2.0** (`mcp[cli]>=2.0,<3.0`). `mcp.server.fastmcp` no longer exists in 2.0; the server is now built with `MCPServer` and reports its package version in the stdio handshake.

### Fixed
- **Authentication could never use `auth.login_ex`.** It defaulted the username to empty, which TrueNAS answers with `AUTH_ERR`, and the fallback to the deprecated `auth.login_with_api_key` silently rescued every login — so the tool depended entirely on a deprecated method while appearing future-proof. `login_ex` is now used whenever `username` is configured (both 25.04 and 26 serve it) and its failures are **reported**, not masked: a wrong username used to be papered over. With no `username`, the deprecated call is used and warned about.
- **The method table was pinned to one release's names.** Snapshots are `zfs.snapshot.*` on 25.04 and `pool.snapshot.*` on TrueNAS 26 — each namespace absent from the other — and `service.restart` became `service.control`. Routes now carry candidates resolved against the appliance's own `core.get_methods`, so one build works on both. `smart_test_results` has **no equivalent on 26** and refuses with a teaching error rather than returning an empty list.
- **The CLI printed success for a failed write.** A governed twin returning `{"error": ...}` still produced a green line and exit 0 — live-caught on TrueNAS 26 where the middleware rejected the call outright. Every CLI write now goes through `checked()`: error → exit 1, undetermined → exit 2.
- **The pool RCA sanitised the pool name but not its status.** Unlike the sibling tools, whose RCAs are handed already-sanitized ops output, this one receives RAW `/pool` records — so appliance-controlled text reached a finding an agent reads without passing the control-character filter. `.upper()` is not a sanitiser. A line-wide sweep confirmed this repo was the only one affected; the other RCAs re-stringify values their ops layer already cleaned.
- **`undo apply` works from the CLI.** Every write tool is imported lazily inside its own CLI command, so a CLI-driven undo ran in a process where the inverse tool was never registered and failed with "inverse tool is not registered" — for every write tool. Only the MCP entry point, which imports the whole server, worked.

### Added
- **JSON-RPC 2.0 over WebSocket transport (`/api/current`)** — the API that survives TrueNAS 26, which removed REST v2.0. New `transport:` setting per target: `auto` (default; probes the appliance and prefers WebSocket), `websocket`, or `rest`. The transport presents the same `get`/`post`/`delete` surface over REST-shaped paths, so no ops module changed. Every middleware method was taken from a live appliance's `core.get_methods` and cross-checked against its REST result; the full write→audit→undo→verified-restore loop passes over WebSocket. `websockets` is now a **declared** dependency (it was only transitive via `mcp`), and the frame ceiling is raised well above the library's 1 MiB default, which closes the connection with `1009 message too big` on any large listing.
- `doctor` reports the transport in use, and no longer warns that "this tool needs a WebSocket transport" while using one.
- **Pool reads accept a pool name, not just the numeric id.** `/pool/id/{id}` takes TrueNAS's numeric id, so `get_pool` / `pool_status` / `scrub_status` returned `404 … the id may be stale` for a pool *name* — the only identifier a caller ever has. This tool's own pool-health finding reports `resource: tank` and advises `Inspect 'pool status tank'`, which therefore could not work. An id that is neither numeric nor a known name is still percent-encoded on the fallback path.
- **A DEGRADED pool now names the failed member.** `pool_status` returns `members` (group, vdev, device, guid, ZFS state, read/write/checksum counters) and `unhealthyMembers`, and the pool-health finding's detail lists them. Previously the tool reported only that the pool was DEGRADED, leaving "which disk?" — the first question during a degradation — unanswered. Live-verified by yanking a mirror member from a real TrueNAS SCALE 25.04.2.1 appliance, and again on recovery.

## v0.6.0 — 2026-07-21

### Changed (BREAKING)
- **Removed the authorization layer** — read-only mode, the approver gate, and rules.yaml deny are gone. The skill no longer decides read vs write; that is the agent's judgement or the connecting account's permissions. `<PREFIX>_READ_ONLY` now has no effect (a startup warning is logged); `<PREFIX>_AUDIT_APPROVED_BY`/`_RATIONALE` are optional audit annotations.
- The retained guarantee is **unbypassable audit over MCP and CLI alike** — no unaudited entry point. Harness = audit + runaway safety guard + undo + sanitize; `risk_level` is a descriptive audit label, not a gate.

See RELEASE_NOTES.md for tool-specific changes.


## v0.5.0 — 2026-07-20

### Fixed
- **TrueNAS 26 removes the REST API this tool speaks.** REST was deprecated in 25.04 and is gone in 26 (in beta now), replaced by JSON-RPC over WebSocket.
- **`restart_service` validates the service name.** It previously forwarded any string, and the code that looks like a guard was only capturing prior state.
- **New `scheme:`** (default `https`) — the base URL was hardcoded..
- Harness: a write whose response is lost is audited `status=unknown`, not `error` — it may have taken effect. Undo tokens gain `effectVerified` (undo.db migrated in place).
- Harness: a dry-run no longer records an undo token, and no longer requires a named approver. Guards now run on the preview path.
- Truncated strings end in an ellipsis instead of being cut silently; error messages are capped at 800 chars, not 300.

See RELEASE_NOTES.md for the full detail.

## v0.3.0 — 2026-07-17

### Added
- **Undo executor**: `undo list` / `undo apply <id>` (CLI + MCP) — apply a recorded replayable inverse; the dispatched inverse is re-gated by its own risk tier; single-use, dry-run, double-confirm, both wrapper + inverse audited.

## v0.2.1 — 2026-07-16

### Fixed
- **`secrets.enc` now follows `TRUENAS_AIOPS_HOME`** (secretstore hardcoded the real
  home directory; config/audit/undo already relocated — found in live verification).
- **Audit fidelity**: failures sanitized into `{"error": ...}` results by the MCP error
  layer are now audited as `status=error` (they previously read as `ok`, hiding failed
  attempts from exception reports), and no undo is recorded for a call that failed.

### Tests
- `doctor` and the `init` wizard are now fully covered (previously ~10–20%); plus a
  regression test for the sanitized-failure audit status.

## v0.2.0 — 2026-07-13

Security-hardening release from a line-wide code review.

### Changed (behavior)
- **Secure by default**: with no `rules.yaml`, high/critical operations now require a
  named approver (`TRUENAS_AUDIT_APPROVED_BY`). A fresh install no longer allows
  destructive writes unattended; `init` seeds a starter `rules.yaml` you can edit,
  and an operator-authored rules file is honoured as-is.
- `__version__` is now single-sourced from package metadata (the previous release
  self-reported a stale version string).
- Sanitize docs no longer overstate scope: it strips control/format characters and
  truncates; semantic prompt-injection resistance must come from the consuming agent.

### Fixed
- Agent-supplied ids are percent-encoded in REST URL paths (path-traversal hardening).
- `init` TLS verification prompt now defaults to ON.
- Cached HTTP clients are closed at process exit.

### Tests
- Governance persistence is now tested against REAL `audit.db`/`undo.db` files
  (write → audit row + inverse undo row with captured prior state).
- The CLI confirmed-write path (dry-run / double-confirm / governed execution) is
  covered end-to-end.
- `pytest-cov` added to the dev dependencies.

## v0.1.1

- Fix: `TRUENAS_AIOPS_HOME` now also relocates `config.yaml` (was hardcoded to `~/.truenas-aiops`).
- Fix: **CLI writes are now audited + undo-recorded** via the governance path — previously only the MCP tools recorded audit/undo; CLI `manage`/`remediate`/etc. writes now go through the same `@governed_tool` layer (they keep their dry-run + double-confirm). CLI write output is now the governed JSON result. No API/tool changes.


All notable changes to truenas-aiops are documented here. This project adheres
to [Semantic Versioning](https://semver.org/).

## [0.1.0] — preview

Initial preview release: governed TrueNAS SCALE storage operations with a
bundled governance harness. **Mock-validated only — not yet verified against a
live TrueNAS appliance.**

### Added

- **21 MCP tools** (16 read, 5 write), every one wrapped with the bundled
  `@governed_tool` harness (audit, policy, token/runaway budget, undo,
  risk-tiers):
  - **Overview / System** — `overview`, `system_info`.
  - **Pools** — `pool_list`, `pool_get`, `pool_status`, `scrub_status`,
    `pool_capacity` (read); `pool_scrub_start` (write, medium).
  - **Datasets** — `dataset_list`, `dataset_get` (read); `dataset_create`
    (write, medium).
  - **Snapshots** — `snapshot_list` (read); `snapshot_create` (write, medium,
    records inverse `snapshot_delete` undo); `snapshot_delete` (write, high,
    irreversible, captures BEFORE state).
  - **Disks** — `disk_list`, `smart_test_results` (read).
  - **Alerts** — `alert_list` (read).
  - **Services** — `service_list` (read); `service_restart` (write, medium).
  - **Replication** — `replication_list`, `cloudsync_list` (read).
- **Encrypted secret store** — the TrueNAS API key is stored encrypted in
  `~/.truenas-aiops/secrets.enc` (Fernet + scrypt); never plaintext on disk.
  Legacy `TRUENAS_<TARGET>_APIKEY` env var honoured as a fallback.
- **CLI** (`truenas-aiops`) — `init` wizard, `secret` management, `doctor`,
  `overview`, `system`, and per-domain sub-commands.
- **Bearer-auth REST connection layer** over the TrueNAS SCALE REST API v2.0
  with centralised teaching error translation (`TrueNASApiError`).

### Known limitations

- Preview / mock-only: endpoint paths (e.g. `/pool/scrub/run`,
  `/zfs/snapshot/id/{id}`, `/smart/test/results`, `/alert/list`) are modelled
  against the documented REST v2.0 API and need live verification.
- Out of scope by design: pool/dataset deletion, share/user/app management, and
  anything that destroys bulk data beyond `snapshot_delete`.
