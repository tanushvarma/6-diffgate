---
status: accepted
date: 2026-11-25
---

# Gate edits via PreToolUse hooks, a global Unix-socket daemon, and a tmux TUI

We want one keyboard-driven place (`6:github` in tmux) to inspect and approve, deny, or amend file edits from both Antigravity CLI and Claude Code before they touch disk. We intercept file-mutation tool calls in both Harnesses with native `PreToolUse` hooks (a stdlib-only Python client for low startup latency) talking to a single local Unix-socket daemon, with a full-screen Python (`textual` + `delta`) TUI connected as a thin client. If no TUI is connected, the hook falls back to the Harness's native prompt; if a Proposal times out, it fails closed as `Expired` (`Denied`).

## Considered Options

- **Local web app (`localhost`)**: Good diff rendering, but breaks keyboard-first tmux flow and adds browser tab management.
- **Shadow worktree / draft GitHub PRs**: Allows multi-file batched PR review, but requires agent cooperation, fights dirty working trees, and creates noisy remote branches.
- **Per-session isolated sockets**: Simpler routing for a single repo, but breaks when multiple `devmux` sessions are open or an agent edits files outside the current repo root (e.g. dotfiles).
- **Go (`bubbletea`)**: Faster static binary, but Python (`textual`) is faster to iterate on and easier for the owner to read and customize alongside an AI/Python stack; keeping the hook client stdlib-only preserves near-zero hook overhead.
