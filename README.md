# diffgate

> Status: working prototype (v0.1).

A pre-edit review gate for AI coding agents. diffgate intercepts file edits from Claude Code and the Gemini (Antigravity) CLI before they touch disk and lets you approve, deny or amend each one from a keyboard-driven tmux TUI.

## How it works

- **Hook** (`diffgate-hook`): a stdlib-only `PreToolUse` hook client, so each intercepted tool call adds almost no latency.
- **Daemon** (`diffgate daemon`): one local Unix-socket daemon that collects proposals from every agent session and repo.
- **TUI** (`diffgate ui`): a full-screen [Textual](https://textual.textualize.io/) review screen with `delta` diff rendering.
- **Fail-safe:** if no TUI is connected, the hook falls back to the agent's native permission prompt. A proposal that times out is denied.

The design and the alternatives considered are in [ADR 0001](docs/adr/0001-pretooluse-daemon-and-tmux-tui.md). Domain terms are in [GLOSSARY.md](GLOSSARY.md).

## Install

```bash
uv tool install .
diffgate daemon &        # start the daemon
diffgate ui              # open the review TUI
diffgate status          # tmux status-bar badge when edits are pending
```

Then register `diffgate-hook` as a `PreToolUse` hook for file-editing tools in your agent's settings.

## Development

```bash
uv sync
uv run pytest -q
```

Requires Python 3.12+.
