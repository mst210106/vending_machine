# CLAUDE.md — AI対話型・小型自動販売機プロジェクト

## 概要
Raspberry Pi 5（＋Arduino I/O）で、人物検知・音声対話（チャットボット）・現金/QR決済・商品管理を備えた卓上自動販売機を製作する。
計画の正本は `docs/project_plan.md`。**現在は検証機フェーズ**（Pi 4B 単体・100円硬貨のみ・予算2万円・QR後回し）で、計画は `docs/phase1_prototype_plan.md`。オーナー（ユーザー）が意思決定者。

## エージェント
`.claude/agents/` に定義。役割は計画書 §2 を参照。
- 計画: project-manager / 設計: system-architect, compliance-reviewer
- 実装: hardware-engineer, core-software-engineer, ai-interaction-engineer / 評価: test-evaluator

## 必須ルール
1. **権限分離**：金銭・払出しを指令できるのは `core` のみ。LLM（dialog）には持たせない。
2. **疎結合**：モジュール間は `Bus`（`vm/` トピック）＋契約（`src/vm/bus/contracts.py`）のみで連携。検証機はプロセス内バス、本格機は MQTT（ADR 0001）。契約変更はADR。
3. **モック必須**：ハード依存は HAL に閉じ込め、PC上のシミュレータで全フローを動かせること。
4. **法令・規格**：電源・無線・個人情報・AI応対・決済・表示・商品に関わる変更は compliance-reviewer のレビューを通す。
5. **プライバシー**：カメラ画像・音声・QRコード内容は保存・ログ出力しない（既定）。
6. **秘密情報**：APIキー等は `.env`（Git管理外）。コミットしない。
7. 金額は整数（円）。価格は税込総額で表示。
8. ドキュメントは日本語。図解できるものは Mermaid で図示する。
9. オーナー判断が必要な事項は勝手に決めず `docs/decisions.md` に起票する。

## 開発コマンド
- テスト: `python3 -m pytest -q`
- シミュレータ: `PYTHONPATH=src python3 -m vm.sim [scenarios/*.txt]`
- Python は 3.11 互換で書く（Raspberry Pi OS Bookworm）。
