# diffgate

> Status: working prototype (v0.1).

A pre-edit review gate for AI coding agents. diffgate intercepts file edits from Claude Code and the Gemini (Antigravity) CLI before they touch disk and lets you approve, deny or amend each one from a keyboard-driven tmux TUI.

## How it works

- **Hook** (`diffgate-hook`): a stdlib-only `PreToolUse` hook client, so each intercepted tool call adds almost no latency.
- **Daemon** (`diffgate daemon`): one local Unix-socket daemon that collects proposals from every agent session and repo.
- **TUI** (`diffgate ui`): a full-screen [Textual](https://textual.textualize.io/) review screen with `delta` diff rendering.
- **Fail-safe:** if no TUI is connected, the hook falls back to the agent's native permission prompt. A proposal that times out is denied.

The design and the alternatives considered are in [ADR 0001](docs/adr/0001-pretooluse-daemon-and-tmux-tui.md). Domain terms are in [GLOSSARY.md](GLOSSARY.md).

## Requirements

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- [tmux](https://github.com/tmux/tmux) for the `diffgate status` status-bar badge
- [`delta`](https://github.com/dandavison/delta) for diff rendering in `diffgate ui` (falls back to plain colored diffs if it is not installed)
- macOS, Linux or WSL. Windows native is not supported, because the daemon uses a Unix domain socket.

## Install

```bash
uv tool install .
diffgate daemon &        # start the daemon
diffgate ui              # open the review TUI
diffgate status          # tmux status-bar badge when edits are pending
```

### Register the Claude Code hook

Add this to `~/.claude/settings.json` (merge into any existing `hooks` key). `diffgate-hook` must be on your `PATH`, which `uv tool install .` takes care of. The matcher covers the three Claude Code file-editing tools the hook handles:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Edit|Write|MultiEdit",
        "hooks": [
          {
            "type": "command",
            "command": "diffgate-hook"
          }
        ]
      }
    ]
  }
}
```

The hook reads the tool call as JSON on stdin and answers on stdout. The Antigravity CLI is also supported (tools `edit_file` and `write_file`).

## Development

```bash
uv sync
uv run pytest -q
```

Requires Python 3.12+.
