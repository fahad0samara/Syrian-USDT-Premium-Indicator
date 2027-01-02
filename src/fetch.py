#!/usr/bin/env python3
"""ساحب مؤشر علاوة USDT المعلنة على Binance مقابل الليرة السورية الجديدة.

مكتبة قياسية فقط. بلا حساب، بلا مفتاح، بلا تداول.
لا أسماء معلنين، لا أرقام إعلانات، لا JSON خام من المنصة؛ لكن قائمة أسعار
العروض المفلترة مرتبةً تُحفظ في latest.json لرسم التوزيع، فيمكن إعادة حساب
الوسائط والعلاوات منها، ولا يمكن إعادة بناء التصفية من عروض ما قبل الفلتر.
فشل السحب = صف فجوة صريح في السلسلة، لا صفر ولا رقم قديم متنكر.

التعريف (منهجية v1، 2026-12-25):
- طلب tradeType=BUY على Binance يعيد عروض بيع المعلنين = سعر شراء المستخدم،
  وtradeType=SELL يعيد عروض شراء المعلنين = سعر بيع المستخدم؛ ويُحفظ رمز
  الاتجاه نفسه في كل لقطة ليمكن التحقق من الاتجاه من الأرشيف.
- فلتر مبلغ transAmount=15000 ليرة جديدة (نحو 102 USDT بوسيط شراء لقطة
  2026-12-25) كما تطبّقه واجهة المنصة غير الموثّقة؛ بدونه تتصدّر عروض
  بحدود صغيرة جداً أو ضخمة جداً تشوّه الوسيط. لا فلتر إضافي على نوع
  المعلن أو سجلّ إتمامه.
- الرقم الرئيسي لكل اتجاه: وسيط أفضل 10 عروض مفلترة (أرخص شراءً للمستخدم،
  أعلى بيعاً للمستخدم). يُنشر معه دائماً وسيط كل المفلترة والربيعان والعدد
  قبل الفلتر وبعده وأدنى/أعلى مفلتر وأفضل سعر موسوماً وعدّادات الدفع
  ووسيط أسعار كل طريقة دفع.
- العلاوة لكل اتجاه على حدة مقابل متوسط آخر نشرة رسمية بتاريخ اللقطة
  (UTC) أو قبله من جدول data/official_bulletins.json، تُحسب من الوسيط
  غير المقرَّب ثم تُقرَّب نصف-لأعلى. نشرة مستقبلية لا تُستعمل أبداً،
  وإن لم توجد نشرة سابقة فلا علاوة (غياب لا صفر). تاريخ المقام وقيمته
  يُحفظان بجانب العلاوة في كل لقطة وصف سلسلة.
- فحص الوحدة: المنصة تسمي العملة SYP، ونعامل الأسعار كليرة جديدة لأن
  مستواها يطابق الوحدة الجديدة؛ سعر خارج 50-500 يُرفض ويُعدّ، ولا يُقسم
  على 100 أبداً.
- حدّ الثقة: n>=20 ثقة عادية، 10<=n<20 عيّنة صغيرة موسومة، n<10 لا رقم
  رئيسياً. لا مجال ثقة إحصائي محسوب.
- سقف تصفح: 5 صفحات × 20 = 100 عرض مفلتر لكل جهة؛ بلوغه يُوسم في اللقطة
  (page_cap_reached) ولا تُقدَّم العيّنة كاملة.
- الطابع الزمني لحظة بدء الرصد؛ الجهتان تُسحبان تباعاً بعدها، ويُحفظ وقت
  إتمام السحب منفصلاً.
"""
import csv
import json
import os
import statistics
import sys
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal

# 1.1 (2027-01-02): مقام مؤرخ بقاعدة آخر نشرة ≤ تاريخ اللقطة، بعد اكتشاف
# نشرة 2026-12-27 بوسطي 138.00 بدل 134.50؛ تصحيح اللقطات المتأثرة مؤرخ
# ومعلن ويحفظ القيم الأصلية، لا إعادة كتابة صامتة.
METHODOLOGY_VERSION = "1.1"
ENDPOINT = "https://www.binance.com/bapi/c2c/v2/friendly/c2c/adv/search"
TRANS_AMOUNT_SYP = "15000"  # ليرة جديدة
BEST_N = 10
UNIT_MIN, UNIT_MAX = 50.0, 500.0  # مجال معقول لليرة الجديدة؛ خارجه رفض لا تحويل
MIN_N_HEADLINE = 10
MIN_N_FULL_CONFIDENCE = 20
ROWS_PER_PAGE = 20
MAX_PAGES = 5
TIMEOUT_S = 20

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
SERIES_CSV = os.path.join(DATA_DIR, "series.csv")
LATEST_JSON = os.path.join(DATA_DIR, "latest.json")
BULLETINS_JSON = os.path.join(DATA_DIR, "official_bulletins.json")


