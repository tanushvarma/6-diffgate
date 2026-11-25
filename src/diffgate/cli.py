"""CLI entrypoint for diffgate (ui, daemon, status)."""

from __future__ import annotations

import argparse
from pathlib import Path

from diffgate.protocol import get_pending_count_path


def _cmd_status() -> None:
    p = get_pending_count_path()
    if not p.exists():
        return
    try:
        count = int(p.read_text(encoding="utf-8").strip() or "0")
    except ValueError:
        return
    if count > 0:
        label = "edit" if count == 1 else "edits"
        print(f"#[fg=#f7768e,bold]⚡ {count} {label}#[default] #[fg=#565f89]│ ", end="")


def main() -> None:
    parser = argparse.ArgumentParser(prog="diffgate", description="Pre-edit review gate TUI")
    sub = parser.add_subparsers(dest="command")

    ui_p = sub.add_parser("ui", help="Launch the diffgate review TUI (default)")
    ui_p.add_argument("--repo", default=None, help="Current repository name for filtering")

    sub.add_parser("daemon", help="Run the background Unix-socket daemon")
    sub.add_parser("status", help="Print tmux status-bar badge if edits are pending")

    args = parser.parse_args()
    cmd = args.command or "ui"

    if cmd == "status":
        _cmd_status()
    elif cmd == "daemon":
        from diffgate.daemon import run_daemon

        run_daemon()
    elif cmd == "ui":
        from diffgate.tui import DiffgateApp

        repo = getattr(args, "repo", None)
        if repo and "/" in repo:
            repo = Path(repo).name
        DiffgateApp(current_repo=repo).run()


if __name__ == "__main__":
    main()
