![Codex Monitor — a Codex skill for background alerts](assets/header.svg)

**Codex can watch for changes in the background and act on them while it works.**

Inspired by [Claude Code’s Monitor tool](https://code.claude.com/docs/en/tools-reference#monitor-tool), this skill brings the same workflow to Codex runtimes without a built-in monitor.

![One watcher alerts Codex to a bad date and an invalid currency while it writes validation tests](assets/mid-turn.gif)

**0:22 · Bad date** &nbsp; **0:29 · Invalid currency**<br>
Codex adds a regression test for each alert. The watcher filters out four repeats.

[Recording notes](docs/monitoring.md#about-the-recording)

## Install

Paste this into Codex, then restart it.

~~~text
$skill-installer install https://github.com/IAmStoxe/codex-monitor-skill/tree/main/codex-monitor
~~~

## What can it watch?

Codex can watch anything a script can read with your existing access.

- Follow a build log and investigate the first compiler error.
- Watch a pull request and flag failed checks.
- Validate each new export as it lands in a directory.
- Run integration tests when a service comes back.
- Track a long-running import and report each new error type once.

## How it works

Codex writes and tests a small script, then runs it in a background terminal.
The script prints a short line for each matching event.

**One watcher can alert Codex more than once in the same turn.**

![While Codex reviews a pull request, a build failure prompts it to inspect the logs. The same watcher reports a successful retry so Codex can verify the fix.](assets/ci-alerts.svg)

The [runner](codex-monitor/scripts/monitor.py) groups lines for 200 ms by default. A background tool call forwards each batch with `notify`. Quiet checks stay out of the conversation.

Ask Codex to stop the watcher at any time.

## Requirements and limits

- **Runtime** — Python 3.10+ and [compatible Codex tools](docs/monitoring.md#setup). No extra Python packages for the runner.
- **Delivery** — Only during the active turn. Notifications can take several seconds.
- **Duration** — Five minutes by default, up to one hour. Codex gets a restart reminder on expiry.

[Check live delivery](docs/monitoring.md#check-live-delivery) · [Controls](docs/monitoring.md#controls) · [Troubleshooting](docs/monitoring.md#troubleshooting)
