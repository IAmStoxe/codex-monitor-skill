# Monitoring in Codex

[Back to Codex Monitor](../README.md)

## Setup

- **Runtime** — Codex needs asynchronous `functions.exec`, `notify`, `exec_command` and `write_stdin`.
- **Python** — The runner uses only the standard library.
- **WSL** — Run Codex and the watcher inside the same distribution.

For a manual install, copy the [codex-monitor folder](../codex-monitor) into `~/.agents/skills/` and restart Codex.

To update, stop active monitors and replace the installed folder.
To uninstall, remove only that folder.

If you used the installer, use the path it reported, usually `~/.codex/skills/codex-monitor`.

## Check live delivery

Ask Codex to run a quick check with simulated events.

~~~text
Use $codex-monitor to run its live delivery check.
Tell me which notices arrived and confirm the watcher stopped.
~~~

Expect a failure notice, a recovery notice and confirmation that the watcher stopped.

## Controls

Codex translates requests into these options for each background watcher.

| Request | Setting | Behavior |
| --- | --- | --- |
| Keep watching | Default | Report each batch for five minutes |
| Watch for ten minutes | `--ttl 600` | Fixed deadline, 1–3600 seconds |
| Tell me once | `--limit 1` | Stop after the first batch |
| Stop after three alerts | `--limit 3` | Optional limit of 1–100 batches |
| Group bursts for one second | `--batch-ms 1000` | Window begins on the first event, 0–5000 ms |

Expiry flushes the current batch. Cancellation discards it. The runner stops the direct script process. Keep the watcher self-contained and avoid long-lived child processes. A restart creates a new ticket. Check for missed events during the gap.

## Script contract

Codex normally writes a temporary Python script and checks its trigger before starting it. The runner uses the same Python interpreter and working directory. Each nonempty stdout line is an event. The script can print any short description. Suppress unchanged state and redact sensitive details at the source. The runner removes control characters and limits each batch to three examples of 160 characters each, plus a count. Additional lines still count. Stderr is discarded. A script exit notice includes its exit code.

The runner uses a bounded queue and blocks on reads between events. Only the source script needs to poll if the service lacks a push feed. A deadline or cancellation can interrupt work, so keep the script read-only. Codex verifies the event before acting.

## More ways to use the watch

| While Codex works on… | Watch in the background | Action on change |
| --- | --- | --- |
| A review of a pending PR | CI status for the current commit | Inspect the first failed job and relate it to the diff. Resume the review. |
| A data importer | A new completed supplier export | Validate headers against the importer and run a dry run. Ignore partial downloads. |
| A migration plan | New errors in the restore log | Check the first failing table. Keep the migration blocked until the restore succeeds. |
| A release checklist | A deployment event from a project client | Verify the deployed revision and run the agreed smoke tests. |

Codex connects the source with a local command or a short script. Give it the project, the event that matters, what to work on meanwhile, and what the event should unlock. The listener accepts local status signals. It has no built-in PR, file or WebSocket client.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Codex cannot find the skill | Restart Codex and confirm that the installed folder contains `SKILL.md` directly. Keep WSL and Windows installations separate. |
| The watcher starts but Codex receives nothing | Run the [live delivery check](#check-live-delivery). The host needs background tool cells and `notify`. A shell alone cannot deliver to the model. |
| A match arrives only when the job exits | Use a line-buffered UTF-8 producer. Capture the correct output stream. The filter reads standard input, so errors written only to stderr need explicit routing. |
| A job reports success but a notice is missing | Sender acceptance confirms local receipt only. Verify the event ID, watcher expiry and original job result. A crash or closed turn can lose a notice. |
| Notices arrive in groups | The batching window and host buffering are independent. In one Windows run the initial read took 10 seconds and a later read took 5 seconds. A blocking tool call can delay handling further. |
| A producer remains after cancellation | A quiet pipe may stay open. Ask Codex to stop the producer it started. Leave pre-existing jobs alone. |

## Local control and optional external signals

The watcher listens on `127.0.0.1` and uses a random 128-bit ticket secret. Anyone with the ticket can send events or cancel. Tickets can appear in command lines or tool history. Use a trusted local environment. The thread UUID identifies the owner for diagnostics. The active tool cell routes notices.

For existing producers, the optional signal interface can report `ready`, `failed`, `blocked` or `changed`. Reuse an ID only to retry the same event. The watcher remembers the most recent 4,096 distinct IDs across all statuses. Labels and IDs accept 1–32 ASCII letters, digits, underscores or hyphens. Without an explicit ID each signal counts independently.

The [skill instructions](../codex-monitor/SKILL.md) include the commands Codex runs and the shutdown checks.

## Verification

The [live check](#check-live-delivery) tests delivery into Codex. For development, run `python3 -m unittest -v` and `python3 benchmark.py` from the repository root. On Windows use `python` or `py -3`. The benchmark measures ten local signal batches through Python stdout with a 200 ms window. It excludes process startup and Codex scheduling.

| Environment | Local tests | Median to stdout | Live Codex delivery |
| --- | --- | --- | --- |
| Windows, Python 3.14 | 14 passed | 212.8 ms | Verified on CLI 0.180.0 |
| Ubuntu 22.04 on WSL 2, Python 3.10 | 14 passed | 200.9 ms | Unverified |

On both systems 32 concurrent sends with one ID produced one event. macOS remains untested.

## About the recording

This 47-second clip shows one real Windows Codex CLI turn. A local fixture simulates an order import by appending entries to a log after the first test edit.

Codex writes and verifies a temporary watcher. The same script reports a bad date on row 12014 and an invalid currency on row 21080. It filters out four more date errors. Codex checks the sample records, adds regression tests and stops the watcher. All seven tests pass.

The status strip and orange highlights are recording annotations. Each highlight starts when Codex acknowledges the alert in the terminal. The exact internal delivery time is unknown.

Playback runs at 1× with marked cuts. Private identifiers are hidden.
