"""اختبارات بلا شبكة: وسيط، ربيعيات، علاوة، فحص وحدة، حدّ ثقة، فجوة."""
import csv
import os
import sys
import tempfile
import unittest
from collections import Counter
from datetime import datetime, timezone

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
        # نشرة 2026-12-23: مصدران ثانويان منقولان لا مؤكدان؛ نشرة
        # 2026-12-27: لا مصدر ثانوي عندنا فلا تُستعار مصدري غيرها
        old_bulletin = fetch.OFFICIAL_BULLETINS[0]
        self.assertEqual(old_bulletin["bulletin_date"], "2026-12-23")
        self.assertIn("غير مثبت", old_bulletin["note"])
        self.assertEqual(len(old_bulletin["secondary_sources"]), 2)
        new_bulletin = fetch.OFFICIAL_BULLETINS[-1]
        self.assertEqual(new_bulletin["bulletin_date"], "2026-12-30")
        self.assertIn("نسخة تجريبية", new_bulletin["source_warning"])
        self.assertEqual(new_bulletin["secondary_sources"], [])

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


class TestDatedDenominator(unittest.TestCase):
    """مقام مؤرخ: آخر نشرة ≤ تاريخ اللقطة، لا مقام ثابت ولا مستقبلي."""

    def test_bulletin_table_mid_is_buy_sell_average(self):
        self.assertEqual(
            [(b["bulletin_date"], b["buy_syp_per_usd"],
              b["sell_syp_per_usd"], b["mid_syp_per_usd"])
             for b in fetch.OFFICIAL_BULLETINS],
            [("2026-12-23", 134.0, 135.0, 134.5),
             ("2026-12-27", 137.5, 138.5, 138.0),
             ("2026-12-28", 137.5, 138.5, 138.0),
             ("2026-12-29", 137.5, 138.5, 138.0),
             ("2026-12-30", 137.5, 138.5, 138.0)])
        for b in fetch.OFFICIAL_BULLETINS:
            self.assertEqual(b["mid_syp_per_usd"],
                             (b["buy_syp_per_usd"] + b["sell_syp_per_usd"]) / 2)
            self.assertIn("cb.gov.sy", b["source_url"])

    def test_bad_mid_rejected_at_load(self):
        bad = {"bulletin_date": "2026-12-28", "buy_syp_per_usd": 137.5,
               "sell_syp_per_usd": 138.5, "mid_syp_per_usd": 139.0}
        with self.assertRaises(ValueError):
            fetch._validate_bulletin(bad)

    def test_snapshot_before_27_uses_134_50(self):
        # لا نشرات 24-26: لقطة 26 كانون مقامها نشرة 23 كانون
        for ts in ("2026-12-23T00:00:00Z", "2026-12-25T06:58:46Z",
                   "2026-12-26T21:43:56Z"):
            official = fetch.official_for_snapshot(ts)
            self.assertEqual(official["mid_syp_per_usd"], 134.5, ts)
            self.assertEqual(official["bulletin_date"], "2026-12-23", ts)

    def test_snapshot_on_and_after_27_uses_138(self):
        for ts, bulletin in (("2026-12-27T05:36:35Z", "2026-12-27"),
                             ("2026-12-28T12:00:00Z", "2026-12-28"),
                             ("2026-12-29T12:00:00Z", "2026-12-29"),
                             ("2026-12-30T23:59:59Z", "2026-12-30"),
                             ("2027-01-02T00:00:00Z", "2026-12-30")):
            official = fetch.official_for_snapshot(ts)
            self.assertEqual(official["mid_syp_per_usd"], 138.0, ts)
            self.assertEqual(official["bulletin_date"], bulletin, ts)
            self.assertEqual(official["buy_syp_per_usd"], 137.5, ts)
            self.assertEqual(official["sell_syp_per_usd"], 138.5, ts)

    def test_future_bulletin_never_used(self):
        # نشرة الغد لا تصير مقام اليوم مهما كانت أحدث معلومة عندنا
        official = fetch.official_for_snapshot("2026-12-26T23:59:59Z")
        self.assertNotEqual(official["bulletin_date"], "2026-12-27")
        only_future = [fetch.OFFICIAL_BULLETINS[-1]]
        self.assertIsNone(fetch.official_for_snapshot(
            "2026-12-26T00:00:00Z", bulletins=only_future))

    def test_no_prior_bulletin_no_premium_not_zero(self):
        self.assertIsNone(fetch.official_for_snapshot("2026-12-22T23:59:59Z"))
        side = fetch.summarize_side([145.0] * 12, Counter(), "user_buy", None)
        self.assertIsNone(side["premium_pct"])
        self.assertIsNone(side["premium_median_all_pct"])
        self.assertNotEqual(side["premium_pct"], 0)
        gap = fetch.build_gap_snapshot("2026-12-22T00:00:00Z", "x")
        self.assertIsNone(gap["official"])
        row = fetch.series_row(gap)
        self.assertEqual(row["official_mid_syp"], "")
        self.assertEqual(row["official_bulletin_date"], "")

    def _mock_fetch_side(self, prices):
        def fake(trade_type):
            rows = [(p, ["ShamCash"]) for p in prices]
            return prices, Counter({"ShamCash": len(prices)}), len(prices), \
                len(prices) * 2, rows, False
        return fake

    def test_fetch_snapshot_denominator_follows_snapshot_date(self):
        prices = [144.0 + i * 0.1 for i in range(15)]
        saved = fetch.fetch_side
        fetch.fetch_side = self._mock_fetch_side(prices)
        try:
            before = fetch.fetch_snapshot(
                datetime(2026, 12, 26, tzinfo=timezone.utc))
            after = fetch.fetch_snapshot(
                datetime(2026, 12, 28, tzinfo=timezone.utc))
            no_bulletin = fetch.fetch_snapshot(
                datetime(2026, 12, 22, tzinfo=timezone.utc))
        finally:
            fetch.fetch_side = saved
        self.assertEqual(before["official"]["mid_syp_per_usd"], 134.5)
        self.assertEqual(after["official"]["mid_syp_per_usd"], 138.0)
        self.assertEqual(after["official"]["bulletin_date"], "2026-12-28")
        self.assertLess(after["user_buy"]["premium_pct"],
                        before["user_buy"]["premium_pct"])
        self.assertIsNone(no_bulletin["official"])
        self.assertIsNone(no_bulletin["user_buy"]["premium_pct"])
        self.assertIsNone(no_bulletin["user_sell"]["premium_pct"])
        self.assertIn("no_bulletin", no_bulletin["official_status"])

    def test_correction_preserves_originals_and_is_idempotent(self):
        # لقطة 2026-12-27 كما نُشرت قبل التصحيح، بأسعارها المفلترة
        # المحفوظة نفسها: مقام 134.50 وعلاوتا 7.223/5.5874
        buy_prices = [143.9, 143.97, 144.0, 144.17, 144.18, 144.25, 145.0,
                      145.99, 146.0, 150.0, 151.29, 154.0, 154.0, 156.99, 157.0]
        sell_prices = [130.7, 132.47, 132.52, 132.62, 135.0, 137.01, 138.0,
                       139.0, 139.1, 140.06, 140.5, 141.05, 142.01, 142.02,
                       142.56, 142.66, 142.67, 154.0]
        original = {
            "timestamp_utc": "2026-12-27T05:36:35Z",
            "official": fetch.official_for_snapshot("2026-12-26T00:00:00Z"),
            "user_buy": {"premium_pct": 7.223, "premium_median_all_pct": 8.5428,
                         "confidence": "low",
                         "filtered_prices_syp_sorted": buy_prices},
            "user_sell": {"premium_pct": 5.5874, "premium_median_all_pct": 3.777,
                          "confidence": "low",
                          "filtered_prices_syp_sorted": sell_prices},
        }
        corrected, changed = fetch.correct_snapshot_denominator(original)
        self.assertTrue(changed)
        self.assertEqual(corrected["official"]["mid_syp_per_usd"], 138.0)
        self.assertEqual(corrected["official"]["bulletin_date"], "2026-12-27")
        # من الأسعار المفلترة المحفوظة: وسيطا أفضل 10 غير المقرَّبين
        # 144.215 شراءً و142.015 بيعاً على مقام 138.00
        self.assertEqual(corrected["user_buy"]["premium_pct"], 4.5036)
        self.assertEqual(corrected["user_sell"]["premium_pct"], 2.9094)
        correction = corrected["correction"]
        self.assertEqual(correction["correction_date"], "2027-01-02")
        self.assertEqual(correction["original_official"]["mid_syp_per_usd"], 134.5)
        self.assertEqual(
            correction["original_premiums"]["user_buy"]["premium_pct"], 7.223)
        self.assertEqual(
            correction["original_premiums"]["user_sell"]["premium_pct"], 5.5874)
        self.assertEqual(correction["recomputation_basis"],
                         "filtered_prices_syp_sorted")
        again, changed_again = fetch.correct_snapshot_denominator(corrected)
        self.assertFalse(changed_again)
        self.assertEqual(again, corrected)  # الأصل لا يُطمس بتشغيل ثانٍ

    def test_correct_snapshot_before_27_untouched(self):
        snap = {"timestamp_utc": "2026-12-26T21:43:56Z",
                "official": fetch.official_for_snapshot("2026-12-26T00:00:00Z"),
                "user_buy": {"premium_pct": 7.6208, "confidence": "low"},
                "user_sell": {"premium_pct": 5.6059, "confidence": "normal"}}
        corrected, changed = fetch.correct_snapshot_denominator(snap)
        self.assertFalse(changed)
        self.assertNotIn("correction", corrected)


if __name__ == "__main__":
    unittest.main()
