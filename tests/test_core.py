"""End-to-end tests for diffgate hook parsing, auto-allow rules, and Unix-socket daemon."""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path

from diffgate.config import Config, is_auto_allowed
from diffgate.daemon import DiffgateDaemon
from diffgate.gitscan import load_commit_diff, scan_workspace_repos
from diffgate.hook import handle_pre_tool_use
from diffgate.protocol import decode_msg, encode_msg


def test_auto_allow_rules(tmp_path: Path) -> None:
    repo = tmp_path / "myrepo"
    repo.mkdir()
    patterns = ["**/handoff/**", "**/uv.lock"]
    assert is_auto_allowed(str(repo / "handoff" / "LATEST.md"), str(repo), patterns)
    assert is_auto_allowed(str(repo / "uv.lock"), str(repo), patterns)
    assert not is_auto_allowed(str(repo / "src" / "app.py"), str(repo), patterns)


def test_fallback_when_daemon_not_running(tmp_path: Path) -> None:
    target = tmp_path / "hello.py"
    target.write_text("x = 1\n")
    sock = tmp_path / "missing.sock"

    agy_payload = {
        "cwd": str(tmp_path),
        "toolCall": {
            "name": "edit_file",
            "args": {"Path": str(target), "Target": "x = 1", "Replacement": "x = 2"},
        },
    }
    resp = handle_pre_tool_use(agy_payload, socket_path=sock)
    assert resp["decision"] == "ask"

    claude_payload = {
        "cwd": str(tmp_path),
        "tool_name": "Edit",
        "tool_input": {"file_path": str(target), "old_string": "x = 1", "new_string": "x = 2"},
    }
    resp_c = handle_pre_tool_use(claude_payload, socket_path=sock)
    assert resp_c["hookSpecificOutput"]["permissionDecision"] == "ask"


def test_daemon_approve_deny_amend_and_no_ui(tmp_path: Path) -> None:
    short_dir = Path(tempfile.mkdtemp(dir="/tmp", prefix="dg-"))
    sock = short_dir / "d.sock"
    pending_file = tmp_path / "pending_count"
    target = tmp_path / "app.py"
    target.write_text("def f():\n    return 1\n")

    cfg = Config(timeout_seconds=5, notify_tmux=False)

    async def scenario() -> None:
        daemon = DiffgateDaemon(
            socket_path=sock,
            pending_count_path=pending_file,
            history_path=tmp_path / "history.jsonl",
            config=cfg,
        )
        await daemon.start()
        try:
            # 1. With no TUI subscriber connected -> falls back to ask
            agy_payload = {
                "cwd": str(tmp_path),
                "toolCall": {
                    "name": "edit_file",
                    "args": {"Path": str(target), "Target": "return 1", "Replacement": "return 2"},
                },
            }
            resp_no_ui = await asyncio.to_thread(handle_pre_tool_use, agy_payload, sock)
            assert resp_no_ui["decision"] == "ask"

            # 2. Connect a TUI subscriber
            reader, writer = await asyncio.open_unix_connection(str(sock))
            writer.write(encode_msg({"type": "subscribe"}))
            await writer.drain()
            snap = decode_msg(await reader.readline())
            assert snap["type"] == "snapshot"
            assert snap["proposals"] == []

            # 3. Approve an Antigravity edit
            hook_task = asyncio.create_task(
                asyncio.to_thread(handle_pre_tool_use, agy_payload, sock)
            )
            ev = decode_msg(await reader.readline())
            assert ev["event"] == "added"
            prop = ev["proposal"]
            assert prop["before"] == "def f():\n    return 1\n"
            assert prop["after"] == "def f():\n    return 2\n"
            assert pending_file.read_text() == "1"

            writer.write(encode_msg({"type": "decide", "id": prop["id"], "decision": "approved"}))
            await writer.drain()
            upd = decode_msg(await reader.readline())
            assert upd["proposal"]["status"] == "approved"
            assert pending_file.read_text() == "0"

            resp_ok = await hook_task
            assert resp_ok == {"decision": "allow"}

            # 4. Deny a Claude Code Write with a reason
            claude_write = {
                "cwd": str(tmp_path),
                "tool_name": "Write",
                "tool_input": {"file_path": str(target), "content": "bad\n"},
            }
            hook_task2 = asyncio.create_task(
                asyncio.to_thread(handle_pre_tool_use, claude_write, sock)
            )
            ev2 = decode_msg(await reader.readline())
            pid2 = ev2["proposal"]["id"]
            writer.write(
                encode_msg(
                    {
                        "type": "decide",
                        "id": pid2,
                        "decision": "denied",
                        "reason": "Keep existing function",
                    }
                )
            )
            await writer.drain()
            await reader.readline()
            resp_deny = await hook_task2
            assert resp_deny["hookSpecificOutput"]["permissionDecision"] == "deny"
            assert (
                resp_deny["hookSpecificOutput"]["permissionDecisionReason"]
                == "Keep existing function"
            )

            # 5. Amend an Antigravity edit_file -> overwrite Target/Replacement
            hook_task3 = asyncio.create_task(
                asyncio.to_thread(handle_pre_tool_use, agy_payload, sock)
            )
            ev3 = decode_msg(await reader.readline())
            pid3 = ev3["proposal"]["id"]
            amended = "def f():\n    return 42\n"
            writer.write(
                encode_msg(
                    {
                        "type": "decide",
                        "id": pid3,
                        "decision": "amended",
                        "amended_content": amended,
                    }
                )
            )
            await writer.drain()
            await reader.readline()
            resp_amend = await hook_task3
            assert resp_amend["decision"] == "allow"
            assert resp_amend["overwrite"]["Replacement"] == amended

            writer.close()
            await writer.wait_closed()
        finally:
            await daemon.stop()
            shutil.rmtree(short_dir, ignore_errors=True)

    asyncio.run(scenario())


