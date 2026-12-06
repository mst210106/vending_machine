# vending_machine — AI対話型・小型自動販売機

電子工作で作る卓上自動販売機。カメラで人を検知して挨拶し、音声でチャットボットと会話しながら商品を選び、
硬貨（釣銭あり）またはQRコード決済で購入できます。

- 🧪 検証機計画（現行）: [docs/phase1_prototype_plan.md](docs/phase1_prototype_plan.md)
- 📋 計画書（本格機）: [docs/project_plan.md](docs/project_plan.md)
- 🗳️ 決定ログ: [docs/decisions.md](docs/decisions.md)
- 🤖 エージェント定義: [.claude/agents/](.claude/agents/)
- 📏 規約: [CLAUDE.md](CLAUDE.md)

現在のフェーズ: **検証機フェーズ（Pi 4B・100円硬貨・予算2万円）**

## ソフトウェアの動かし方

```bash
# PC シミュレータ（実機不要）
PYTHONPATH=src python3 -m vm.sim                      # 対話モード（help でコマンド一覧）
PYTHONPATH=src python3 -m vm.sim scenarios/basic.txt  # 基本シナリオ
PYTHONPATH=src python3 -m vm.sim scenarios/failures.txt  # 異常系シナリオ

# テスト
python3 -m pytest -q

# 実機（Raspberry Pi 4B）
pip install -e '.[rpi]'
python3 -m vm.main --config config/vm.toml
```

- 商品登録: `config/products.json`（価格は税込・100円単位）
- 配線・設定: `config/vm.toml`（GPIO 番号、サーボのチャンネル、タイムアウト等）
- メッセージ契約: [docs/architecture/messages.md](docs/architecture/messages.md)

### 実装状況（検証機）

| モジュール | 状態 |
|---|---|
| core（取引ステートマシン・永続化） | ✅ 実装・テスト済み |
| cash（100円計数・釣銭/返金） | ✅ 実装・テスト済み（実機 HAL は未検証） |
| dispenser（サーボ＋通過センサ停止） | ✅ 実装・テスト済み（実機 HAL は未検証） |
| catalog（商品登録・在庫） | ✅ 実装・テスト済み |
| ui（物理ボタン） | ✅ 実装・テスト済み |
| vision（人物検知） | ✅ 枠組み＋OpenCV HOG 実装（実機未検証） |
| voice（音声合成） | ✅ Open JTalk 実装（実機未検証）／音声認識は未実装 |
| dialog（チャットボット） | ✅ ルールベース応答／LLM 連携は未実装 |
| タブレット表示・管理Web | ⬜ 未実装 |
| QR決済 | ⬜ インタフェースのみ（後回し） |
