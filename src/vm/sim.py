"""PC シミュレータ（実機なしで購入フロー全体を動かす）.

    python -m vm.sim                       # 対話モード
    python -m vm.sim scenarios/basic.txt   # シナリオファイルを実行

全モジュールは実機と同じコードで動き、ハードだけがモックに置き換わる。
時刻は仮想時刻で、各コマンドの後に自動で数秒進める（待ち時間なしで再現できる）。
"""

from __future__ import annotations

import argparse
import shlex
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable

from .app import App, Hardware, build_app
from .bus import InMemoryBus, Message, topics as T
from .config import load_config
from .hal.mock import MockHardware
from .runtime import EventLoop
from .voice.tts import RecordingTTS

ROOT = Path(__file__).resolve().parents[2]

HELP = """\
コマンド一覧:
  come                  人が自販機に近づく
  leave                 人が立ち去る
  coin [枚数]            100円硬貨を入れる（既定 1枚）
  fake                  100円以外（偽硬貨など）を入れる → セレクタが弾く
  press <1|2|3>         商品ボタンを押す
  ret                   返却ボタンを押す
  say <言葉>             お客様が話す（例: say おすすめは？）
  jam <スロット>          そのスロットを詰まらせる（払出し失敗の再現）
  unjam <スロット>        詰まりを直す
  empty <スロット>        スロットの中身を空にする（登録在庫とのずれを再現）
  refill <枚数>          100円返却チューブの枚数を設定（管理者操作）
  reset                 異常状態を解除（管理者操作）
  wait [秒]              時間を進める（既定 5秒）
  status                状態を表示
  help / quit
"""


