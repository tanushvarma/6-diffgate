"""Configuration and Auto-Allow Rules (stdlib only)."""

from __future__ import annotations

import fnmatch
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from diffgate.protocol import get_config_path

DEFAULT_AUTO_ALLOW: list[str] = [
    "**/handoff/**",
    "handoff/**",
    "**/uv.lock",
    "uv.lock",
    "**/.gemini/antigravity-cli/brain/**",
    "**/runs/*/record.json",
    "runs/*/record.json",
]


DEFAULT_WORKSPACE_ROOTS: list[str] = [str(Path.home() / "Workspace")]


@dataclass
class Config:
    auto_allow: list[str] = field(default_factory=lambda: list(DEFAULT_AUTO_ALLOW))
    timeout_seconds: int = 3600
    notify_tmux: bool = True
    workspace_roots: list[str] = field(default_factory=lambda: list(DEFAULT_WORKSPACE_ROOTS))
    git_commits_per_repo: int = 5


def load_config(path: Path | None = None) -> Config:
    cfg_path = path or get_config_path()
    if not cfg_path.exists():
        return Config()
    data = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    raw_roots = data.get("workspace_roots", DEFAULT_WORKSPACE_ROOTS)
    roots = [str(Path(r).expanduser()) for r in raw_roots]
    return Config(
        auto_allow=list(data.get("auto_allow", DEFAULT_AUTO_ALLOW)),
        timeout_seconds=int(data.get("timeout_seconds", 3600)),
        notify_tmux=bool(data.get("notify_tmux", True)),
        workspace_roots=roots,
        git_commits_per_repo=int(data.get("git_commits_per_repo", 5)),
    )


def _match_glob(path_str: str, pattern: str) -> bool:
    if fnmatch.fnmatch(path_str, pattern):
        return True
    return bool(pattern.startswith("**/") and fnmatch.fnmatch(path_str, pattern[3:]))


def is_auto_allowed(file_path: str, repo_root: str, patterns: list[str]) -> bool:
    abs_path = Path(file_path).resolve().as_posix()
    candidates = [abs_path]
    try:
        rel = Path(file_path).resolve().relative_to(Path(repo_root).resolve()).as_posix()
        candidates.append(rel)
    except ValueError:
        pass
    for cand in candidates:
        for pat in patterns:
            if _match_glob(cand, pat):
                return True
    return False
