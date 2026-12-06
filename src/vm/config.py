"""設定ファイル（TOML）の読み込み."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any


def load_config(path: str | Path = "config/vm.toml") -> dict[str, Any]:
    with open(path, "rb") as f:
        return tomllib.load(f)


def int_keys(d: dict[str, Any]) -> dict[int, Any]:
    """TOML はキーが文字列なので、金額・スロット番号のキーを整数に直す。"""
    return {int(k): v for k, v in d.items()}