# ---------- المقام المؤرخ: جدول النشرات الرسمية ----------
# لا مقام ثابتاً في الكود بعد اليوم: نشرة 2026-12-27 (وسطي 138.00، شراء
# 137.50 / مبيع 138.50، ثابتة حتى 2026-12-30 ولا نشرات 24-26 كانون الأول،
# كما فُحص أرشيف cb.gov.sy في 2027-01-02) جعلت كل علاوة بعدها على مقام
# 134.50 (نشرة 2026-12-23) مبالغاً فيها. القاعدة من الجذر: مقام كل لقطة
# هو آخر نشرة بتاريخ اللقطة (تاريخ UTC من طابعها) أو قبله؛ نشرة مستقبلية
# لا تُستعمل أبداً، وإن لم توجد نشرة سابقة فلا علاوة أصلاً (غياب لا صفر).
# تاريخ النشرة تاريخ يوم؛ وقت نشرها داخل اليوم غير موثق عندنا، فيُقال ذلك
# بجانب الرقم ولا يُدّعى أن نشرة اليوم نفسه سبقت ساعة الرصد.
# تُضاف نشرة إلى الجدول يدوياً بعد تحقق موثق فقط، لا كشط آلياً.

def _validate_bulletin(b):
    """وسطي النشرة يجب أن يكون (شراء المصرف + مبيع المصرف) / 2 تماماً؛
    نشرة لا تحقق ذلك تُرفض عند التحميل بدل أن تصير مقاماً صامتاً خاطئاً."""
    buy, sell, mid = (b["buy_syp_per_usd"], b["sell_syp_per_usd"],
                      b["mid_syp_per_usd"])
    if abs(mid - (buy + sell) / 2) > 1e-9:
        raise ValueError(
            f"نشرة {b.get('bulletin_date')}: الوسطي {mid} لا يساوي "
            f"(الشراء {buy} + المبيع {sell}) / 2 = {(buy + sell) / 2}")
    datetime.strptime(b["bulletin_date"], "%Y-%m-%d")
    return b


def load_bulletins(path=None):
    """يحمّل جدول النشرات مرتباً بالتاريخ، ويرفض التكرار والوسطي الخاطئ."""
    with open(path or BULLETINS_JSON, encoding="utf-8") as f:
        bulletins = json.load(f)["bulletins"]
    bulletins = sorted((_validate_bulletin(dict(b)) for b in bulletins),
                       key=lambda b: b["bulletin_date"])
    dates = [b["bulletin_date"] for b in bulletins]
    if len(set(dates)) != len(dates):
        raise ValueError(f"تواريخ نشرات مكررة في الجدول: {dates}")
    return bulletins


OFFICIAL_BULLETINS = load_bulletins()

# توافق خلفي فقط (اختبارات/قراء قدامى): أحدث نشرة في الجدول. ممنوع استعماله
# مقاماً للقطة؛ المقام يأتي حصراً من official_for_snapshot بتاريخ اللقطة.
OFFICIAL = OFFICIAL_BULLETINS[-1]


def official_for_snapshot(timestamp_utc, bulletins=None):
    """آخر نشرة بتاريخ اللقطة (UTC) أو قبله، أو None إن لا نشرة سابقة.

    نشرة مستقبلية لا تُستعمل مهما قربت: لقطة 2026-12-26 مقامها نشرة
    2026-12-23 (134.50) لا نشرة الغد، ولقطة قبل أول نشرة في الجدول
    لا علاوة لها. يعيد نسخة حتى لا يعدّل مستدعٍ الجدول المشترك."""
    day = str(timestamp_utc)[:10]
    datetime.strptime(day, "%Y-%m-%d")  # تاريخ فاسد يفشل بصوت، لا مقاماً خاطئاً
    eligible = [b for b in (bulletins if bulletins is not None
                            else OFFICIAL_BULLETINS)
                if b["bulletin_date"] <= day]
    if not eligible:
        return None
    chosen = dict(eligible[-1])
    chosen["secondary_sources"] = list(chosen.get("secondary_sources") or [])
    return chosen


