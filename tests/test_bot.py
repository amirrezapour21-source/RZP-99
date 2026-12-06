import unittest
from unittest.mock import patch, MagicMock
import crypto_sniper_bot as bot

class BotTests(unittest.TestCase):
    def test_active_symbols_selects_top_liquid_usdt_and_excludes_leveraged(self):
        tickers = [
            {"symbol": f"COIN{i}-USDT", "volValue": str(i), "buy":"99.95", "sell":"100.05"}
            for i in range(1, 46)
        ] + [
            {"symbol": "BTC3L-USDT", "volValue": "999", "buy":"99.95", "sell":"100.05"},
            {"symbol": "ETH-USDC", "volValue": "1000", "buy":"99.95", "sell":"100.05"},
        ]
        with patch.object(bot, "api", return_value={"ticker": tickers}), \
             patch.object(bot, "has_minimum_listing_history", return_value=True):
            symbols = bot.active_symbols(40)
        self.assertEqual(len(symbols), 40)
        self.assertEqual(symbols[0], "COIN45-USDT")
        self.assertNotIn("BTC3L-USDT", symbols)
        self.assertTrue(all(s.endswith("-USDT") for s in symbols))

    def test_new_listing_without_30_days_of_daily_history_is_rejected(self):
        now=2_000_000_000
        recent=[{"time":now-12*86400}]
        with patch.object(bot,"candles",return_value=recent):
            self.assertFalse(bot.has_minimum_listing_history("GAIB-USDT",now=now))

    def test_market_with_at_least_30_days_of_history_is_eligible(self):
        now=2_000_000_000
        history=[{"time":now-35*86400+i*86400} for i in range(35)]
        with patch.object(bot,"candles",return_value=history):
            self.assertTrue(bot.has_minimum_listing_history("BTC-USDT",now=now))

    def test_active_symbols_skips_recent_listings_and_fills_from_next_liquid_markets(self):
        tickers=[
            {"symbol":"NEW1-USDT","volValue":"100","buy":"99.95","sell":"100.05"},
            {"symbol":"NEW2-USDT","volValue":"90","buy":"99.95","sell":"100.05"},
            {"symbol":"OLD1-USDT","volValue":"80","buy":"99.95","sell":"100.05"},
            {"symbol":"OLD2-USDT","volValue":"70","buy":"99.95","sell":"100.05"},
        ]
        def old_enough(symbol):
            return symbol.startswith("OLD")
        with patch.object(bot,"api",return_value={"ticker":tickers}), \
             patch.object(bot,"has_minimum_listing_history",side_effect=old_enough):
            self.assertEqual(bot.active_symbols(2),["OLD1-USDT","OLD2-USDT"])

    def test_ticker_spread_pct_calculates_midpoint_spread(self):
        self.assertAlmostEqual(bot.ticker_spread_pct({"buy":"99.95","sell":"100.05"}),0.1)

    def test_ticker_spread_pct_rejects_missing_or_invalid_quotes(self):
        self.assertIsNone(bot.ticker_spread_pct({"buy":"0","sell":"1"}))
        self.assertIsNone(bot.ticker_spread_pct({"buy":"101","sell":"100"}))

    def test_pending_signal_expires_after_one_hour(self):
        position={"created_at":1000,"entered":False}
        self.assertFalse(bot.signal_entry_expired(position,4599))
        self.assertTrue(bot.signal_entry_expired(position,4600))

    def test_entered_signal_does_not_expire(self):
        position={"created_at":1000,"entered":True}
        self.assertFalse(bot.signal_entry_expired(position,100000))

    def test_active_symbols_rejects_markets_with_wide_or_missing_spread(self):
        tickers=[
            {"symbol":"WIDE-USDT","volValue":"1000","buy":"99.0","sell":"101.0"},
            {"symbol":"UNKNOWN-USDT","volValue":"900"},
            {"symbol":"TIGHT-USDT","volValue":"800","buy":"99.95","sell":"100.05"},
        ]
        with patch.object(bot,"api",return_value={"ticker":tickers}), \
             patch.object(bot,"has_minimum_listing_history",return_value=True):
            self.assertEqual(bot.active_symbols(1),["TIGHT-USDT"])

    def test_send_reports_missing_telegram_secrets(self):
        with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN":"", "TELEGRAM_CHAT_ID":""}, clear=False):
            with patch.object(bot, "LOG") as log, patch("builtins.print"):
                self.assertFalse(bot.send("test"))
                log.error.assert_called_once()

    @patch.object(bot, "urlopen")
    def test_send_delivers_to_telegram(self, mock_open):
        response = MagicMock()
        response.read.return_value = b'{"ok":true,"result":{}}'
        mock_open.return_value.__enter__.return_value = response
        with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN":"123:abc", "TELEGRAM_CHAT_ID":"456"}):
            self.assertTrue(bot.send("test signal"))

    def test_demand_zone_requires_fresh_first_retest_and_bullish_reaction(self):
        bars=[{"open":100.0,"close":100.5,"high":101.0,"low":99.0,"volume":100} for _ in range(35)]
        bars[30]={"open":99.0,"close":99.5,"high":100.5,"low":98.5,"volume":100}
        bars[31]={"open":99.2,"close":99.7,"high":100.4,"low":98.7,"volume":100}
        bars[32]={"open":100.0,"close":104.0,"high":104.5,"low":99.8,"volume":150}
        bars[33]={"open":103.0,"close":103.5,"high":104.0,"low":102.5,"volume":100}
        bars[34]={"open":100.2,"close":101.0,"high":101.5,"low":99.5,"volume":120}
        zone=bot.supply_demand_retest(bars,"LONG")
        self.assertIsNotNone(zone)
        self.assertEqual(zone["type"],"DEMAND")
        self.assertLessEqual(zone["low"],98.7)
        self.assertGreater(zone["high"],zone["low"])

    def test_supply_zone_requires_fresh_first_retest_and_bearish_reaction(self):
        bars=[{"open":100.5,"close":100.0,"high":101.0,"low":99.0,"volume":100} for _ in range(35)]
        bars[30]={"open":100.5,"close":100.0,"high":101.5,"low":99.5,"volume":100}
        bars[31]={"open":100.3,"close":99.9,"high":101.3,"low":99.6,"volume":100}
        bars[32]={"open":100.0,"close":96.0,"high":100.2,"low":95.5,"volume":150}
        bars[33]={"open":97.0,"close":96.5,"high":97.5,"low":96.0,"volume":100}
        bars[34]={"open":99.8,"close":99.0,"high":100.5,"low":98.5,"volume":120}
        zone=bot.supply_demand_retest(bars,"SHORT")
        self.assertIsNotNone(zone)
        self.assertEqual(zone["type"],"SUPPLY")
        self.assertGreater(zone["high"],zone["low"])

    def test_supply_demand_zone_rejects_already_retested_zone(self):
        bars=[{"open":100.0,"close":100.5,"high":101.0,"low":99.0,"volume":100} for _ in range(35)]
        bars[30]={"open":99.0,"close":99.5,"high":100.5,"low":98.5,"volume":100}
        bars[31]={"open":99.2,"close":99.7,"high":100.4,"low":98.7,"volume":100}
        bars[32]={"open":100.0,"close":104.0,"high":104.5,"low":99.8,"volume":150}
        bars[33]={"open":101.0,"close":101.5,"high":102.0,"low":99.5,"volume":100}
        bars[34]={"open":100.2,"close":101.0,"high":101.5,"low":99.5,"volume":120}
        self.assertIsNone(bot.supply_demand_retest(bars,"LONG"))

    def test_liquidity_sweep_requires_repeated_equal_lows_and_bullish_reclaim(self):
        bars=[]
        for i in range(40):
            bars.append({"time":i*3600,"open":100.0,"close":100.1,"high":101.0,"low":99.0,"volume":100})
        # Two confirmed swing lows at the same liquidity level.
        bars[15].update(low=98.0,open=99.0,close=99.2)
        bars[25].update(low=98.05,open=99.0,close=99.2)
        bars[-1].update(low=97.0,open=97.5,close=99.0,high=100.0)
        result=bot.liquidity_sweep_reclaim(bars,"LONG")
        self.assertIsNotNone(result)
        self.assertAlmostEqual(result["level"],98.025,places=2)

    def test_liquidity_sweep_rejects_single_unrepeated_low(self):
        bars=[{"time":i*3600,"open":100.0,"close":100.1,"high":101.0,"low":99.0,"volume":100} for i in range(40)]
        bars[15].update(low=98.0)
        bars[-1].update(low=97.0,open=97.5,close=99.0)
        self.assertIsNone(bot.liquidity_sweep_reclaim(bars,"LONG"))

    def test_structure_break_retest_requires_break_retest_and_continuation(self):
        bars=[]
        for i in range(21):
            bars.append({"time":i*900,"open":99.0,"close":99.5,"high":100.0,"low":98.0,"volume":100})
        bars[18].update(open=100.0,close=101.0,high=101.2,low=99.8)
        bars[19].update(open=100.0,close=100.4,high=100.5,low=99.95)
        bars[20].update(open=100.6,close=101.0,high=101.2,low=100.4)
        after=18*900
        self.assertTrue(bot.structure_break_retest(bars,"LONG",after))

    def test_structure_break_retest_rejects_break_without_retest(self):
        bars=[]
        for i in range(21):
            bars.append({"time":i*900,"open":99.0,"close":99.5,"high":100.0,"low":98.0,"volume":100})
        bars[18].update(open=100.0,close=101.0,high=101.2,low=100.0)
        bars[19].update(open=101.0,close=102.0,high=102.2,low=100.8)
        bars[20].update(open=102.0,close=103.0,high=103.2,low=101.8)
        self.assertFalse(bot.structure_break_retest(bars,"LONG",18*900))

    def test_structure_targets_use_next_swing_and_minimum_two_r(self):
        candles = [{"high": 103.0, "low": 90.0} for _ in range(10)]
        candles[4]["high"] = 106.0
        candles[7]["high"] = 109.0
        tp1, tp2, rr = bot.structure_targets(candles, "LONG", 100.0, 2.0)
        self.assertEqual(tp1, 106.0)
        self.assertEqual(tp2, 109.0)
        self.assertEqual(rr, 3.0)

    def test_structure_targets_reject_when_two_real_swing_levels_do_not_exist(self):
        candles = [{"high": 101.0, "low": 99.0} for _ in range(10)]
        self.assertIsNone(bot.structure_targets(candles, "SHORT", 100.0, 2.0))

    def test_structure_targets_requires_two_real_levels_for_short(self):
        candles = [{"high": 103.0, "low": 99.0} for _ in range(10)]
        candles[3]["low"] = 95.0
        self.assertIsNone(bot.structure_targets(candles, "SHORT", 100.0, 1.0))

    def test_structure_targets_uses_two_real_levels_for_short(self):
        candles = [{"high": 103.0, "low": 99.0} for _ in range(12)]
        candles[3]["low"] = 94.0
        candles[8]["low"] = 90.0
        tp1, tp2, rr = bot.structure_targets(candles, "SHORT", 100.0, 2.0)
        self.assertEqual((tp1,tp2),(94.0,90.0))
        self.assertEqual(rr,3.0)


    def test_candle_event_entry_and_long_targets(self):
        p={"side":"LONG","entry":100,"stop":98,"tp1":104,"tp2":106,"entered":False}
        self.assertEqual(bot.candle_event(p,{"high":101,"low":99}),["ENTRY"])
        p["entered"]=True
        self.assertEqual(bot.candle_event(p,{"high":105,"low":101}),["TP1"])
        p["tp1_hit"]=True
        self.assertEqual(bot.candle_event(p,{"high":107,"low":101}),["TP2"])


    def test_structure_targets_rejects_near_duplicate_swing_levels(self):
        candles=[{"high":103.0,"low":90.0} for _ in range(12)]
        candles[3]["high"]=104.0
        candles[7]["high"]=104.2
        self.assertIsNone(bot.structure_targets(candles,"LONG",100.0,2.0))

    def test_structure_targets_skips_near_level_and_uses_next_distinct_swing(self):
        candles=[{"high":103.0,"low":90.0} for _ in range(14)]
        candles[3]["high"]=104.0
        candles[7]["high"]=104.2
        candles[10]["high"]=106.0
        tp1,tp2,rr=bot.structure_targets(candles,"LONG",100.0,2.0)
        self.assertEqual((tp1,tp2),(104.0,106.0))
        self.assertEqual(rr,2.0)

    def test_structure_targets_rejects_tp1_beyond_five_r(self):
        candles=[{"high":103.0,"low":90.0} for _ in range(12)]
        candles[3]["high"]=117.0
        candles[8]["high"]=120.0
        self.assertIsNone(bot.structure_targets(candles,"LONG",100.0,2.0))

    def test_candle_event_prioritizes_stop_on_ambiguous_candle(self):
        p={"side":"LONG","entry":100,"stop":98,"tp1":104,"tp2":106,"entered":True}
        self.assertEqual(bot.candle_event(p,{"high":107,"low":97}),["SL"])

    def test_pending_long_entry_and_targets_in_same_candle_reports_all_events(self):
        p={"side":"LONG","entry":100,"stop":98,"tp1":104,"tp2":106,"entered":False}
        self.assertEqual(bot.candle_event(p,{"high":107,"low":99}),["ENTRY","TP1","TP2"])

    def test_pending_short_entry_and_targets_in_same_candle_reports_all_events(self):
        p={"side":"SHORT","entry":100,"stop":102,"tp1":96,"tp2":94,"entered":False}
        self.assertEqual(bot.candle_event(p,{"high":101,"low":93}),["ENTRY","TP1","TP2"])

    def test_pending_entry_stop_takes_priority_over_same_candle_targets(self):
        p={"side":"LONG","entry":100,"stop":98,"tp1":104,"tp2":106,"entered":False}
        self.assertEqual(bot.candle_event(p,{"high":107,"low":97}),["ENTRY","SL"])

    def test_monitor_does_not_advance_past_candle_when_notification_fails(self):
        p={"symbol":"BTC-USDT","side":"LONG","entry":100,"stop":98,"tp1":104,"tp2":106,
           "entered":False,"tp1_hit":False,"tp2_hit":False,"closed":False,
           "created_at":1000,"last_checked":900}
        bars=[{"time":1800,"high":105,"low":99}]
        with patch.object(bot,"candles",return_value=bars), patch.object(bot,"send",side_effect=[True,False]):
            self.assertTrue(bot.monitor_open_signals({"BTC-USDT:LONG:1000":p}))
        self.assertTrue(p["entered"])
        self.assertFalse(p["tp1_hit"])
        self.assertEqual(p["last_checked"],900)

    def test_pending_entry_and_stop_in_same_candle_reports_entry_then_stop(self):
        p={"side":"SHORT","entry":100,"stop":102,"tp1":96,"tp2":94,"entered":False}
        self.assertEqual(bot.candle_event(p,{"high":103,"low":99}),["ENTRY","SL"])

    def test_pending_signal_without_entry_touch_has_no_event(self):
        p={"side":"LONG","entry":100,"stop":98,"tp1":104,"tp2":106,"entered":False}
        self.assertEqual(bot.candle_event(p,{"high":99.9,"low":98.5}),[])

    def test_ema_calculation(self):
        self.assertAlmostEqual(bot.ema([1, 2, 3, 4, 5], 3), 4.0)

    def test_ema_rejects_short_input(self):
        with self.assertRaises(ValueError):
            bot.ema([1, 2], 3)

    def test_signal_template_contains_required_fields(self):
        signal = bot.Signal("BTC-USDT", "LONG", 100.0, 98.0, 104.0, 106.0, 3.0, "MEDIUM")
        message = bot.format_signal(signal)
        for label in ("LONG", "Entry:", "TP1:", "TP2:", "SL:", "RZP-99"):
            self.assertIn(label, message)

    @patch.object(bot, "urlopen", side_effect=OSError("offline"))
    def test_news_gate_blocks_when_all_sources_fail(self, _mock):
        with patch.object(bot, "FEEDS", ["https://invalid.test/rss"]):
            blocked, headlines, healthy = bot.news_gate()
        self.assertTrue(blocked)
        self.assertEqual(healthy, 0)

    @patch.object(bot, "urlopen")
    def test_news_gate_blocks_fresh_high_impact_headline(self, mock_open):
        response = MagicMock()
        response.read.return_value = b"<rss><channel><item><title>Major exchange hack reported</title></item></channel></rss>"
        mock_open.return_value.__enter__.return_value = response
        with patch.object(bot, "FEEDS", ["https://example.test/rss"]):
            blocked, headlines, healthy = bot.news_gate()
        self.assertTrue(blocked)
        self.assertEqual(healthy, 1)
        self.assertTrue(headlines)

    @patch.object(bot, "urlopen")
    def test_news_gate_allows_clean_healthy_feed(self, mock_open):
        response = MagicMock()
        response.read.return_value = b"<rss><channel><item><title>Crypto market weekly overview</title></item></channel></rss>"
        mock_open.return_value.__enter__.return_value = response
        with patch.object(bot, "FEEDS", ["https://example.test/rss"]):
            blocked, headlines, healthy = bot.news_gate()
        self.assertFalse(blocked)
        self.assertEqual(healthy, 1)

    def test_duplicate_open_signals_are_deduplicated_by_symbol(self):
        state={
            "BTC-USDT:LONG:100":{"symbol":"BTC-USDT","side":"LONG","closed":False},
            "BTC-USDT:LONG:200":{"symbol":"BTC-USDT","side":"LONG","closed":False},
            "ETH-USDT:SHORT:300":{"symbol":"ETH-USDT","side":"SHORT","closed":False},
            "SOL-USDT:LONG:400":{"symbol":"SOL-USDT","side":"LONG","closed":True},
        }
        changed=bot.deduplicate_active_signals(state)
        self.assertTrue(changed)
        self.assertEqual(set(state),{"BTC-USDT:LONG:100","ETH-USDT:SHORT:300","SOL-USDT:LONG:400"})

    def test_active_signal_blocks_same_symbol_even_if_direction_changes(self):
        state={"BTC-USDT:LONG:100":{"symbol":"BTC-USDT","side":"LONG","closed":False}}
        self.assertTrue(bot.has_active_signal(state,"BTC-USDT"))
        self.assertFalse(bot.has_active_signal(state,"ETH-USDT"))
        state["BTC-USDT:LONG:100"]["closed"]=True
        self.assertFalse(bot.has_active_signal(state,"BTC-USDT"))


    def test_daily_signal_count_includes_closed_signals_and_resets_by_utc_day(self):
        today=int(bot.datetime(2026,12,6,tzinfo=bot.timezone.utc).timestamp())
        state={
            "A":{"symbol":"A-USDT","created_at":today,"closed":True},
            "B":{"symbol":"B-USDT","created_at":today+60,"closed":False},
            "C":{"symbol":"C-USDT","created_at":today-86400,"closed":False},
        }
        self.assertEqual(bot.daily_signal_count(state,now=today+120),2)

    def test_market_regime_rejects_daily_four_hour_disagreement(self):
        rising=[{"open":i+1,"close":i+2,"high":i+3,"low":i,"volume":100} for i in range(80)]
        falling=[{"open":100-i,"close":99-i,"high":101-i,"low":98-i,"volume":100} for i in range(80)]
        with patch.object(bot,"candles",side_effect=[rising,falling]):
            self.assertIsNone(bot.market_regime())

    def test_spike_guard_rejects_fresh_large_range_candle(self):
        bars=[{"open":100,"close":100.1,"high":100.5,"low":99.5} for _ in range(30)]
        bars[-1]={"open":100,"close":103,"high":104,"low":99}
        self.assertFalse(bot.spike_guard(bars,"LONG"))


    def test_active_position_count_includes_pending_and_entered_but_not_closed(self):
        state={
            "A":{"side":"SHORT","closed":False,"entered":False},
            "B":{"side":"SHORT","closed":False,"entered":True},
            "C":{"side":"SHORT","closed":True,"entered":True},
            "D":{"side":"LONG","closed":False,"entered":True},
        }
        self.assertEqual(bot.active_position_count(state,"SHORT"),2)
        self.assertEqual(bot.active_position_count(state,"LONG"),1)

    def test_daily_stop_loss_count_counts_legacy_and_explicit_stops_only(self):
        today=int(bot.datetime(2026,12,6,tzinfo=bot.timezone.utc).timestamp())
        state={
            "A":{"symbol":"A-USDT","side":"SHORT","closed":True,"entered":True,
                 "last_checked":today+900},
            "B":{"symbol":"B-USDT","side":"LONG","closed":True,"entered":True,
                 "close_reason":"stop_loss","closed_at":today+1800},
            "C":{"symbol":"C-USDT","closed":True,"entered":True,"tp2_hit":True,
                 "last_checked":today+900},
            "D":{"symbol":"D-USDT","closed":True,"entered":False,"cancelled":True,
                 "last_checked":today+900},
            "E":{"symbol":"E-USDT","closed":False,"entered":True,
                 "close_reason":"stop_loss","last_checked":today+900},
            "F":{"symbol":"F-USDT","closed":True,"entered":True,
                 "close_reason":"stop_loss","closed_at":today-86400},
        }
        self.assertEqual(bot.daily_stop_loss_count(state,now=today+3600),2)

    def test_stop_loss_event_persists_reason_and_candle_close_time(self):
        p={"symbol":"BTC-USDT","side":"SHORT","entry":100,"stop":102,"tp1":96,"tp2":94,
           "entered":True,"tp1_hit":False,"tp2_hit":False,"closed":False,
           "created_at":1000,"last_checked":900}
        bars=[{"time":1800,"high":103,"low":99}]
        state={"BTC-USDT:SHORT:1000":p}
        with patch.object(bot,"candles",return_value=bars), patch.object(bot,"send",return_value=True):
            self.assertTrue(bot.monitor_open_signals(state))
        self.assertEqual(p["close_reason"],"stop_loss")
        self.assertEqual(p["closed_at"],1800)

if __name__ == "__main__":
    unittest.main()
