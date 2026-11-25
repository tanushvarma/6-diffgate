"""Scan workspace git repositories for dirty working-tree diffs and recent commits (stdlib only)."""

from __future__ import annotations

import difflib
import subprocess
from dataclasses import dataclass
from pathlib import Path

MAX_UNTRACKED_BYTES = 65536
MAX_DIRTY_PER_REPO = 30


@dataclass
class GitItem:
    id: str
    kind: str  # "dirty" | "commit"
    repo: str
    repo_root: str
    title: str
    subtitle: str
    timestamp: float
    rel_path: str = ""
    commit_sha: str = ""
    diff_text: str | None = None


def _run_git(repo_root: str, args: list[str], timeout: float = 3.0) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "-C", repo_root, *args],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def discover_git_repos(workspace_roots: list[str]) -> list[tuple[str, str]]:
    """Return [(display_name, resolved_repo_root)] for git repos under workspace_roots."""
    repos: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw_root in workspace_roots:
        root = Path(raw_root).expanduser()
        if not root.exists() or not root.is_dir():
            continue
        candidates = (
            [root]
            if (root / ".git").exists()
            else sorted(root.iterdir(), key=lambda p: p.name)
        )
        for entry in candidates:
            try:
                if not entry.is_dir() or not (entry / ".git").exists():
                    continue
                resolved = str(entry.resolve())
            except OSError:
                continue
            if resolved in seen:
                continue
            seen.add(resolved)
            repos.append((entry.name, resolved))
    return repos


def _untracked_diff(repo_root: str, rel_path: str) -> str:
    path = Path(repo_root) / rel_path
    try:
        raw = path.read_bytes()
    except OSError:
        return ""
    if b"\x00" in raw[:4096]:
        return f"(Binary untracked file: {rel_path})\n"
    if len(raw) > MAX_UNTRACKED_BYTES:
        text = raw[:MAX_UNTRACKED_BYTES].decode("utf-8", errors="replace") + "\n... (truncated)\n"
    else:
        text = raw.decode("utf-8", errors="replace")
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    return "".join(
        difflib.unified_diff([], lines, fromfile="/dev/null", tofile=f"b/{rel_path}", n=3)
    )


def _scan_repo_dirty(repo_name: str, repo_root: str) -> list[GitItem]:
    out = _run_git(repo_root, ["status", "--porcelain", "-uall"])
    if not out:
        return []
    items: list[GitItem] = []
    for line in out.splitlines()[:MAX_DIRTY_PER_REPO]:
        if len(line) < 4:
            continue
        code = line[:2].strip() or "?"
        rel = line[3:].strip()
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1]
        if rel.startswith('"') and rel.endswith('"'):
            rel = rel[1:-1]
        full_path = Path(repo_root) / rel
        try:
            mtime = full_path.stat().st_mtime
        except OSError:
            mtime = 0.0
        if code == "??":
            diff_text = _untracked_diff(repo_root, rel)
        else:
            diff_text = (
                _run_git(repo_root, ["diff", "HEAD", "--", rel])
                or _run_git(repo_root, ["diff", "--", rel])
                or _run_git(repo_root, ["diff", "--cached", "--", rel])
                or ""
            )
        items.append(
            GitItem(
                id=f"git:dirty:{repo_name}:{rel}",
                kind="dirty",
                repo=repo_name,
                repo_root=repo_root,
                title=rel,
                subtitle=f"git {code}",
                timestamp=mtime,
                rel_path=rel,
                diff_text=diff_text,
            )
        )
    return items


def _scan_repo_commits(repo_name: str, repo_root: str, limit: int) -> list[GitItem]:
    if limit <= 0:
        return []
    out = _run_git(repo_root, ["log", f"-n{limit}", "--format=%H%x1f%h%x1f%ct%x1f%s%x1f%an"])
    if not out:
        return []
    items: list[GitItem] = []
    for line in out.splitlines():
        parts = line.split("\x1f")
        if len(parts) != 5:
            continue
        sha, short_sha, ts_str, subject, author = parts
        try:
            ts = float(ts_str)
        except ValueError:
            ts = 0.0
        items.append(
            GitItem(
                id=f"git:commit:{repo_name}:{sha}",
                kind="commit",
                repo=repo_name,
                repo_root=repo_root,
                title=f"{short_sha} {subject}",
                subtitle=author,
                timestamp=ts,
                commit_sha=sha,
                diff_text=None,
            )
        )
    return items


def load_commit_diff(repo_root: str, sha: str) -> str:
    """Fetch unified diff for a commit on demand."""
    out = _run_git(repo_root, ["show", "--stat", "--patch", "--format=fuller", sha], timeout=5.0)
    return out or "(Unable to load commit diff)"


def scan_workspace_repos(workspace_roots: list[str], commits_per_repo: int = 5) -> list[GitItem]:
    """Scan all git repos under workspace_roots for dirty files and recent commits."""
    dirty: list[GitItem] = []
    commits: list[GitItem] = []
    for repo_name, repo_root in discover_git_repos(workspace_roots):
        dirty.extend(_scan_repo_dirty(repo_name, repo_root))
        commits.extend(_scan_repo_commits(repo_name, repo_root, commits_per_repo))
    dirty.sort(key=lambda item: item.timestamp, reverse=True)
    commits.sort(key=lambda item: item.timestamp, reverse=True)
    return dirty + commits