def test_daemon_persists_history_across_restarts(tmp_path: Path) -> None:
    short_dir = Path(tempfile.mkdtemp(dir="/tmp", prefix="dg-"))
    sock = short_dir / "d.sock"
    pending_file = tmp_path / "pending_count"
    history_file = tmp_path / "history.jsonl"
    target = tmp_path / "notes.txt"
    target.write_text("v1\n")
    cfg = Config(timeout_seconds=5, notify_tmux=False)

    async def scenario() -> None:
        d1 = DiffgateDaemon(
            socket_path=sock,
            pending_count_path=pending_file,
            history_path=history_file,
            config=cfg,
        )
        await d1.start()
        try:
            reader, writer = await asyncio.open_unix_connection(str(sock))
            writer.write(encode_msg({"type": "subscribe"}))
            await writer.drain()
            await reader.readline()  # empty snapshot

            payload = {
                "cwd": str(tmp_path),
                "toolCall": {
                    "name": "edit_file",
                    "args": {"Path": str(target), "Target": "v1", "Replacement": "v2"},
                },
            }
            hook_task = asyncio.create_task(asyncio.to_thread(handle_pre_tool_use, payload, sock))
            ev = decode_msg(await reader.readline())
            pid = ev["proposal"]["id"]
            writer.write(encode_msg({"type": "decide", "id": pid, "decision": "approved"}))
            await writer.drain()
            await reader.readline()
            await hook_task
            writer.close()
            await writer.wait_closed()
        finally:
            await d1.stop()

        # Start a brand new daemon instance pointing at the same history file
        d2 = DiffgateDaemon(
            socket_path=sock,
            pending_count_path=pending_file,
            history_path=history_file,
            config=cfg,
        )
        await d2.start()
        try:
            reader, writer = await asyncio.open_unix_connection(str(sock))
            writer.write(encode_msg({"type": "subscribe"}))
            await writer.drain()
            snap = decode_msg(await reader.readline())
            assert len(snap["proposals"]) == 1
            assert snap["proposals"][0]["status"] == "approved"
            assert snap["proposals"][0]["after"] == "v2\n"
            writer.close()
            await writer.wait_closed()
        finally:
            await d2.stop()
            shutil.rmtree(short_dir, ignore_errors=True)

    asyncio.run(scenario())


def test_gitscan_dirty_and_commits(tmp_path: Path) -> None:
    import subprocess

    ws = tmp_path / "ws"
    repo = ws / "demo-repo"
    repo.mkdir(parents=True)

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)

    git("init")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Tester")
    (repo / "a.py").write_text("x = 1\n")
    git("add", "a.py")
    git("commit", "-m", "initial commit")

    # Modify tracked file + create untracked file
    (repo / "a.py").write_text("x = 2\n")
    (repo / "new.py").write_text("y = 3\n")

    items = scan_workspace_repos([str(ws)], commits_per_repo=5)
    dirty = [i for i in items if i.kind == "dirty"]
    commits = [i for i in items if i.kind == "commit"]

    assert {d.rel_path for d in dirty} == {"a.py", "new.py"}
    tracked_item = next(d for d in dirty if d.rel_path == "a.py")
    untracked_item = next(d for d in dirty if d.rel_path == "new.py")
    assert "+x = 2" in (tracked_item.diff_text or "")
    assert "+y = 3" in (untracked_item.diff_text or "")

    assert len(commits) == 1
    assert "initial commit" in commits[0].title
    commit_diff = load_commit_diff(commits[0].repo_root, commits[0].commit_sha)
    assert "+x = 1" in commit_diff
