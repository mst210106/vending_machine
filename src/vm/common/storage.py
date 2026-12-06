"""モジュールごとの小さな状態ファイル（JSON・アトミック書込み）.

各モジュールは自分の状態ファイルだけを持ち、他モジュールのファイルを読まない（疎結合）。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def load_json(path: str | os.PathLike[str], default: Any) -> Any:
    p = Path(path)
    if not p.exists():
        return default
    with p.open(encoding="utf-8") as f:
        return json.load(f)


def save_json(path: str | os.PathLike[str], data: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)  # 停電時も「古い」か「新しい」のどちらかが必ず残る
