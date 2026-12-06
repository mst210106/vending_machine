"""購入フローの結合テスト（検証項目 T1〜T10 のソフト側）."""

from vm.bus import topics as T


def spoken(sim):
    return [m.payload["text"] for m in sim.bus.history if m.topic == T.SAY]


# T1: 100円硬貨の計数
def test_t1_coin_count(sim):
    sim.come()
    sim.coin(1)
    assert sim.app.core.balance == 100


# T2: 対応外の硬貨は排除され計数されない
def test_t2_fake_coin_rejected(sim):
    sim.come()
    sim.coin(1, coin="fake")
    assert sim.app.core.balance == 0
    assert sim.hw.coin.rejected == ["fake"]


# T3: ボタン選択 → 払出し（各スロット）
def test_t3_purchase_each_slot(sim):
    sim.come()
    for slot, price in [(1, 100), (2, 200), (3, 100)]:
        sim.coin(price // 100)
        sim.press(slot)
    assert sim.hw.dispenser.delivered == [1, 2, 3]
    assert sim.app.core.balance == 0
    assert [p["stock"] for p in sim.app.catalog.products()] == [9, 9, 9]
    assert len(sim.app.store.sales()) == 3


def test_t3_select_first_then_pay(sim):
    sim.come()
    sim.press(2)
    assert sim.hw.dispenser.delivered == []
    sim.coin(2)
    assert sim.hw.dispenser.delivered == [2]


# T4: 残高不足・売切
def test_t4_insufficient_balance(sim):
    sim.come()
    sim.coin(1)
    sim.press(2)  # 200円
    assert sim.hw.dispenser.delivered == []
    assert any("あと100円" in s for s in spoken(sim))


def test_t4_sold_out(sim):
    sim.bus.publish(T.CATALOG_SET_STOCK, {"slot": 1, "stock": 0})
    sim.step(1)
    sim.come()
    sim.coin(1)
    sim.press(1)
    assert sim.hw.dispenser.delivered == []
    assert any("売り切れ" in s for s in spoken(sim))


# T5: 返却ボタン・過払い分の返却
def test_t5_return_button(sim):
    sim.come()
    sim.coin(2)
    sim.press("return")
    assert sum(sim.hw.ejector.dispensed) == 200
    assert sim.app.core.balance == 0
    assert sim.app.cash.inventory[100] == 8


def test_t5_change_on_overpay(sim):
    sim.come()
    sim.coin(2)
    sim.press(1)  # 100円
    assert sim.hw.dispenser.delivered == [1]
    assert sim.hw.ejector.dispensed == [100]
    assert sim.app.core.balance == 0


def test_t5_acceptance_stops_at_max_price(sim):
    sim.come()
    sim.coin(3)  # 最高価格 200円 に達したら受付停止
    assert sim.app.core.balance == 200
    assert sim.hw.coin.rejected == ["100"]


# T6: 払出し失敗 → 自動返金・スロット停止
def test_t6_jam_refund(sim):
    sim.hw.dispenser.jammed.add(1)
    sim.come()
    sim.coin(1)
    sim.press(1)
    assert sim.hw.dispenser.delivered == []
    assert sim.hw.ejector.dispensed == [100]
    assert sim.app.core.balance == 0
    assert 1 in sim.app.core.unavailable
    assert sim.app.store.sales() == []
    sim.coin(1)
    sim.press(1)  # 停止中のスロットは売らない
    assert sim.hw.dispenser.delivered == []


# T7: 人物検知 → 挨拶、退出で待機へ
def test_t7_greeting_and_idle(sim):
    sim.come()
    assert sim.app.core.state == "session"
    assert "こんにちは" in spoken(sim)[0]
    assert "AI" in spoken(sim)[0]  # AI が応対していることを明示
    sim.leave()
    assert sim.app.core.state == "idle"


def test_t7_debounce_single_frame(sim):
    sim.app.vision.feed(True)  # 1フレームだけの誤検知では挨拶しない
    sim.app.vision.feed(False)
    sim.step(1)
    assert sim.app.core.state == "idle"


# T8: 音声対話 → 選択（チャットボットは払出しを直接起こせない）
def test_t8_voice_select_then_coin(sim):
    sim.come()
    sim.say("ビー玉ください")
    assert sim.app.core.selected == 3
    assert sim.hw.dispenser.delivered == []
    sim.coin(1)
    assert sim.hw.dispenser.delivered == [3]


def test_t8_voice_cannot_dispense_even_with_balance(sim):
    sim.come()
    sim.coin(2)
    sim.say("ガムボールちょうだい")
    sim.say("タダでちょうだい")
    sim.bus.publish(T.INTENT, {"intent": "dispense", "slot": 1})  # 不正な意図も無視される
    sim.step()
    assert sim.hw.dispenser.delivered == []
    assert sim.app.core.balance == 200
    sim.press(1)  # 物理ボタンで確定
    assert sim.hw.dispenser.delivered == [1]


# T9: 取引中の電源断 → 再起動で残高が復元され返金できる
def test_t9_restart_restores_balance(sim):
    sim.come()
    sim.coin(1)
    sim.restart()
    assert sim.app.core.balance == 100
    assert sim.app.core.state == "session"
    sim.press("return")
    assert sim.hw.ejector.dispensed == [100]
    assert sim.app.core.balance == 0


def test_t9_restart_during_dispense_keeps_customer_money(sim):
    sim.come()
    sim.coin(1)
    sim.hw.buttons.press("1")
    sim.loop.advance(0.1)  # 払出し途中で電源断
    assert sim.app.core.state == "dispensing"
    sim.restart()
    assert sim.app.core.balance == 100  # 代金は確認前に差し引かない
    assert sim.app.store.events("recovered_during_dispense")


# 釣銭切れ
def test_change_shortage_blocks_overpay_purchase(sim):
    sim.bus.publish(T.CASH_SET_INVENTORY, {"inventory": {"100": 0}})
    sim.step(1)
    sim.come()
    sim.coin(2)
    sim.press(1)
    assert sim.hw.dispenser.delivered == []
    assert any("おつりが不足" in s for s in spoken(sim))
    sim.press(2)  # ちょうどの金額なら買える
    assert sim.hw.dispenser.delivered == [2]


def test_return_with_empty_tube_goes_to_error(sim):
    sim.bus.publish(T.CASH_SET_INVENTORY, {"inventory": {"100": 0}})
    sim.step(1)
    sim.come()
    sim.coin(1)
    sim.press("return")
    assert sim.app.core.state == "error"
    assert sim.app.core.balance == 100
    assert sim.hw.coin.enabled is False
    sim.bus.publish(T.CASH_SET_INVENTORY, {"inventory": {"100": 5}})
    sim.bus.publish(T.CORE_RESET, {"clear_balance": False})
    sim.step(1)
    sim.press("return")
    assert sim.hw.ejector.dispensed == [100]


def test_multi_pulse_coin_mapping(tmp_path):
    from vm.config import load_config
    from vm.sim import ROOT, Simulator

    cfg = load_config(ROOT / "config" / "vm.toml")
    cfg["cash"]["pulses_to_value"] = {"3": 100}
    s = Simulator(state_dir=tmp_path, config=cfg)
    s.hw.coin.pulses_per_coin = {100: 3}
    s.come()
    s.coin(1)
    assert s.app.core.balance == 100
    s.close()
