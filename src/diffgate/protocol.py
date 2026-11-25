"""Shared wire protocol, paths, and domain types (stdlib only)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_STATE_DIR = Path.home() / ".local" / "state" / "diffgate"
DEFAULT_CONFIG_PATH = Path.home() / ".config" / "diffgate" / "config.toml"


def get_socket_path() -> Path:
    env = os.environ.get("DIFFGATE_SOCKET")
    if env:
        return Path(env)
    return DEFAULT_STATE_DIR / "daemon.sock"


def get_pending_count_path() -> Path:
    env = os.environ.get("DIFFGATE_PENDING_FILE")
    if env:
        return Path(env)
    return DEFAULT_STATE_DIR / "pending_count"


def get_config_path() -> Path:
    env = os.environ.get("DIFFGATE_CONFIG")
    if env:
        return Path(env)
    return DEFAULT_CONFIG_PATH


def get_history_path() -> Path:
    env = os.environ.get("DIFFGATE_HISTORY_FILE")
    if env:
        return Path(env)
    return DEFAULT_STATE_DIR / "history.jsonl"


@dataclass
class Proposal:
    id: str
    harness: str  # "antigravity" | "claude"
    tool_name: str
    repo: str
    repo_root: str
    file_path: str
    rel_path: str
    before: str
    after: str
    is_new_file: bool
    created_at: float
    status: str = "pending"  # pending | approved | denied | amended | expired
    reason: str = ""
    amended_content: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Proposal:
        return cls(**data)


def encode_msg(msg: dict[str, Any]) -> bytes:
    return (json.dumps(msg, separators=(",", ":")) + "\n").encode("utf-8")


def decode_msg(line: bytes | str) -> dict[str, Any]:
    if isinstance(line, bytes):
        line = line.decode("utf-8")
    return json.loads(line)
