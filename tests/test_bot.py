import unittest
from unittest.mock import patch, MagicMock
import crypto_sniper_bot as bot

class BotTests(unittest.TestCase):
    def test_ema_calculation(self):
        self.assertAlmostEqual(bot.ema([1, 2, 3, 4, 5], 3), 4.0)

    def test_ema_rejects_short_input(self):
        with self.assertRaises(ValueError):
            bot.ema([1, 2], 3)

    def test_signal_template_contains_required_fields(self):
        signal = bot.Signal("BTC-USDT", "LONG", 100.0, 98.0, 104.0, 106.0, 3.0, "MEDIUM")
        message = bot.format_signal(signal)
        for label in ("Direction: LONG", "Entry", "Stop Loss", "TP1", "TP2",
                      "Risk/Reward", "Risk Level", "KuCoin"):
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

if __name__ == "__main__":
    unittest.main()
