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

# 実機なしで Web 画面まで動かす（モック）
cp .env.example .env            # VM_ADMIN_PASSWORD などを設定
PYTHONPATH=src python3 -m vm.main --hal mock
#   http://localhost:8080/dev    開発用操作パネル（人が来る・硬貨・ボタン・発話）
#   http://localhost:8080/       タブレット表示
#   http://localhost:8080/admin  管理画面（ユーザー名 admin）

# 実機（Raspberry Pi 4B）
pip install -e '.[rpi,llm]'
sudo apt install open-jtalk open-jtalk-mecab-naist-jdic hts-voice-nitech-jp-atr503-m001 alsa-utils
python3 -m vm.main --config config/vm.toml
```

### タブレット（Android）の設定
1. Pi とタブレットを同じ Wi-Fi に接続し、Chrome で `http://<PiのIPアドレス>:8080/` を開く。
2. メニュー →「ホーム画面に追加」で全画面表示のアプリとして使える（画面をタップしても全画面になる）。
3. 画面が消えないよう、タブレットの設定でスリープを「しない」（または最長）にする。

> ⚠️ Web 画面は暗号化なし（HTTP）です。**信頼できる家庭内 LAN だけで使い**、公衆・共用 Wi-Fi やインターネットには公開しないでください。

### API キー（`.env`、Git には入れない）
| 変数 | 用途 |
|---|---|
| `VM_ADMIN_PASSWORD` | 管理画面のパスワード（12文字以上。未設定・弱い値なら管理画面は無効） |
| `ANTHROPIC_API_KEY` | チャットボット（Claude）。`ant auth login` でも可。未設定ならキーワード応答で動く |
| `GOOGLE_STT_API_KEY` | 音声認識（Google Cloud Speech-to-Text）。未設定なら音声入力は無効（画面・ボタン・硬貨は動く） |
| `STT_API_KEY` | `[stt] engine = "whisper_api"` に切り替えた場合だけ使う |

#### Google Cloud Speech-to-Text の API キーを作る
1. Google Cloud コンソールでプロジェクトを作り、課金を有効にして **Cloud Speech-to-Text API** を有効化する。
2. 「API とサービス」→「認証情報」で API キーを作成し、**API の制限で Speech-to-Text だけ**を許可する。
3. `.env` に `GOOGLE_STT_API_KEY=...` を書く。予算アラートも設定しておく。
4. データロギング（音声の提供）には**参加しない**（既定のまま）。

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
| voice（音声合成・音声認識） | ✅ Open JTalk、マイク入力＋発話区間検出＋Google Cloud Speech-to-Text（実機・実キー未検証） |
| dialog（チャットボット） | ✅ Claude（構造化出力・失敗時はキーワード応答へ自動切替）＋キーワード応答 |
| タブレット表示・管理Web | ✅ 実装・テスト済み（商品画像の登録、在庫・釣銭・異常解除・売上） |
| QR決済 | ⬜ インタフェースのみ（後回し） |