class Simulator:
    def __init__(self, state_dir: str | Path | None = None, config: dict[str, Any] | None = None, echo: bool = False, hour: int = 12) -> None:
        cfg = dict(config or load_config(ROOT / "config" / "vm.toml"))
        self._tmp = None
        if state_dir is None:
            self._tmp = tempfile.TemporaryDirectory(prefix="vm-sim-")
            state_dir = self._tmp.name
        cfg["state_dir"] = str(state_dir)
        # 商品登録ファイルは状態フォルダへ複製して使う（シミュレータの登録変更でリポジトリを汚さない）
        src = Path(cfg.get("products", "config/products.json"))
        src = src if src.is_absolute() else ROOT / src
        Path(state_dir).mkdir(parents=True, exist_ok=True)
        dst = Path(state_dir) / "products.json"
        if not dst.exists():
            dst.write_bytes(src.read_bytes())
        cfg["products"] = str(dst)
        self.cfg = cfg
        self.echo = echo
        self.hour = hour
        self.loop = EventLoop(virtual=True)
        self.bus = InMemoryBus(self.loop)
        self.hw = MockHardware(self.loop)
        self.tts = RecordingTTS(echo=False)  # 発話は _trace で表示する
        self.log: list[str] = []
        self.app: App = self._build()
        self.app.start()
        self.step(1.0)

    def _build(self) -> App:
        hw = Hardware(self.hw.coin, self.hw.ejector, self.hw.buttons, self.hw.motor, self.hw.drop_sensor, self.hw.presence)
        app = build_app(self.loop, self.bus, hw, self.cfg, self.tts, hour_fn=lambda: self.hour)
        self.bus.subscribe("vm/#", self._trace)
        return app

    def restart(self) -> None:
        """電源断→再起動の再現（状態ファイルは残し、プロセス内の状態は捨てる）。"""
        self.app.close()
        self.loop = EventLoop(virtual=True)
        self.bus = InMemoryBus(self.loop)
        old = self.hw
        self.hw = MockHardware(self.loop)
        self.hw.dispenser.hopper = old.dispenser.hopper
        self.app = self._build()
        self.app.start()
        self.step(1.0)

    def close(self) -> None:
        self.app.close()
        if self._tmp:
            self._tmp.cleanup()

    # ---- 表示 -------------------------------------------------------
    def _trace(self, msg: Message) -> None:
        p = {k: v for k, v in msg.payload.items() if k != "v"}
        line = None
        if msg.topic == T.COIN_INSERTED:
            line = f"🪙 {p['amount']}円 受付"
        elif msg.topic == T.DISPENSE:
            line = f"⚙️  スロット{p['slot']} 払出し開始"
        elif msg.topic == T.DISPENSE_RESULT:
            line = f"📦 スロット{p['slot']} {'払出し成功' if p['ok'] else '払出し失敗（' + str(p.get('reason')) + '）'}"
        elif msg.topic == T.CASH_PAYOUT_DONE:
            line = f"💴 {p['paid']}円 払出し{'完了' if p['ok'] else '失敗（' + str(p.get('reason')) + '）'}"
        elif msg.topic == T.PERSON and not msg.retained:
            line = "👀 人を検知" if p["present"] else "👀 人がいなくなった"
        elif msg.topic == T.INTENT:
            line = f"🤖 チャットボットの提案: {p}"
        elif msg.topic == T.HEARD:
            line = f"🗣️  お客様: {p['text']}"
        elif msg.topic == T.SAY:
            line = f"🔊 {p['text']}"
        if line:
            self.log.append(line)
            if self.echo:
                print("  " + line)

    def status(self) -> str:
        c = self.app.core
        products = " / ".join(
            f"{p['slot']}:{p['name']} {p['price']}円 在庫{p['stock']}" for p in self.app.catalog.products()
        )
        return (
            f"状態={c.state} 残高={c.balance}円 選択={c.selected} 人={'あり' if c.person else 'なし'} "
            f"硬貨受付={'可' if self.hw.coin.enabled else '停止'}\n"
            f"  商品: {products}\n"
            f"  返却チューブ: {self.app.cash.inventory.get(100, 0)}枚 / 返却口に出た硬貨: {sum(self.hw.ejector.dispensed)}円 "
            f"/ 取出口の商品: {self.hw.dispenser.delivered}"
        )

    # ---- 操作 -------------------------------------------------------
    def step(self, seconds: float = 5.0) -> None:
        self.loop.advance(seconds)

    def come(self) -> None:
        self.hw.presence.present = True
        self.step()

    def leave(self) -> None:
        self.hw.presence.present = False
        self.step(8.0)

    def coin(self, n: int = 1, coin: int | str = 100) -> None:
        for _ in range(n):
            if not self.hw.coin.insert(coin):
                line = f"↩️  硬貨（{coin}）は受け付けられず返却口へ戻りました"
                self.log.append(line)
                if self.echo:
                    print("  " + line)
            self.step(0.5)
        self.step()

    def press(self, button: str | int) -> None:
        self.hw.buttons.press(str(button))
        self.step()

    def say(self, text: str) -> None:
        self.app.voice.heard(text)
        self.step()

    def command(self, line: str) -> bool:
        """1行のコマンドを実行する。quit なら False。"""
        parts = shlex.split(line, comments=True)
        if not parts:
            return True
        cmd, args = parts[0], parts[1:]
        if cmd in ("quit", "exit", "q"):
            return False
        if cmd == "help":
            print(HELP)
        elif cmd == "come":
            self.come()
        elif cmd == "leave":
            self.leave()
        elif cmd == "coin":
            self.coin(int(args[0]) if args else 1)
        elif cmd == "fake":
            self.coin(1, coin="fake")
        elif cmd == "press":
            self.press(args[0])
        elif cmd == "ret":
            self.press("return")
        elif cmd == "say":
            self.say(" ".join(args))
        elif cmd == "jam":
            self.hw.dispenser.jammed.add(int(args[0]))
        elif cmd == "unjam":
            self.hw.dispenser.jammed.discard(int(args[0]))
        elif cmd == "empty":
            self.hw.dispenser.hopper[int(args[0])] = 0
        elif cmd == "refill":
            self.bus.publish(T.CASH_SET_INVENTORY, {"inventory": {"100": int(args[0])}})
            self.step(1.0)
        elif cmd == "reset":
            self.bus.publish(T.CORE_RESET, {"clear_balance": False})
            self.step(1.0)
        elif cmd == "wait":
            self.step(float(args[0]) if args else 5.0)
        elif cmd == "status":
            print(self.status())
        else:
            print(f"不明なコマンドです: {cmd}（help で一覧）")
        return True

    def run(self, lines: Iterable[str]) -> None:
        for line in lines:
            line = line.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if self.echo:
                print(f"> {line}")
            if not self.command(line):
                break


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="自動販売機シミュレータ")
    ap.add_argument("script", nargs="?", help="シナリオファイル（省略時は対話モード）")
    ap.add_argument("--state-dir", help="状態ファイルの保存先（省略時は一時フォルダ）")
    ap.add_argument("--hour", type=int, default=12, help="挨拶に使う時刻（0〜23）")
    args = ap.parse_args(argv)
    import logging

    logging.basicConfig(level=logging.WARNING, format="  ⚠️  %(message)s")
    sim = Simulator(args.state_dir, echo=True, hour=args.hour)
    try:
        if args.script:
            with open(args.script, encoding="utf-8") as f:
                sim.run(f)
            return
        print("自動販売機シミュレータ（help でコマンド一覧、quit で終了）")
        print(sim.status())
        while True:
            try:
                line = input("> ")
            except EOFError:
                break
            if not sim.command(line):
                break
    finally:
        sim.close()


if __name__ == "__main__":
    main(sys.argv[1:])