SERIES_FIELDS = [
    "timestamp_utc", "status", "methodology_version", "trans_amount_syp",
    "official_mid_syp", "official_bulletin_date",
    "user_buy_n_filtered", "user_buy_n_unfiltered_total",
    "user_buy_median_best10_syp", "user_buy_median_all_syp",
    "user_buy_q1_syp", "user_buy_q3_syp", "user_buy_best_syp",
    "user_buy_premium_pct", "user_buy_rejected_unit",
    "user_buy_page_cap_reached",
    "user_sell_n_filtered", "user_sell_n_unfiltered_total",
    "user_sell_median_best10_syp", "user_sell_median_all_syp",
    "user_sell_q1_syp", "user_sell_q3_syp", "user_sell_best_syp",
    "user_sell_premium_pct", "user_sell_rejected_unit",
    "user_sell_page_cap_reached",
    "spread_pct_of_sell_median",
    # تصحيح مقام مؤرخ معلن: القيم الأصلية قبل التصحيح تبقى في الصف نفسه،
    # فارغة في الصفوف التي لم تُصحح فلا يُدّعى تصحيح لم يحدث
    "user_buy_premium_pct_original", "user_sell_premium_pct_original",
    "premium_correction_date", "premium_correction_note",
    "error",
]


# ---------- حسابات نقية (تُختبر بلا شبكة) ----------

def round_half_up(value, dec=2):
    """تقريب نصف-لأعلى معلن، لا تقريب بايثون المصرفي الصامت.
    لقطة 2026-12-25 الأولى خُزّنت قبل اعتماد هذه الاتفاقية؛ لا تُعاد كتابتها."""
    if value is None:
        return None
    quantum = Decimal(1).scaleb(-dec)
    return float(Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP))


def median(values):
    return statistics.median(values) if values else None


