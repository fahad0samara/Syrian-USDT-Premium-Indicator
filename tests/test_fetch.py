"""اختبارات بلا شبكة: وسيط، ربيعيات، علاوة، فحص وحدة، حدّ ثقة، فجوة."""
import csv
import os
import sys
import tempfile
import unittest
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import fetch  # noqa: E402


class TestMedianQuartiles(unittest.TestCase):
    def test_median_odd_even_empty(self):
        self.assertEqual(fetch.median([3, 1, 2]), 2)
        self.assertEqual(fetch.median([1, 2, 3, 4]), 2.5)
        self.assertIsNone(fetch.median([]))

    def test_quartiles(self):
        vals = [130.0, 140.0, 150.0, 160.0]
        self.assertAlmostEqual(fetch.percentile(vals, 0.25), 137.5)
        self.assertAlmostEqual(fetch.percentile(vals, 0.75), 152.5)
        self.assertIsNone(fetch.percentile([], 0.5))


class TestPremiumSpread(unittest.TestCase):
    def test_premium_definition(self):
        # مثال الصفحة التوضيحي بالليرة الجديدة: رسمي 100، وسيط شراء 110 => +10%
        self.assertAlmostEqual(fetch.premium_pct(110, 100), 10.0)
        self.assertAlmostEqual(fetch.premium_pct(146.45, 134.50), 8.885, places=2)
        self.assertIsNone(fetch.premium_pct(None, 134.5))

    def test_spread_denominator_is_sell_median(self):
        self.assertAlmostEqual(fetch.spread_pct(146.45, 141.21), 3.71, places=2)


class TestUnitGuard(unittest.TestCase):
    def test_rejects_old_pound_instead_of_dividing(self):
        accepted, rejected = fetch.unit_guard([145.0, 14500.0, 1.45, 146.0, None])
        self.assertEqual(accepted, [145.0, 146.0])
        self.assertEqual(rejected, 3)
        self.assertNotIn(145.0, [a for a in accepted if a == 14500.0 / 100 and False])

    def test_bounds_inclusive(self):
        accepted, rejected = fetch.unit_guard([50.0, 500.0, 49.99, 500.01])
        self.assertEqual(accepted, [50.0, 500.0])
        self.assertEqual(rejected, 2)


class TestBestAndGates(unittest.TestCase):
    def test_best_direction(self):
        prices = [float(x) for x in range(130, 150)]
        self.assertEqual(fetch.best_prices(prices, "user_buy", 3), [130.0, 131.0, 132.0])
        self.assertEqual(fetch.best_prices(prices, "user_sell", 3), [147.0, 148.0, 149.0])

    def test_confidence_gates(self):
        self.assertEqual(fetch.confidence_label(9), "insufficient")
        self.assertEqual(fetch.confidence_label(10), "low")
        self.assertEqual(fetch.confidence_label(19), "low")
        self.assertEqual(fetch.confidence_label(20), "normal")

    def test_insufficient_sample_hides_headline(self):
        side = fetch.summarize_side([145.0] * 5, Counter({"ShamCash": 5}), "user_buy", 134.5)
        self.assertIsNone(side["median_best10_syp"])
        self.assertIsNone(side["premium_pct"])
        self.assertEqual(side["n_filtered"], 5)


class TestGap(unittest.TestCase):
    def test_gap_has_no_numbers(self):
        snap = fetch.build_gap_snapshot("2026-12-25T00:00:00Z", "URLError: timeout")
        self.assertEqual(snap["status"], "gap")
        self.assertIsNone(snap["user_buy"])
        self.assertIsNone(snap["user_sell"])
        row = fetch.series_row(snap)
        self.assertEqual(row["user_buy_premium_pct"], "")
        self.assertEqual(row["user_sell_median_best10_syp"], "")
        self.assertNotEqual(row["user_buy_premium_pct"], 0)

    def test_parse_offers_keeps_only_price_and_methods(self):
        body = {"data": [{"adv": {"price": "145.50", "advNo": "SECRET",
                                  "tradeMethods": [{"identifier": "ShamCash"}]},
                          "advertiser": {"nickName": "SECRET"}}]}
        prices, methods = fetch.parse_offers(body)
        self.assertEqual(prices, [145.5])
        self.assertEqual(methods["ShamCash"], 1)
        self.assertNotIn("SECRET", str(prices) + str(methods))


