"""اختبارات مولّد الصفحة بلا شبكة: محور بلا قصّ ولا مستقبل، تسميات داخل
الرسم، وقطع الخط عند أي فجوة."""
import copy
import csv
import json
import os
import re
import shutil
import sys
import tempfile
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


class TestEarlySeriesBannerAndOfferCount(unittest.TestCase):
    def test_banner_shows_count_and_no_trend_claim(self):
        banner = render.early_series_banner(4, "25 كانون الأول 2026", 1.6)
        self.assertIn("لدينا 4 لقطات فقط", banner)
        self.assertIn("25 كانون الأول 2026", banner)
        self.assertIn("أسابيع من التجميع", banner)
        self.assertIn("لا يكفي لقراءة اتجاه", banner)

    def test_banner_tone_matches_page_fusha(self):
        # لهجة الشريط فصحى الصفحة نفسها، لا عامية منفصلة عنها.
        for n, span in ((0, 0), (1, 0), (2, 0.5), (4, 1.6), (40, 10)):
            banner = render.early_series_banner(n, "25 كانون الأول 2026", span)
            for dialect in ("لسا", "هادا", "عنا ", "بدنا", "بيكفي", "مو صفقات"):
                self.assertNotIn(dialect, banner)
            self.assertIn("ما زلنا في أول الطريق", banner)

    def test_banner_singular_and_dual(self):
        self.assertIn("لقطة واحدة فقط",
                      render.early_series_banner(1, "25 كانون الأول 2026", 0))
        self.assertIn("لقطتان فقط",
                      render.early_series_banner(2, "25 كانون الأول 2026", 0.5))
        self.assertIn("أي لقطة منشورة",
                      render.early_series_banner(0, "—", 0))

    def test_banner_disappears_after_weeks_of_snapshots(self):
        # ثلاثة أسابيع ولقطات كافية: لا يبقى ادعاء أن الوقت مبكر معلّقاً.
        self.assertEqual(
            render.early_series_banner(60, "25 كانون الأول 2026", 21), "")
        # امتداد طويل بلقطات قليلة جداً (فجوات) يبقي التنبيه.
        self.assertNotEqual(
            render.early_series_banner(4, "25 كانون الأول 2026", 40), "")
        # لقطات كثيرة مضغوطة في أيام قليلة تبقي التنبيه.
        self.assertNotEqual(
            render.early_series_banner(40, "25 كانون الأول 2026", 10), "")


class TestEarlySeriesPointsWithoutLine(unittest.TestCase):
    """حاجب المفزلك: الرسم لا يوصل اللقطات القليلة بخط يوحي باتجاه
    يناقض شريط أول الطريق؛ العتبة واحدة للخط واختفاء الشريط."""

    PTS = [(datetime(2026, 12, 25, 6, 58), 8.9),
           (datetime(2026, 12, 25, 18, 41), 5.6),
           (datetime(2026, 12, 26, 12, 53), 5.9),
           (datetime(2026, 12, 26, 21, 43), 7.6)]

    def test_points_only_when_not_connected(self):
        for compact in (False, True):
            svg = render.svg_line_chart(
                [([self.PTS], "#2563EB", "علاوة شراء المستخدم")],
                "اختبار", compact=compact, label_last=True, connect=False)
            self.assertNotIn("<polyline", svg)
            self.assertEqual(svg.count("<circle"), len(self.PTS))

    def test_line_when_connected(self):
        svg = render.svg_line_chart(
            [([self.PTS], "#2563EB", "علاوة شراء المستخدم")],
            "اختبار", connect=True)
        self.assertIn("<polyline", svg)
        self.assertEqual(svg.count("<circle"), len(self.PTS))

    def test_maturity_threshold_is_banner_threshold(self):
        self.assertTrue(render.series_mature(12, 21))
        self.assertFalse(render.series_mature(12, 20.9))
        self.assertFalse(render.series_mature(11, 30))
        self.assertFalse(render.series_mature(4, 1.6))
        for n, span in ((0, 0), (4, 1.6), (11, 30), (12, 20.9),
                        (12, 21), (60, 40)):
            banner_gone = render.early_series_banner(
                n, "25 كانون الأول 2026", span) == ""
            self.assertEqual(banner_gone, render.series_mature(n, span),
                             (n, span))