def percentile(sorted_values, q):
    """مئوي باستيفاء خطي؛ q بين 0 و1. يعيد None لعيّنة فارغة."""
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    pos = q * (len(sorted_values) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    frac = pos - lo
    return sorted_values[lo] * (1 - frac) + sorted_values[hi] * frac


def premium_pct(price_syp, official_mid_syp):
    """العلاوة % = (سعر USDT المعلن − الرسمي المرجعي) ÷ الرسمي × 100."""
    if price_syp is None or not official_mid_syp:
        return None
    return (price_syp - official_mid_syp) / official_mid_syp * 100.0


def spread_pct(user_buy_median, user_sell_median):
    """الفارق % ومقامه وسيط بيع المستخدم، مسمّى صراحة."""
    if user_buy_median is None or not user_sell_median:
        return None
    return (user_buy_median - user_sell_median) / user_sell_median * 100.0


def unit_guard(prices):
    """يقبل فقط أسعار الليرة الجديدة ضمن المجال المعقول.

    ما خارجه (مثل 14500 ليرة قديمة أو 1.45) يُرفض ويُعدّ.
    لا قسمة على 100 ولا أي تحويل صامت: القسمة تخفي كسر وحدة حقيقياً.
    يعيد (المقبولة مرتبة، عدد المرفوضة).
    """
    accepted, rejected = [], 0
    for p in prices:
        if p is not None and UNIT_MIN <= p <= UNIT_MAX:
            accepted.append(float(p))
        else:
            rejected += 1
    return sorted(accepted), rejected


def best_prices(sorted_prices, direction, n=BEST_N):
    """أفضل n أسعاراً للمستخدم: الأرخص شراءً، الأعلى بيعاً."""
    if direction == "user_buy":
        return sorted_prices[:n]
    if direction == "user_sell":
        return sorted_prices[-n:] if sorted_prices else []
    raise ValueError(f"اتجاه مجهول: {direction}")


def confidence_label(n_filtered):
    if n_filtered < MIN_N_HEADLINE:
        return "insufficient"
    if n_filtered < MIN_N_FULL_CONFIDENCE:
        return "low"
    return "normal"


TRADE_TYPE_BY_DIRECTION = {"user_buy": "BUY", "user_sell": "SELL"}


def summarize_side(prices_raw, payment_counts, direction, official_mid,
                   offer_rows=None):
    """يلخص جهة واحدة. لا أسماء معلنين ولا أرقام إعلانات؛ قائمة أسعار
    العروض المفلترة مرتبةً تبقى لرسم التوزيع وإعادة حساب الوسائط.
    offer_rows اختيارياً: [(سعر، [طرق دفع])] لحساب وسيط كل طريقة دفع
    من العروض المقبولة وحدها."""
    accepted, rejected = unit_guard(prices_raw)
    n = len(accepted)
    best = best_prices(accepted, direction)
    med_best = median(best)
    med_all = median(accepted)
    conf = confidence_label(n)
    headline_ok = conf != "insufficient"
    counts = payment_counts
    method_medians = {}
    if offer_rows is not None:
        by_method = defaultdict(list)
        for price, methods in offer_rows:
            if price is None or not (UNIT_MIN <= price <= UNIT_MAX):
                continue
            for name in methods:
                by_method[name].append(float(price))
        counts = Counter({name: len(vals) for name, vals in by_method.items()})
        method_medians = {name: round_half_up(median(sorted(vals)))
                          for name, vals in sorted(by_method.items())}
    return {
        "direction": direction,
        "binance_trade_type": TRADE_TYPE_BY_DIRECTION[direction],
        "n_filtered": n,
        "rejected_unit_count": rejected,
        "confidence": conf,
        "median_best10_syp": round_half_up(med_best) if (med_best is not None and headline_ok) else None,
        "median_all_filtered_syp": round_half_up(med_all) if med_all is not None else None,
        "q1_syp": round_half_up(percentile(accepted, 0.25)) if accepted else None,
        "q3_syp": round_half_up(percentile(accepted, 0.75)) if accepted else None,
        "min_filtered_syp": accepted[0] if accepted else None,
        "max_filtered_syp": accepted[-1] if accepted else None,
        "best_price_syp_labelled": (accepted[0] if direction == "user_buy" else accepted[-1]) if accepted else None,
        # لا نشرة سابقة لتاريخ اللقطة (official_mid=None) = لا علاوة:
        # غياب صريح None، لا صفر ولا مقام مستقبلي مستعار
        "premium_pct": round_half_up(premium_pct(med_best, official_mid), 4) if (med_best is not None and headline_ok and official_mid) else None,
        "premium_median_all_pct": round_half_up(premium_pct(med_all, official_mid), 4) if (med_all is not None and official_mid) else None,
        "payment_method_offer_counts": dict(counts.most_common()),
        "payment_method_median_syp": method_medians,
        "filtered_prices_syp_sorted": accepted,
        # غير مقرَّب، لحساب الفارق بين الجهتين؛ يُحذف قبل الحفظ
        "_median_best10_unrounded": med_best if headline_ok else None,
    }


def build_gap_snapshot(timestamp_utc, error):
    """لقطة فجوة صريحة: لا أرقام، لا صفر، لا رقم قديم متنكر."""
    return {
        "timestamp_utc": timestamp_utc,
        "timestamp_semantics": "fetch_start_utc; sides fetched sequentially after it",
        "fetch_completed_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": "gap",
        "methodology_version": METHODOLOGY_VERSION,
        "platform": "Binance P2P",
        "asset": "USDT",
        "fiat": "SYP (تُعامل كليرة جديدة استنتاجاً من مستوى السعر)",
        "trans_amount_syp": int(TRANS_AMOUNT_SYP),
        # مقام بتاريخ اللقطة حتى في الفجوة، أو None إن لا نشرة سابقة
        "official": official_for_snapshot(timestamp_utc),
        "user_buy": None,
        "user_sell": None,
        "spread_pct_of_sell_median": None,
        "error": error,
    }


# ---------- السحب (شبكة) ----------

def _post_search(trade_type, trans_amount, page):
    payload = {
        "asset": "USDT", "fiat": "SYP", "merchantCheck": False,
        "page": page, "payTypes": [], "publisherType": None,
        "rows": ROWS_PER_PAGE, "tradeType": trade_type,
        "transAmount": trans_amount,
    }
    req = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (compatible; Syrian-USDT-Premium-Indicator/1.0; research only)",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    if not body.get("success", True) or body.get("data") is None:
        raise RuntimeError(f"Binance رد بلا بيانات (code={body.get('code')})")
    return body


def parse_offer_rows(body):
    """يستخرج (السعر، طرق الدفع) فقط؛ يرمي كل ما عداهما في الذاكرة."""
    rows = []
    for item in body.get("data") or []:
        adv = item.get("adv") or {}
        try:
            price = float(adv.get("price"))
        except (TypeError, ValueError):
            price = None
        methods = []
        for tm in adv.get("tradeMethods") or []:
            name = tm.get("identifier") or tm.get("tradeMethodName")
            if name:
                methods.append(str(name))
        rows.append((price, methods))
    return rows


def parse_offers(body):
    prices, methods = [], Counter()
    for price, names in parse_offer_rows(body):
        prices.append(price)
        methods.update(names)
    return prices, methods


def fetch_side(trade_type):
    """يجلب العروض المفلترة بمبلغ 15000 حتى سقف التصفح المعلن
    (5 صفحات × 20)، وعدد غير المفلترة. بلوغ السقف يُوسم لا يُخفى."""
    prices, methods, rows, total_filtered = [], Counter(), [], None
    for page in range(1, MAX_PAGES + 1):
        body = _post_search(trade_type, TRANS_AMOUNT_SYP, page)
        total_filtered = body.get("total")
        page_rows = parse_offer_rows(body)
        rows.extend(page_rows)
        for price, names in page_rows:
            prices.append(price)
            methods.update(names)
        if not page_rows or (total_filtered is not None and len(prices) >= total_filtered):
            break
    page_cap_reached = bool(total_filtered is not None and total_filtered > len(prices))
    unfiltered_total = None
    try:
        unfiltered_total = _post_search(trade_type, "", 1).get("total")
    except Exception:
        unfiltered_total = None  # معلومة قمع تصفية؛ غيابها لا يبطل اللقطة
    return prices, methods, total_filtered, unfiltered_total, rows, page_cap_reached


def fetch_snapshot(now=None):
    ts = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        (buy_prices, buy_methods, buy_total, buy_unfiltered,
         buy_rows, buy_cap) = fetch_side("BUY")
        (sell_prices, sell_methods, sell_total, sell_unfiltered,
         sell_rows, sell_cap) = fetch_side("SELL")
    except Exception as exc:  # فشل صريح، لا رقم مخترع
        return build_gap_snapshot(ts, f"{type(exc).__name__}: {exc}")
    # المقام من تاريخ اللقطة لا من أحدث نشرة معروفة اليوم: آخر نشرة
    # بتاريخ الرصد (UTC) أو قبله، وإن لا نشرة سابقة فلا علاوة
    official = official_for_snapshot(ts)
    official_mid = official["mid_syp_per_usd"] if official else None
    user_buy = summarize_side(buy_prices, buy_methods, "user_buy", official_mid,
                              offer_rows=buy_rows)
    user_sell = summarize_side(sell_prices, sell_methods, "user_sell", official_mid,
                               offer_rows=sell_rows)
    user_buy["n_matching_total_reported"] = buy_total
    user_buy["n_unfiltered_total"] = buy_unfiltered
    user_buy["page_cap_reached"] = buy_cap
    user_sell["n_matching_total_reported"] = sell_total
    user_sell["n_unfiltered_total"] = sell_unfiltered
    user_sell["page_cap_reached"] = sell_cap
    buy_med_unrounded = user_buy.pop("_median_best10_unrounded")
    sell_med_unrounded = user_sell.pop("_median_best10_unrounded")
    if user_buy["confidence"] == "insufficient" or user_sell["confidence"] == "insufficient":
        status = "insufficient_sample"
    elif "low" in (user_buy["confidence"], user_sell["confidence"]):
        status = "low_confidence"
    else:
        status = "ok"
    return {
        "timestamp_utc": ts,
        "timestamp_semantics": "fetch_start_utc; sides fetched sequentially after it",
        "fetch_completed_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": status,
        "methodology_version": METHODOLOGY_VERSION,
        "platform": "Binance P2P",
        "asset": "USDT",
        "fiat": "SYP (تُعامل كليرة جديدة استنتاجاً من مستوى السعر)",
        "trans_amount_syp": int(TRANS_AMOUNT_SYP),
        "endpoint": ENDPOINT,
        "official": official,
        "official_status": ("last_bulletin_on_or_before_snapshot_date"
                            if official else
                            "no_bulletin_on_or_before_snapshot_date_no_premium"),
        "user_buy": user_buy,
        "user_sell": user_sell,
        # الفارق من الوسيطين غير المقرَّبين، كالعلاوة تماماً
        "spread_pct_of_sell_median": (
            round_half_up(spread_pct(buy_med_unrounded, sell_med_unrounded), 4)
            if buy_med_unrounded is not None and sell_med_unrounded is not None
            else None
        ),
        "error": None,
    }


# ---------- تصحيح مقام مؤرخ معلن (لا إعادة كتابة صامتة) ----------

def _side_premiums_from_stored(side, direction, official_mid):
    """علاوتا جهة من محفوظها: من قائمة الأسعار المفلترة إن وجدت (وسيط غير
    مقرَّب، إعادة حساب حرفية)، وإلا من الوسيطين المقرَّبين المحفوظين مع
    تسمية الأساس صراحة، لأن الخام قبل الفلتر غير محفوظ أصلاً."""
    prices = side.get("filtered_prices_syp_sorted") or []
    if prices:
        med_best = median(best_prices(sorted(prices), direction))
        med_all = median(sorted(prices))
        basis = "filtered_prices_syp_sorted"
    else:
        med_best = side.get("median_best10_syp")
        med_all = side.get("median_all_filtered_syp")
        basis = "stored_rounded_medians_raw_prices_not_stored"
    headline_ok = side.get("confidence") != "insufficient" and med_best is not None
    return {
        "premium_pct": (round_half_up(premium_pct(med_best, official_mid), 4)
                        if headline_ok and official_mid else None),
        "premium_median_all_pct": (
            round_half_up(premium_pct(med_all, official_mid), 4)
            if med_all is not None and official_mid else None),
    }, basis


def correct_snapshot_denominator(snap, correction_date="2027-01-02",
                                 bulletins=None):
    """يصحح مقام لقطة محفوظة بقاعدة آخر نشرة ≤ تاريخها، بتصحيح مؤرخ معلن.

    يعيد (اللقطة، هل تغيّرت). إن كان مقامها صحيحاً أصلاً لا يلمسها، فإعادة
    التشغيل لا تكرر التصحيح ولا تطمس الأصل. عند التصحيح تُحفظ النشرة
    الأصلية والعلاوات الأصلية داخل snap["correction"]، وتُعاد العلاوات من
    الأسعار المفلترة المحفوظة إن وجدت وإلا من الوسيطين المقرَّبين موسوماً.
    لقطة لا نشرة سابقة لتاريخها تصير بلا علاوة، والأصلية محفوظة في التصحيح."""
    import copy
    snap = copy.deepcopy(snap)
    correct = official_for_snapshot(snap["timestamp_utc"], bulletins)
    stored = snap.get("official")
    same = (stored is None and correct is None) or (
        stored and correct
        and stored.get("bulletin_date") == correct["bulletin_date"]
        and stored.get("mid_syp_per_usd") == correct["mid_syp_per_usd"])
    if same:
        return snap, False
    official_mid = correct["mid_syp_per_usd"] if correct else None
    original_premiums, bases = {}, {}
    for key in ("user_buy", "user_sell"):
        side = snap.get(key)
        if not side:
            continue
        original_premiums[key] = {
            "premium_pct": side.get("premium_pct"),
            "premium_median_all_pct": side.get("premium_median_all_pct"),
        }
        recomputed, bases[key] = _side_premiums_from_stored(
            side, key, official_mid)
        side.update(recomputed)
    basis = ("filtered_prices_syp_sorted"
             if bases and all(b == "filtered_prices_syp_sorted"
                              for b in bases.values())
             else "stored_rounded_medians_raw_prices_not_stored")
    snap["correction"] = {
        "correction_date": correction_date,
        "reason": ("المقام الأصلي لم يكن آخر نشرة بتاريخ اللقطة أو قبله؛ "
                   "أُعيد الحساب بقاعدة المقام المؤرخ (منهجية 1.1)"),
        "original_official": stored,
        "corrected_official": correct,
        "original_premiums": original_premiums,
        "recomputation_basis": basis,
        "series_note": (
            f"denominator_correction_{correction_date}: "
            f"bulletin {(stored or {}).get('bulletin_date')} "
            f"mid {(stored or {}).get('mid_syp_per_usd')} -> "
            f"bulletin {(correct or {}).get('bulletin_date')} "
            f"mid {(correct or {}).get('mid_syp_per_usd')}; "
            f"basis={basis}; original premiums preserved"),
    }
    snap["official"] = correct
    snap["official_status"] = ("last_bulletin_on_or_before_snapshot_date"
                               if correct else
                               "no_bulletin_on_or_before_snapshot_date_no_premium")
    return snap, True


# ---------- الحفظ ----------

def series_row(snap):
    def side(prefix, s):
        if not s:
            return {f"{prefix}_{k}": "" for k in (
                "n_filtered", "n_unfiltered_total", "median_best10_syp",
                "median_all_syp", "q1_syp", "q3_syp", "best_syp",
                "premium_pct", "rejected_unit", "page_cap_reached")}
        return {
            f"{prefix}_n_filtered": s["n_filtered"],
            f"{prefix}_n_unfiltered_total": s.get("n_unfiltered_total") or "",
            f"{prefix}_median_best10_syp": s["median_best10_syp"] if s["median_best10_syp"] is not None else "",
            f"{prefix}_median_all_syp": s["median_all_filtered_syp"] if s["median_all_filtered_syp"] is not None else "",
            f"{prefix}_q1_syp": s["q1_syp"] if s["q1_syp"] is not None else "",
            f"{prefix}_q3_syp": s["q3_syp"] if s["q3_syp"] is not None else "",
            f"{prefix}_best_syp": s["best_price_syp_labelled"] if s["best_price_syp_labelled"] is not None else "",
            f"{prefix}_premium_pct": s["premium_pct"] if s["premium_pct"] is not None else "",
            f"{prefix}_rejected_unit": s["rejected_unit_count"],
            # 1 = بلغت سقف التصفح فالعيّنة مقصوصة، 0 = لم تبلغه،
            # فارغ = لقطة قديمة لا تحفظ الوسم فلا ندّعي معرفته
            f"{prefix}_page_cap_reached": (
                "" if s.get("page_cap_reached") is None
                else "1" if s["page_cap_reached"] else "0"),
        }
    official = snap.get("official")
    correction = snap.get("correction") or {}
    originals = correction.get("original_premiums") or {}
    row = {
        "timestamp_utc": snap["timestamp_utc"],
        "status": snap["status"],
        "methodology_version": snap["methodology_version"],
        "trans_amount_syp": snap["trans_amount_syp"],
        # قيمة المقام وتاريخ نشرته بجانب العلاوة في كل صف؛ فارغان إن
        # لا نشرة سابقة، فغياب العلاوة مفسَّر لا صفراً متنكراً
        "official_mid_syp": official["mid_syp_per_usd"] if official else "",
        "official_bulletin_date": official["bulletin_date"] if official else "",
        "spread_pct_of_sell_median": snap["spread_pct_of_sell_median"] if snap["spread_pct_of_sell_median"] is not None else "",
        "user_buy_premium_pct_original": (
            originals.get("user_buy", {}).get("premium_pct")
            if originals.get("user_buy", {}).get("premium_pct") is not None else ""),
        "user_sell_premium_pct_original": (
            originals.get("user_sell", {}).get("premium_pct")
            if originals.get("user_sell", {}).get("premium_pct") is not None else ""),
        "premium_correction_date": correction.get("correction_date") or "",
        "premium_correction_note": correction.get("series_note") or "",
        "error": snap.get("error") or "",
    }
    row.update(side("user_buy", snap.get("user_buy")))
    row.update(side("user_sell", snap.get("user_sell")))
    return row


def _migrate_series_header():
    """إن كان ترويسة series.csv أقدم من SERIES_FIELDS (كإضافة حقلي سقف
    التصفح)، تُعاد كتابة الملف بالترويسة الجديدة مع حفظ الصفوف كما هي
    وترك الحقول الجديدة فارغة فيها؛ وإلا انزاح الإلحاق عن أعمدته."""
    if not os.path.exists(SERIES_CSV) or os.path.getsize(SERIES_CSV) == 0:
        return
    with open(SERIES_CSV, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames == SERIES_FIELDS:
            return
        rows = list(reader)
    with open(SERIES_CSV, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=SERIES_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k) or "" for k in SERIES_FIELDS})


def save_snapshot(snap):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(LATEST_JSON, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=2)
        f.write("\n")
    _migrate_series_header()
    need_header = (not os.path.exists(SERIES_CSV)
                   or os.path.getsize(SERIES_CSV) == 0)
    with open(SERIES_CSV, "a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=SERIES_FIELDS)
        if need_header:
            writer.writeheader()
        writer.writerow(series_row(snap))


def main():
    snap = fetch_snapshot()
    save_snapshot(snap)
    print(json.dumps(snap, ensure_ascii=False, indent=2))
    if snap["status"] == "gap":
        print("فجوة موثقة: فشل السحب، لا رقم منشور.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
