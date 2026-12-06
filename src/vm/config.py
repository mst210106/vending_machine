"""設定ファイル（TOML）の読み込み."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any


def load_config(path: str | Path = "config/vm.toml") -> dict[str, Any]:
    with open(path, "rb") as f:
        return tomllib.load(f)


def int_keys(d: dict[str, Any]) -> dict[int, Any]:
    """TOML はキーが文字列なので、金額・スロット番号のキーを整数に直す。"""
    return {int(k): v for k, v in d.items()}


def load_dotenv(path: str | Path = ".env") -> None:
    """``.env``（KEY=VALUE 形式）を環境変数に読み込む。既に設定済みの値は上書きしない。"""
    p = Path(path)
    if not p.is_file():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if value:
            os.environ.setdefault(key.strip(), value)
