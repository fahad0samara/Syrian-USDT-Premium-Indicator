"""اختبارات مولّد الصفحة بلا شبكة: محور بلا قصّ ولا مستقبل، تسميات داخل
الرسم، وقطع الخط عند أي فجوة."""
import copy
import json
import os
import re
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import render  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")


def load_snap():
    with open(os.path.join(ROOT, "data/latest.json"), encoding="utf-8") as f:
        return json.load(f)


class TestDistributionChart(unittest.TestCase):
    def test_ticks_inside_viewbox_and_row_labels_present(self):
        snap = load_snap()
        for compact in (False, True):
            svg = render.svg_distribution(snap, compact=compact)
            width = 420 if compact else 860
            xs = [float(v) for v in re.findall(r'x1="(-?[\d.]+)"', svg)]
            self.assertTrue(all(0 <= v <= width for v in xs), xs)
            self.assertIn("شراء المستخدم", svg)
            self.assertIn("بيع المستخدم", svg)
            self.assertIn("<title>", svg)  # سعر كل نقطة عند اللمس/التمرير
            self.assertIn("وسيط أفضل 10", svg)


class TestLineChartAxis(unittest.TestCase):
    def test_no_future_or_padding_dates(self):
        pts = [(datetime(2026, 11, 3), 18.3), (datetime(2026, 11, 30), 36.0)]
        svg = render.svg_line_chart([([pts], "#8A94A6", "علاوة")], "اختبار")
        self.assertIn("2026-11-03", svg)
        self.assertIn("2026-11-30", svg)
        self.assertNotIn("2026-12", svg)

    def test_gap_row_breaks_segment(self):
        series = [
            {"timestamp_utc": "2026-12-25T06:58:46Z", "user_buy_premium_pct": "8.9"},
            {"timestamp_utc": "2026-12-26T06:58:46Z", "user_buy_premium_pct": ""},
            {"timestamp_utc": "2026-12-27T06:58:46Z", "user_buy_premium_pct": "9.1"},
        ]
        segments = render.series_segments(series, "user_buy_premium_pct")
        self.assertEqual(len(segments), 2)


class TestFinalCheckItems1To4(unittest.TestCase):
    def test_page_cap_warning_only_when_reached(self):
        snap = load_snap()
        uncapped = copy.deepcopy(snap)
        uncapped["user_buy"]["page_cap_reached"] = False
        uncapped["user_sell"]["page_cap_reached"] = False
        self.assertEqual(render.page_cap_note(uncapped), "")
        capped = copy.deepcopy(snap)
        capped["user_buy"]["page_cap_reached"] = True
        capped["user_buy"]["n_filtered"] = 100
        capped["user_buy"]["n_matching_total_reported"] = 137
        note = render.page_cap_note(capped)
        self.assertIn("مقصوصة بسقف التصفح", note)
        self.assertIn("شراء المستخدم", note)
        self.assertIn("137", note)
        self.assertNotIn("بيع المستخدم (", note)

    def test_trade_type_note_conditional(self):
        # مستقل عن اللقطة الحالية: غياب الرمز يطبع الملاحظة، وحضوره يخفيها.
        snap = load_snap()
        without = copy.deepcopy(snap)
        without["user_buy"].pop("binance_trade_type", None)
        without["user_sell"].pop("binance_trade_type", None)
        self.assertIn("لا تحفظ رمز", render.trade_type_note(without))
        with_type = copy.deepcopy(snap)
        with_type["user_buy"]["binance_trade_type"] = "BUY"
        with_type["user_sell"]["binance_trade_type"] = "SELL"
        self.assertEqual(render.trade_type_note(with_type), "")

    def test_quote_parenthetical_sham_reference_explicit(self):
        snap = load_snap()
        text = render.quote_parenthetical(snap["user_buy"], snap["status"], "اليوم")
        buy = snap["user_buy"]
        sham = buy["payment_method_offer_counts"].get("ShamCash", 0)
        self.assertTrue(text.startswith(
            f"أفضل 10 من {buy['n_filtered']} عرضاً مفلتراً من أصل "
            f"{buy['n_unfiltered_total']} قبل الفلتر؛ "
            f"من الـ{buy['n_filtered']} المفلترة {sham} تقبل شام كاش"), text)
        self.assertNotIn(f"منها {sham}", text)

    def test_fmt_pct_half_up_no_double_rounding(self):
        self.assertIn("+3.1%", render.fmt_pct(3.052))
        self.assertIn("+3.1%", render.fmt_pct("3.05"))
        self.assertEqual(render.fmt(2.4458, 1), "2.4")

    def test_bulletin_age_two_days(self):
        self.assertEqual(render.bulletin_age_text(2), "قبل الرصد بيومين")
        self.assertEqual(render.bulletin_age_text(3), "قبل الرصد بـ3 أيام")
        self.assertEqual(render.bulletin_age_text(1), "قبل الرصد بيوم واحد")


if __name__ == "__main__":
    unittest.main()
