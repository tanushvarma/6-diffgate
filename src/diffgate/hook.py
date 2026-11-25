"""PreToolUse hook client for Antigravity CLI and Claude Code (stdlib only)."""

from __future__ import annotations

import json
import os
import socket
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from diffgate.config import is_auto_allowed, load_config
from diffgate.protocol import Proposal, decode_msg, encode_msg, get_socket_path

ANTIGRAVITY_EDIT_TOOLS = {"edit_file", "write_file"}
CLAUDE_EDIT_TOOLS = {"Edit", "Write", "MultiEdit"}


def find_repo_root(target_path: str, cwd: str) -> tuple[str, str]:
    """Return (repo_name, repo_root) for the target file or cwd."""
    start = Path(target_path).resolve().parent if target_path else Path(cwd).resolve()
    if not start.exists():
        start = Path(cwd).resolve()
    cur = start
    for _ in range(25):
        if (cur / ".git").exists():
            return cur.name, str(cur)
        if cur.parent == cur:
            break
        cur = cur.parent
    fallback = Path(cwd).resolve()
    return fallback.name, str(fallback)


def compute_rel_path(file_path: str, repo_root: str) -> str:
    p = Path(file_path).resolve()
    try:
        return p.relative_to(Path(repo_root).resolve()).as_posix()
    except ValueError:
        home = Path.home().resolve()
        try:
            return "~/" + p.relative_to(home).as_posix()
        except ValueError:
            return p.as_posix()


def read_existing_file(file_path: str) -> tuple[str, bool]:
    p = Path(file_path)
    if not p.exists():
        return "", True
    return p.read_text(encoding="utf-8", errors="replace"), False


def apply_edit_preview(
    harness: str, tool_name: str, args: dict[str, Any], before: str
) -> str:
    """Compute exact resulting file content without modifying disk."""
    if harness == "antigravity":
        if tool_name == "write_file":
            content = str(args.get("Content", ""))
            if args.get("Append"):
                return before + content
            return content
        if tool_name == "edit_file":
            target = str(args.get("Target", ""))
            replacement = str(args.get("Replacement", ""))
            if target and target in before:
                return before.replace(target, replacement)
            return before
    elif harness == "claude":
        if tool_name == "Write":
            return str(args.get("content", ""))
        if tool_name == "Edit":
            old = str(args.get("old_string", ""))
            new = str(args.get("new_string", ""))
            if old and old in before:
                if args.get("replace_all"):
                    return before.replace(old, new)
                return before.replace(old, new, 1)
            return before
        if tool_name == "MultiEdit":
            text = before
            for edit in args.get("edits", []):
                old = str(edit.get("old_string", ""))
                new = str(edit.get("new_string", ""))
                if old and old in text:
                    if edit.get("replace_all"):
                        text = text.replace(old, new)
                    else:
                        text = text.replace(old, new, 1)
            return text
    return before


def parse_hook_payload(payload: dict[str, Any]) -> tuple[str, str, dict[str, Any], str, str] | None:
    """Parse stdin payload -> (harness, tool_name, args, file_path, cwd) or None if not an edit."""
    cwd = str(payload.get("cwd") or os.getcwd())

    # Antigravity CLI format: {"toolCall": {"name": "...", "args": {...}}, ...}
    if "toolCall" in payload and isinstance(payload["toolCall"], dict):
        tc = payload["toolCall"]
        tool_name = str(tc.get("name", ""))
        if tool_name not in ANTIGRAVITY_EDIT_TOOLS:
            return None
        args = tc.get("args") or {}
        file_path = str(args.get("Path", ""))
        if not file_path:
            return None
        return "antigravity", tool_name, args, file_path, cwd

    # Claude Code format: {"tool_name": "...", "tool_input": {...}, ...}
    if "tool_name" in payload:
        tool_name = str(payload.get("tool_name", ""))
        if tool_name not in CLAUDE_EDIT_TOOLS:
            return None
        args = payload.get("tool_input") or {}
        file_path = str(args.get("file_path", ""))
        if not file_path:
            return None
        return "claude", tool_name, args, file_path, cwd

    return None