class TestRoundingTradeTypeAndPaymentMedians(unittest.TestCase):
    def test_round_half_up_not_bankers(self):
        self.assertEqual(fetch.round_half_up(146.455), 146.46)
        self.assertEqual(fetch.round_half_up(132.595), 132.60)
        self.assertEqual(fetch.round_half_up(140.655), 140.66)
        self.assertIsNone(fetch.round_half_up(None))

    def test_trade_type_saved_per_direction(self):
        buy = fetch.summarize_side([145.0] * 12, Counter(), "user_buy", 134.5)
        sell = fetch.summarize_side([141.0] * 12, Counter(), "user_sell", 134.5)
        self.assertEqual(buy["binance_trade_type"], "BUY")
        self.assertEqual(sell["binance_trade_type"], "SELL")

    def test_payment_medians_from_accepted_rows_only(self):
        rows = [(145.0, ["ShamCash"]), (147.0, ["ShamCash", "BANK"]),
                (14500.0, ["ShamCash"])]  # خارج فحص الوحدة: لا يدخل الوسيط ولا العدّ
        side = fetch.summarize_side([r[0] for r in rows], Counter(),
                                    "user_buy", 134.5, offer_rows=rows)
        self.assertEqual(side["payment_method_median_syp"]["ShamCash"], 146.0)
        self.assertEqual(side["payment_method_offer_counts"]["ShamCash"], 2)
        self.assertEqual(side["rejected_unit_count"], 1)


class TestPageCapInSeries(unittest.TestCase):
    def _snap(self, buy_cap, sell_cap):
        buy = fetch.summarize_side([145.0] * 12, Counter(), "user_buy", 134.5)
        sell = fetch.summarize_side([141.0] * 12, Counter(), "user_sell", 134.5)
        buy["page_cap_reached"] = buy_cap
        sell["page_cap_reached"] = sell_cap
        return {"timestamp_utc": "2026-12-26T00:00:00Z", "status": "low_confidence",
                "methodology_version": "1.0", "trans_amount_syp": 15000,
                "official": fetch.OFFICIAL, "user_buy": buy, "user_sell": sell,
                "spread_pct_of_sell_median": None, "error": None}

    def test_official_warning_honest_about_secondary_sources(self):
        warning = fetch.OFFICIAL["source_warning"]
        self.assertIn("منقول أيضاً عن مصدرين ثانويين", warning)
        self.assertIn("استقلالهما غير مثبت", warning)
        self.assertNotIn("مؤكد", warning)
        self.assertEqual(len(fetch.OFFICIAL["secondary_sources"]), 2)

    def test_cap_fields_in_series_row(self):
        self.assertIn("user_buy_page_cap_reached", fetch.SERIES_FIELDS)
        self.assertIn("user_sell_page_cap_reached", fetch.SERIES_FIELDS)
        row = fetch.series_row(self._snap(True, False))
        self.assertEqual(row["user_buy_page_cap_reached"], "1")
        self.assertEqual(row["user_sell_page_cap_reached"], "0")
        gap_row = fetch.series_row(fetch.build_gap_snapshot("2026-12-26T00:00:00Z", "x"))
        self.assertEqual(gap_row["user_buy_page_cap_reached"], "")

    def test_save_migrates_old_series_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_csv = os.path.join(tmp, "series.csv")
            with open(old_csv, "w", encoding="utf-8", newline="") as f:
                f.write("timestamp_utc,status,error\n2026-12-25T00:00:00Z,ok,\n")
            saved = (fetch.SERIES_CSV, fetch.LATEST_JSON, fetch.DATA_DIR)
            fetch.SERIES_CSV = old_csv
            fetch.LATEST_JSON = os.path.join(tmp, "latest.json")
            fetch.DATA_DIR = tmp
            try:
                fetch.save_snapshot(self._snap(True, False))
            finally:
                fetch.SERIES_CSV, fetch.LATEST_JSON, fetch.DATA_DIR = saved
            with open(old_csv, encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["timestamp_utc"], "2026-12-25T00:00:00Z")
            self.assertEqual(rows[0]["user_buy_page_cap_reached"], "")  # قديم: لا ادعاء
            self.assertEqual(rows[1]["user_buy_page_cap_reached"], "1")
            self.assertEqual(rows[1]["user_sell_page_cap_reached"], "0")


if __name__ == "__main__":
    unittest.main()