class TestEarlyBannerReferenceNeverDangles(unittest.TestCase):
    """إحالة «تنبيه أول الطريق أعلاه» لا تظهر إلا والتنبيه نفسه فوقها
    في الصفحة المولّدة كاملة، لا في الدالة وحدها."""

    def _build_page(self, banner_override=None):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        os.makedirs(os.path.join(tmp, "data"))
        shutil.copy(os.path.join(ROOT, "data/latest.json"),
                    os.path.join(tmp, "data/latest.json"))
        # سلسلة اصطناعية غير ناضجة حتماً: لقطتان بيومين، مهما تقدم التاريخ.
        fields = ["timestamp_utc", "status", "user_buy_median_best10_syp",
                  "user_buy_premium_pct", "user_sell_median_best10_syp",
                  "user_sell_premium_pct", "official_mid_syp",
                  "official_bulletin_date"]
        with open(os.path.join(tmp, "data/series.csv"), "w",
                  encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            for ts in ("2026-12-25T06:58:46Z", "2026-12-26T06:58:46Z"):
                writer.writerow({
                    "timestamp_utc": ts, "status": "low_confidence",
                    "user_buy_median_best10_syp": "146.45",
                    "user_buy_premium_pct": "8.89",
                    "user_sell_median_best10_syp": "141.21",
                    "user_sell_premium_pct": "4.99",
                    "official_mid_syp": "134.5",
                    "official_bulletin_date": "2026-12-23"})
        old_root, old_banner = render.ROOT, render.early_series_banner
        render.ROOT = tmp
        if banner_override is not None:
            render.early_series_banner = banner_override
        try:
            render.main()
        finally:
            render.ROOT, render.early_series_banner = old_root, old_banner
        with open(os.path.join(tmp, "index.html"), encoding="utf-8") as f:
            return f.read()

    def test_banner_present_above_its_reference(self):
        page = self._build_page()
        banner_at = page.index('<p class="warn early-banner">')
        self.assertIn("ما زلنا في أول الطريق", page)
        self.assertLess(banner_at, page.index("تنبيه أول الطريق أعلاه"))

    def test_no_reference_when_banner_absent(self):
        page = self._build_page(banner_override=lambda *a: "")
        self.assertNotIn('<p class="warn early-banner">', page)
        self.assertNotIn("تنبيه أول الطريق أعلاه", page)


class TestOfficialSecondarySourcesWording(unittest.TestCase):
    """حاجب المفزلك: لا «مؤكد من مصدرين»؛ منقول عنهما واستقلالهما غير
    مثبت، والروابط الفعلية من بيانات اللقطة ظاهرة بأسمائها."""

    def test_note_honest_and_linked(self):
        # نشرة بمصدرين ثانويين: منقول عنهما لا مؤكد، بروابطهما الفعلية
        off = {"secondary_sources": [
            "https://sp-today.com/news/syria-central-bank-raises-official-dollar-rate-134-nov-2026",
            "https://www.economics360.net/article.php?id=1718"],
            "verified_on": "2026-12-25"}
        note = render.official_secondary_note(off)
        self.assertIn("منقول أيضاً عن مصدرين ثانويين", note)
        self.assertIn("استقلالهما غير مثبت", note)
        self.assertIn("ليس تأكيداً مستقلاً", note)
        self.assertNotIn("مؤكد", note)
        for url in off["secondary_sources"]:
            self.assertIn(f'href="{url}"', note)
        self.assertIn("SP Today", note)
        self.assertIn("الاقتصاد 360", note)

    def test_note_no_secondary_source_not_borrowed(self):
        # نشرة 2026-12-27 بلا مصدر ثانوي عندنا: يُقال ذلك، لا تُستعار
        # مصدري نشرة 2026-12-23
        off = {"secondary_sources": [], "verified_on": "2027-01-02"}
        note = render.official_secondary_note(off)
        self.assertIn("لا مصدر ثانوي", note)
        self.assertNotIn("SP Today", note)
        self.assertEqual(render.official_secondary_note(None), "")

    def test_best10_definition_on_page_text(self):
        self.assertIn("أرخص 10 عروض مفلترة لشراء المستخدم",
                      render.BEST10_DEFINITION)
        self.assertIn("أعلى 10 عروض مفلترة لبيع المستخدم",
                      render.BEST10_DEFINITION)
        self.assertIn("الخامس والسادس", render.BEST10_DEFINITION)

    def test_offer_count_beside_big_premium(self):
        html = render.premium_with_count(7.6208, 18, "premium")
        self.assertIn("+7.6%", html)
        self.assertIn("أفضل 10 من 18 عرضاً مفلتراً", html)
        self.assertLess(html.index("+7.6%"), html.index("18 عرضاً"))


class TestLineChartLabels(unittest.TestCase):
    def test_short_series_no_duplicate_or_crowded_date_labels(self):
        # سلسلة يومين: الوسطى والأخيرة في اليوم نفسه، فلا يتكرر الوسم
        pts = [(datetime(2026, 12, 25, 6, 58), 8.9),
               (datetime(2026, 12, 25, 18, 41), 5.6),
               (datetime(2026, 12, 26, 12, 53), 5.9),
               (datetime(2026, 12, 26, 21, 43), 7.6)]
        for compact in (False, True):
            svg = render.svg_line_chart([([pts], "#2563EB", "علاوة")],
                                        "اختبار", compact=compact,
                                        label_last=True, connect=False)
            self.assertEqual(svg.count("2026-12-26"), 1, svg)
            self.assertEqual(svg.count("2026-12-25"), 1, svg)
            # وسم آخر نقطة بمرساة واتجاه صريحين حتى لا ينعكس فوقها في RTL
            self.assertIn('text-anchor="start"', svg)
            self.assertIn('direction="ltr"', svg)


class TestLinkTouchTarget(unittest.TestCase):
    def test_links_at_least_44px_tall_regardless_of_font(self):
        # تدقيق impeccable قاس روابط المصادر/التنزيل 37px بمقاييس خط
        # احتياطي؛ الحشو وحده لا يضمن 44، فالضمان min-height صريح.
        with open(os.path.join(ROOT, "src/render.py"), encoding="utf-8") as f:
            src = f.read()
        rule = re.search(r"a\{\{color:var\(--link\);([^}]*)\}\}", src)
        self.assertIsNotNone(rule)
        self.assertIn("display:inline-block", rule.group(1))
        self.assertIn("min-height:44px", rule.group(1))


class TestPaymentTotalNote(unittest.TestCase):
    def test_equal_total_not_claimed_greater(self):
        # لقطة 2027-01-01 الحية: شراء 22+1=23 من 23 مفلترة.
        note = render.payment_total_note(23, 23)
        self.assertIn("يساوي", note)
        self.assertNotIn("أكبر من", note)

    def test_greater_total_explained(self):
        note = render.payment_total_note(33, 31)
        self.assertIn("المجموع 33 أكبر من 31", note)
        smaller = render.payment_total_note(10, 15)
        self.assertIn("المجموع 10 أصغر من 15", smaller)
        self.assertIn("بلا طريقة دفع مسجلة", smaller)


class TestDenominatorBesidePremiumAndCorrection(unittest.TestCase):
    OFFICIAL_138 = {"mid_syp_per_usd": 138.0, "buy_syp_per_usd": 137.5,
                    "sell_syp_per_usd": 138.5, "bulletin_date": "2026-12-27"}

    def test_denominator_value_and_date_beside_premium(self):
        html = render.premium_with_count(4.5036, 15, "premium",
                                         official=self.OFFICIAL_138)
        self.assertIn("+4.5%", html)
        self.assertIn("مقامها الرسمي 138.00", html)
        self.assertIn("نشرة 27 كانون الأول 2026", html)
        self.assertLess(html.index("+4.5%"), html.index("138.00"))

    def test_correction_announcement_shows_original_and_corrected(self):
        snap = {
            "timestamp_utc": "2026-12-27T05:36:35Z",
            "user_buy": {"premium_pct": 4.5036},
            "user_sell": {"premium_pct": 2.9094},
            "correction": {
                "correction_date": "2027-01-02",
                "original_official": {"mid_syp_per_usd": 134.5,
                                      "bulletin_date": "2026-12-23"},
                "corrected_official": self.OFFICIAL_138,
                "original_premiums": {
                    "user_buy": {"premium_pct": 7.223},
                    "user_sell": {"premium_pct": 5.5874}},
            },
        }
        note = render.correction_note(snap, [])
        self.assertIn("تصحيح معلن بتاريخ 2 كانون الثاني 2027", note)
        self.assertIn("+7.2%", note)   # الأصلية محفوظة في الإعلان
        self.assertIn("+5.6%", note)
        self.assertIn("+4.5%", note)   # والمصححة بجانبها
        self.assertIn("+2.9%", note)
        self.assertIn("134.50", note)
        self.assertIn("138.00", note)
        self.assertIn("لم تُكتب صامتاً", note)

    def test_no_correction_no_announcement(self):
        self.assertEqual(render.correction_note({}, []), "")
        self.assertEqual(render.correction_note(
            {}, [{"premium_correction_date": ""}]), "")


if __name__ == "__main__":
    unittest.main()