def format_hook_response(
    harness: str,
    tool_name: str,
    args: dict[str, Any],
    before: str,
    decision: str,
    reason: str = "",
    amended_content: str | None = None,
) -> dict[str, Any]:
    """Build Harness-specific PreToolUse stdout JSON."""
    if harness == "antigravity":
        if decision == "approved":
            return {"decision": "allow"}
        if decision == "ask":
            return {"decision": "ask", "reason": reason or "diffgate TUI not connected"}
        if decision == "amended" and amended_content is not None:
            if tool_name == "write_file":
                return {
                    "decision": "allow",
                    "overwrite": {
                        "Content": amended_content,
                        "Overwrite": True,
                        "Append": False,
                    },
                }
            if tool_name == "edit_file":
                return {
                    "decision": "allow",
                    "overwrite": {
                        "Target": before,
                        "Replacement": amended_content,
                    },
                }
            return {"decision": "allow"}
        return {"decision": "deny", "reason": reason or "Denied in diffgate"}

    # Claude Code format
    if decision == "approved":
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "allow",
            }
        }
    if decision == "ask":
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "ask",
                "permissionDecisionReason": reason or "diffgate TUI not connected",
            }
        }
    if decision == "amended" and amended_content is not None:
        if tool_name == "Write":
            updated = {**args, "content": amended_content}
        elif tool_name == "Edit":
            updated = {
                **args,
                "old_string": before,
                "new_string": amended_content,
                "replace_all": False,
            }
        elif tool_name == "MultiEdit":
            updated = {
                "file_path": args.get("file_path", ""),
                "edits": [{"old_string": before, "new_string": amended_content}],
            }
        else:
            updated = dict(args)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "allow",
                "updatedInput": updated,
            }
        }
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason or "Denied in diffgate",
        }
    }


def submit_to_daemon(
    proposal: Proposal,
    socket_path: Path,
    timeout_seconds: int,
) -> dict[str, Any]:
    """Send Proposal to daemon and block until Decision or no_ui."""
    if not socket_path.exists():
        return {"type": "no_ui"}

    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout_seconds + 5)
    try:
        sock.connect(str(socket_path))
        sock.sendall(encode_msg({"type": "submit", "proposal": proposal.to_dict()}))
        buf = b""
        while b"\n" not in buf:
            chunk = sock.recv(65536)
            if not chunk:
                return {"type": "decision", "decision": "expired", "reason": "diffgate daemon closed connection"}
            buf += chunk
        line, _ = buf.split(b"\n", 1)
        return decode_msg(line)
    except TimeoutError:
        return {"type": "decision", "decision": "expired", "reason": "diffgate timed out waiting for review"}
    except OSError:
        return {"type": "no_ui"}
    finally:
        sock.close()


def handle_pre_tool_use(
    payload: dict[str, Any],
    socket_path: Path | None = None,
    config_path: Path | None = None,
) -> dict[str, Any]:
    parsed = parse_hook_payload(payload)
    if parsed is None:
        if "toolCall" in payload:
            return {"decision": "allow"}
        return {}

    harness, tool_name, args, file_path, cwd = parsed
    cfg = load_config(config_path)
    repo, repo_root = find_repo_root(file_path, cwd)

    if is_auto_allowed(file_path, repo_root, cfg.auto_allow):
        return format_hook_response(harness, tool_name, args, "", "approved")

    before, is_new_file = read_existing_file(file_path)
    after = apply_edit_preview(harness, tool_name, args, before)

    proposal = Proposal(
        id=uuid.uuid4().hex[:8],
        harness=harness,
        tool_name=tool_name,
        repo=repo,
        repo_root=repo_root,
        file_path=str(Path(file_path).resolve()),
        rel_path=compute_rel_path(file_path, repo_root),
        before=before,
        after=after,
        is_new_file=is_new_file,
        created_at=time.time(),
    )

    resp = submit_to_daemon(proposal, socket_path or get_socket_path(), cfg.timeout_seconds)
    if resp.get("type") == "no_ui":
        return format_hook_response(harness, tool_name, args, before, "ask")

    return format_hook_response(
        harness=harness,
        tool_name=tool_name,
        args=args,
        before=before,
        decision=str(resp.get("decision", "denied")),
        reason=str(resp.get("reason", "")),
        amended_content=resp.get("amended_content"),
    )


def main() -> None:
    raw = sys.stdin.read().strip()
    if not raw:
        print("{}")
        return
    payload = json.loads(raw)
    result = handle_pre_tool_use(payload)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
