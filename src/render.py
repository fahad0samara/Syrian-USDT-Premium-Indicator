#!/usr/bin/env python3
"""يبني index.html من data/latest.json وdata/series.csv وملف التاريخ الرجعي.

صفحة عربية RTL واحدة بلا تابات وبلا جافاسكربت: الرسوم SVG مولّدة من
البيانات الفعلية (نسخة سطح مكتب ونسخة موبايل أضيق بخط مقروء)، والفجوات
تقطع الخط، وحالة الفشل تُعرض كفجوة لا كرقم قديم. لقطاتنا تُرسم نقاطاً
غير موصولة حتى تكتمل عتبة الأسابيع (21 يوماً و12 لقطة منشورة، وهي عتبة
اختفاء تنبيه أول الطريق نفسها)، فلا يوحي الرسم باتجاه يناقض التنبيه.
"""
import csv
import html
from decimal import Decimal, ROUND_HALF_UP
import json
import math
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MONTHS = ["كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران",
          "تموز", "آب", "أيلول", "تشرين الأول", "تشرين الثاني", "كانون الأول"]
BUY_COLOR = "#2563EB"   # شراء المستخدم في كل الصفحة
SELL_COLOR = "#C2410C"  # بيع المستخدم في كل الصفحة


def fmt(x, dec=2):
    if x is None or x == "":
        return "—"
    q = Decimal(1).scaleb(-dec)
    return f"{Decimal(str(x)).quantize(q, rounding=ROUND_HALF_UP):,.{dec}f}"


def fmt_pct(x, dec=1):
    if x is None or x == "":
        return "—"
    q = Decimal(1).scaleb(-dec)
    v = Decimal(str(x)).quantize(q, rounding=ROUND_HALF_UP)
    return f'<bdi dir="ltr">{v:+.{dec}f}%</bdi>'


def ar_date(iso_date):
    d = datetime.strptime(iso_date, "%Y-%m-%d")
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def ar_date_short(d):
    return f"{d.day} {MONTHS[d.month - 1]}"


def beirut_dt(ts):
    dt = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return dt, dt.astimezone(ZoneInfo("Asia/Beirut"))


def ar_datetime_utc(ts, with_utc=True):
    dt, beirut = beirut_dt(ts)
    base = (f"{beirut.day} {MONTHS[beirut.month - 1]} {beirut.year}، "
            f"الساعة {beirut:%H:%M} بتوقيت بيروت")
    if with_utc:
        base += f" ({dt:%H:%M} بتوقيت غرينتش UTC)"
    return base


def bulletin_age_text(age_days):
    return {0: "بتاريخ يوم الرصد نفسه", 1: "قبل الرصد بيوم واحد",
            2: "قبل الرصد بيومين"}.get(age_days, f"قبل الرصد بـ{age_days} أيام")


def _cap_reached(side):
    """بلوغ سقف التصفح: وسم صريح، أو لقطة قديمة بلا وسم أبلغت المنصة فيها
    عن أكثر من 100 عرض مفلتر فلا بد أنها قُصّت عند السقف."""
    if not side:
        return False
    if side.get("page_cap_reached") in (True, 1, "1", "true", "True"):
        return True
    total = side.get("n_matching_total_reported")
    return "page_cap_reached" not in side and total is not None and total > 100


def capped_side_labels(snap):
    return [label for key, label in (("user_buy", "شراء المستخدم"),
                                     ("user_sell", "بيع المستخدم"))
            if _cap_reached(snap.get(key))]


def page_cap_note(snap):
    """تحذير ظاهر عند بلوغ أي جهة سقف التصفح؛ لا تُقدَّم اللقطة كاملة."""
    capped = []
    for key, label in (("user_buy", "شراء المستخدم"), ("user_sell", "بيع المستخدم")):
        side = snap.get(key)
        if _cap_reached(side):
            total = side.get("n_matching_total_reported")
            total_txt = (f" من أصل {total} عرضاً مفلتراً أبلغت عنه المنصة"
                         if total else "")
            capped.append(f"جهة {label} ({side.get('n_filtered', '—')} عرضاً "
                          f"مفلتراً في اللقطة{total_txt})")
    if not capped:
        return ""
    verb = "بلغتا" if len(capped) == 2 else "بلغت"
    return (f'<p class="warn">عيّنة مقصوصة بسقف التصفح: {" و".join(capped)} {verb} '
            f'سقفنا (100 عرض مفلتر للجهة)؛ لا تُقدَّم هذه اللقطة كاملة، ووسيط كل '
            f'العروض والربيعان والتوزيع تخص العروض المجلوبة فقط.</p>')


def trade_type_note(snap):
    """ملاحظة غياب رمز الاتجاه تُطبع فقط إن غاب فعلاً من اللقطة المعروضة،
    وبتاريخها هي؛ لقطة تحفظ الرمز لا تحمل ادعاءً عن غيابه."""
    sides = [snap.get("user_buy"), snap.get("user_sell")]
    if not all(sides):
        return ""
    if all(side.get("binance_trade_type") for side in sides):
        return ""
    return (f"لقطة {ar_date(snap['timestamp_utc'][:10])} المعروضة لا تحفظ رمز "
            f"اتجاه الطلب عند المنصة، فاتجاه الجهتين فيها موثّق بتعريف الكود "
            f"ومتسق مع ترتيب الأسعار.")


def quote_parenthetical(buy, status, when_short):
    """قوس قالب الاقتباس بمرجع صريح لعدد شام كاش: من المفلترة لا من أفضل 10."""
    head = f"أفضل 10 من {buy['n_filtered']} عرضاً مفلتراً"
    if buy.get("n_unfiltered_total"):
        head += f" من أصل {buy['n_unfiltered_total']} قبل الفلتر"
    rest = []
    sham = buy["payment_method_offer_counts"].get("ShamCash", 0)
    if sham:
        rest.append(f"من الـ{buy['n_filtered']} المفلترة {sham} تقبل شام كاش")
    if status == "low_confidence":
        rest.append("عيّنة صغيرة دون حدّ الثقة العادية")
    rest.append(f"بدأ رصدها {when_short}")
    separator = "؛ " if sham else "، "
    return head + separator + "، ".join(rest)


# قبل أن تمتد السلسلة ثلاثة أسابيع على الأقل، أي كلام عن اتجاه سابق لأوانه.
# عتبة واحدة تحكم تنبيه أول الطريق ووصل نقاط الرسم بخط معاً، فلا يختفي
# أحدهما قبل الآخر ويتناقضا.
EARLY_SERIES_MIN_SPAN_DAYS = 21
EARLY_SERIES_MIN_POINTS = 12


def series_mature(n_points, span_days):
    """اكتمال الأسابيع: 21 يوماً على الأقل و12 لقطة منشورة على الأقل."""
    return (n_points >= EARLY_SERIES_MIN_POINTS
            and span_days >= EARLY_SERIES_MIN_SPAN_DAYS)


def snapshots_count_text(n_points):
    if n_points == 1:
        return "لقطة واحدة"
    if n_points == 2:
        return "لقطتان"
    if n_points <= 10:
        return f"{n_points} لقطات"
    return f"{n_points} لقطة"


def early_series_banner(n_points, first_date, span_days):
    """تنبيه فوق الصفحة ما دامت اللقطات قليلة: العدد والتاريخ من البيانات
    نفسها، ويختفي وحده عند اكتمال عتبة الأسابيع، فلا يبقى ادعاء أن الوقت
    ما زال مبكراً معلّقاً بعد أن يبطل صحيحاً. لهجته فصحى الصفحة نفسها."""
    if series_mature(n_points, span_days):
        return ""
    if n_points == 0:
        body = ("ما زلنا في أول الطريق: ليست لدينا أي لقطة منشورة بعد، "
                "ونحتاج أسابيع من التجميع قبل أي حديث عن اتجاه.")
    else:
        body = (f"ما زلنا في أول الطريق: لدينا {snapshots_count_text(n_points)} فقط "
                f"منذ {first_date}. هذا لا يكفي لقراءة اتجاه، لا صعوداً ولا هبوطاً، "
                f"ونحتاج أسابيع من التجميع قبل أن يصبح للحركة معنى. كل لقطة وصف "
                f"للحظتها، والعروض فيها معلنة لا صفقات منفّذة.")
    return f'<p class="warn early-banner">{body}</p>'


def payment_total_note(total, n_filtered):
    """شرح مجموع عدّادات طرق الدفع بما ينطبق فعلاً: لا ندّعي أنه أكبر
    من عدد العروض إلا إذا كان أكبر؛ عند التساوي نقول إنه يساويه."""
    if total > n_filtered:
        return (f"المجموع {total} أكبر من {n_filtered} "
                "لأن العرض الواحد قد يقبل أكثر من طريقة.")
    if total < n_filtered:
        return (f"المجموع {total} أصغر من {n_filtered} "
                "لأن بعض العروض بلا طريقة دفع مسجلة.")
    return f"المجموع {total} يساوي عدد العروض المفلترة في هذه الجهة."


# تعريف «أفضل 10» حيث يظهر الرقم الرئيسي وفي جدول المنهجية، بصياغة واحدة.
BEST10_DEFINITION = (
    "«أفضل 10» تعني أرخص 10 عروض مفلترة لشراء المستخدم، وأعلى 10 عروض "
    "مفلترة لبيع المستخدم؛ والوسيط متوسط العرضين الخامس والسادس بعد ترتيب "
    "العشرة، فهو ليس عرضاً قائماً بذاته ولا منتصف كل العروض المفلترة.")

_SECONDARY_SOURCE_NAMES = (("sp-today.com", "SP Today"),
                           ("economics360.net", "الاقتصاد 360"))


def secondary_sources_html(off):
    """روابط المصدرين الثانويين من بيانات اللقطة نفسها، بأسمائهما، حتى
    يطابق ادعاء الصفحة روابطَ يفتحها القارئ فعلاً لا إحالة إلى المنهجية."""
    links = []
    for url in off.get("secondary_sources") or []:
        name = next((label for domain, label in _SECONDARY_SOURCE_NAMES
                     if domain in url), url)
        links.append(f'<a href="{html.escape(url, quote=True)}">'
                     f'{html.escape(name)}</a>')
    return " و".join(links)


def official_secondary_note(off):
    """صياغة صادقة واحدة لمصدر الرقم الرسمي، في الشريط وقسم المنهجية:
    منقول عن مصدرين ثانويين إن وجدا لهذه النشرة، لا مؤكد منهما،
    واستقلالهما غير مثبت؛ ونشرة بلا مصدر ثانوي عندنا يُقال ذلك عنها
    صراحة بدل استعارة مصدري نشرة أخرى."""
    if not off:
        return ""
    links = secondary_sources_html(off)
    if not links:
        return (f"لا مصدر ثانوي منقول عندنا لهذه النشرة؛ الرقم من أرشيف "
                f"نشرات المصرف كما فُحص في {ar_date(off['verified_on'])}")
    return (f"الرقم نفسه منقول أيضاً عن مصدرين ثانويين ({links})، واستقلالهما "
            f"غير مثبت، فاتفاقهما ليس تأكيداً مستقلاً")


def premium_with_count(premium_pct, n_filtered, css_class, official=None):
    """العلاوة الكبيرة وجنبها مباشرة عدد العروض اللي طلعت منها وقيمة
    مقامها وتاريخ نشرته، حتى ما ينقرأ الرقم بلا حجم عيّنته ولا مقامه."""
    denominator = ""
    if official:
        denominator = (f'<p class="offers-count">مقامها الرسمي '
                       f'{fmt(official["mid_syp_per_usd"])}، نشرة '
                       f'{ar_date(official["bulletin_date"])}</p>')
    return (f'<div class="premium-row">'
            f'<p class="{css_class}" dir="ltr">{fmt_pct(premium_pct)}</p>'
            f'<p class="offers-count">أفضل 10 من {n_filtered} عرضاً مفلتراً</p>'
            f'{denominator}'
            f'</div>')


def correction_note(snap, series):
    """إعلان تصحيح مقام مؤرخ إن وجد في اللقطة أو السلسلة: القيم الأصلية
    والمصححة معاً في مكان الرقم، لا استبدال صامت في التاريخ."""
    correction = snap.get("correction") or {}
    corrected_rows = [r for r in series if r.get("premium_correction_date")]
    if not correction and not corrected_rows:
        return ""
    if correction:
        orig_off = correction.get("original_official") or {}
        new_off = correction.get("corrected_official") or {}
        originals = correction.get("original_premiums") or {}
        buy, sell = snap.get("user_buy") or {}, snap.get("user_sell") or {}
        return (f'<p class="warn">تصحيح معلن بتاريخ '
                f'{ar_date(correction["correction_date"])}: لقطة '
                f'{ar_date(snap["timestamp_utc"][:10])} كانت محسوبة على نشرة '
                f'{ar_date(orig_off["bulletin_date"])} '
                f'({fmt(orig_off["mid_syp_per_usd"])}) فأعطت '
                f'{fmt_pct(originals["user_buy"]["premium_pct"])} شراءً و'
                f'{fmt_pct(originals["user_sell"]["premium_pct"])} بيعاً؛ '
                f'بآخر نشرة بتاريخ اللقطة أو قبله، نشرة '
                f'{ar_date(new_off["bulletin_date"])} '
                f'({fmt(new_off["mid_syp_per_usd"])} شراء المصرف '
                f'{fmt(new_off["buy_syp_per_usd"])} / مبيعه '
                f'{fmt(new_off["sell_syp_per_usd"])})، تصبح '
                f'{fmt_pct(buy.get("premium_pct"))} و'
                f'{fmt_pct(sell.get("premium_pct"))}. القيم الأصلية محفوظة '
                f'في بيانات اللقطة والسلسلة، ولم تُكتب صامتاً. '
                f'وقت سريان نشرة اليوم نفسه داخل اليوم غير موثق عندنا، '
                f'فالمقارنة بقاعدة التاريخ لا بادعاء أنها سبقت ساعة الرصد.</p>')
    dates = sorted({r["premium_correction_date"] for r in corrected_rows})
    return (f'<p class="warn">تصحيح مقام معلن بتاريخ '
            f'{ar_date(dates[-1])} على {len(corrected_rows)} من لقطات '
            f'السلسلة؛ علاواتها الأصلية محفوظة في بيانات السلسلة.</p>')


# ---------- رسوم SVG من البيانات ----------

def svg_distribution(snap, compact=False):
    """نقاط العروض المفلترة؛ compact نسخة موبايل بعرض أضيق وخط حقيقي الحجم."""
    buy = snap["user_buy"]["filtered_prices_syp_sorted"]
    sell = snap["user_sell"]["filtered_prices_syp_sorted"]
    official = snap["official"]["mid_syp_per_usd"]
    lo = math.floor(min(min(buy + sell), official) - 2)
    hi = math.ceil(max(buy + sell) + 1)
    W = 420 if compact else 860
    H = 292 if compact else 266
    pad_r, pad_l = 14, 14

    def x(v):
        return pad_l + (v - lo) / (hi - lo) * (W - pad_l - pad_r)

    cls = "chart-mobile" if compact else "chart-desktop"
    parts = [f'<svg class="{cls}" viewBox="0 0 {W} {H}" role="img" '
             f'aria-label="توزيع أسعار العروض المفلترة لشراء المستخدم وبيعه" dir="ltr">']
    # تدريجات داخل المجال فقط: لا علامة مقصوصة خارج اللوحة
    tick = int(math.ceil(lo / 5.0) * 5)
    while tick <= hi:
        parts.append(f'<line x1="{x(tick):.1f}" y1="30" x2="{x(tick):.1f}" y2="{H-40}" stroke="#E8E6DF"/>')
        parts.append(f'<text x="{x(tick):.1f}" y="{H-18}" text-anchor="middle" class="axis">{tick}</text>')
        tick += 5
    # خط الرسمي وتسميته بجانبه لا يعبرها الخط
    parts.append(f'<line x1="{x(official):.1f}" y1="26" x2="{x(official):.1f}" y2="{H-40}" '
                 f'stroke="#76818F" stroke-width="1.6" stroke-dasharray="5 4"/>')
    parts.append(f'<text x="{x(official)+7:.1f}" y="20" text-anchor="end" class="axis-strong" '
                 f'style="fill:#5B6675">الرسمي {fmt(official)}</text>')
    rows = [("شراء المستخدم", buy, snap["user_buy"], BUY_COLOR, 92 if compact else 86),
            ("بيع المستخدم", sell, snap["user_sell"], SELL_COLOR, 204 if compact else 182)]
    for label, prices, side, color, cy in rows:
        # تسمية الصف داخل الرسم نفسه، لا مفتاح منفصل
        parts.append(f'<text x="{pad_l}" y="{cy-40}" text-anchor="end" class="row-label" '
                     f'style="fill:{color}">{label}</text>')
        seen = []
        for p in prices:
            near = sum(1 for q in seen if abs(q - p) < 0.5)
            seen.append(p)
            # إزاحة عمودية دنيا عند التطابق فقط، لا تشتت بلا معنى
            offset = ((near % 3) - 1) * 9 if near else 0
            parts.append(
                f'<circle cx="{x(p):.1f}" cy="{cy+offset}" r="5.5" fill="{color}" fill-opacity="0.72">'
                f'<title>{label}: {fmt(p)} ليرة جديدة لكل USDT</title></circle>')
        med_all = side.get("median_all_filtered_syp")
        if med_all is not None:
            parts.append(f'<line x1="{x(med_all):.1f}" y1="{cy-24}" x2="{x(med_all):.1f}" y2="{cy+24}" '
                         f'stroke="{color}" stroke-width="1.6" stroke-dasharray="3 3"/>')
        med = side.get("median_best10_syp")
        if med is not None:
            parts.append(f'<line x1="{x(med):.1f}" y1="{cy-28}" x2="{x(med):.1f}" y2="{cy+28}" '
                         f'stroke="{color}" stroke-width="2.6"/>')
            anchor = "middle"
            tx = x(med)
            if compact and tx > W - 70:
                anchor, tx = "end", W - pad_r
            parts.append(f'<text x="{tx:.1f}" y="{cy+48}" text-anchor="{anchor}" class="axis-strong" '
                         f'style="fill:{color}">وسيط أفضل 10: {fmt(med)}</text>')
    parts.append("</svg>")
    return "".join(parts)


def svg_line_chart(series_list, aria_label, compact=False, dashed=False,
                   label_last=False, connect=True):
    """series_list: [(segments, color, label)] وsegments قائمة مقاطع نقاط
    (datetime, value)؛ المقاطع المنفصلة لا تُوصل فوق الفجوات. محور الزمن
    من أول نقطة فعلية إلى آخرها فقط: لا حشو ولا تاريخ مستقبلي.
    connect=False يرسم النقاط وحدها بلا خط يوحي باتجاه قبل اكتمال الأسابيع."""
    W = 420 if compact else 860
    H = 250 if compact else 260
    pad_l, pad_r = 44, 64 if label_last else 16
    all_pts = [p for segments, _, _ in series_list for seg in segments for p in seg]
    if not all_pts:
        return "<p>لا نقاط بعد.</p>"
    t0 = min(p[0] for p in all_pts)
    t1 = max(p[0] for p in all_pts)
    vals = [p[1] for p in all_pts] + [0]
    step = 10 if max(vals) - min(vals) > 25 else 5
    lo = math.floor(min(vals) / step) * step
    hi = math.ceil(max(vals) / step) * step
    if hi == max(vals):
        hi += step

    # هامش داخلي حتى لا تجلس أول نقطة فوق وسوم المحور ولا آخرها على الحافة
    x_lo, x_hi = pad_l + 12, W - pad_r - 4

    def X(t):
        if t0 == t1:
            return (x_lo + x_hi) / 2
        return x_lo + (t - t0).total_seconds() / (t1 - t0).total_seconds() * (x_hi - x_lo)

    def Y(v):
        return 16 + (hi - v) / (hi - lo) * (H - 58)

    cls = "chart-mobile" if compact else "chart-desktop"
    parts = [f'<svg class="{cls}" viewBox="0 0 {W} {H}" role="img" '
             f'aria-label="{html.escape(aria_label)}" dir="ltr">']
    gv = lo
    while gv <= hi:
        parts.append(f'<line x1="{pad_l}" y1="{Y(gv):.1f}" x2="{W-pad_r}" y2="{Y(gv):.1f}" stroke="#E8E6DF"/>')
        parts.append(f'<text x="{pad_l-7}" y="{Y(gv)+4:.1f}" text-anchor="end" class="axis">{gv}%</text>')
        gv += step
    parts.append(f'<line x1="{pad_l}" y1="{Y(0):.1f}" x2="{W-pad_r}" y2="{Y(0):.1f}" '
                 f'stroke="#76818F" stroke-width="1.2"/>')
    dash = ' stroke-dasharray="6 4"' if dashed else ""
    for segments, color, label in series_list:
        for seg in segments:
            if connect and len(seg) > 1:
                pts = " ".join(f"{X(t):.1f},{Y(v):.1f}" for t, v in seg)
                parts.append(f'<polyline points="{pts}" fill="none" stroke="{color}" '
                             f'stroke-width="2.2"{dash}/>')
        flat = [p for seg in segments for p in seg]
        for t, v in flat:
            parts.append(
                f'<circle cx="{X(t):.1f}" cy="{Y(v):.1f}" r="4.5" fill="{color}">'
                f'<title>{html.escape(label)} — {ar_date_short(t)} {t.year}: {v:+.1f}%</title></circle>')
        if label_last and flat:
            t, v = flat[-1]
            # مرساة واتجاه صريحان: بدونهما ينعكس الوسم فوق النقطة في صفحة RTL
            parts.append(f'<text x="{X(t)+11:.1f}" y="{Y(v)+5:.1f}" text-anchor="start" '
                         f'direction="ltr" class="axis-strong" '
                         f'style="fill:{color}">{v:+.1f}%</text>')
    # وسوم زمنية لنقاط فعلية فقط: الأولى والوسطى والأخيرة، بلا تكرار اليوم
    # نفسه وبلا وسمين متلاصقين حين تكون السلسلة قصيرة (يوم أو يومان)
    dates = sorted({p[0] for p in all_pts})
    candidates = [dates[0]] if len(dates) == 1 else [dates[0], dates[len(dates) // 2], dates[-1]]
    tick_dates, seen_days = [], set()
    for t in candidates:
        if f"{t:%Y-%m-%d}" not in seen_days:
            seen_days.add(f"{t:%Y-%m-%d}")
            tick_dates.append(t)
    placed = []
    for i, t in enumerate(tick_dates):
        # مرساة وسطى دائماً: مرساة الطرف تنعكس مع اتجاه النص في SVG عربي الصفحة
        if len(tick_dates) == 1:
            tx = X(t)
        elif i == 0:
            tx = pad_l + 40
        elif i == len(tick_dates) - 1:
            tx = W - pad_r - 40
        else:
            tx = X(t)
        if any(abs(tx - px) < 96 for px in placed):
            continue
        placed.append(tx)
        parts.append(f'<text x="{tx:.1f}" y="{H-12}" text-anchor="middle" class="axis">'
                     f'{t:%Y-%m-%d}</text>')
    parts.append("</svg>")
    return "".join(parts)


def chart_pair(desktop_svg, mobile_svg):
    return f'<div class="chart-wrap">{desktop_svg}{mobile_svg}</div>'


# ---------- بناء الصفحة ----------

def load():
    with open(os.path.join(ROOT, "data/latest.json"), encoding="utf-8") as f:
        snap = json.load(f)
    with open(os.path.join(ROOT, "data/series.csv"), encoding="utf-8") as f:
        series = list(csv.DictReader(f))
    backfill = []
    bf_path = os.path.join(ROOT, "data/backfill_p2pstat_2026-11_daily_ccby.csv")
    if os.path.exists(bf_path):
        with open(bf_path, encoding="utf-8") as f:
            backfill = list(csv.DictReader(f))
    return snap, series, backfill


def series_segments(series, field):
    """مقاطع نقاط منشورة؛ أي صف فجوة أو عيّنة غير كافية يقطع الخط."""
    segments, current = [], []
    for r in series:
        if r.get(field):
            t = datetime.strptime(r["timestamp_utc"], "%Y-%m-%dT%H:%M:%SZ")
            current.append((t, float(r[field])))
        else:
            if current:
                segments.append(current)
                current = []
    if current:
        segments.append(current)
    return segments


def main():
    snap, series, backfill = load()
    off = snap["official"]
    when = ar_datetime_utc(snap["timestamp_utc"])
    when_short = ar_datetime_utc(snap["timestamp_utc"], with_utc=False)
    gap = snap["status"] == "gap"
    insufficient = snap["status"] == "insufficient_sample"
    published = [r for r in series if r.get("user_buy_premium_pct")]
    n_points = len(published)
    first_date = ar_date(published[0]["timestamp_utc"][:10]) if published else "—"
    if published:
        first_ts = datetime.strptime(published[0]["timestamp_utc"], "%Y-%m-%dT%H:%M:%SZ")
        last_ts = datetime.strptime(published[-1]["timestamp_utc"], "%Y-%m-%dT%H:%M:%SZ")
        span_days = (last_ts - first_ts).total_seconds() / 86400
    else:
        span_days = 0
    early_banner = early_series_banner(n_points, first_date, span_days)

    # عمر النشرة وحساسية المقام، محسوبة من البيانات لا مكتوبة يدوياً
    snap_day = datetime.strptime(snap["timestamp_utc"][:10], "%Y-%m-%d").date()
    if off:
        bulletin_day = datetime.strptime(off["bulletin_date"], "%Y-%m-%d").date()
        age_txt = bulletin_age_text((snap_day - bulletin_day).days)
    else:
        age_txt = ""
    correction_html = correction_note(snap, series)
    cap_note = page_cap_note(snap)

    if gap or insufficient or not off:
        if not off and not gap and not insufficient:
            reason = ("لا نشرة رسمية في جدول النشرات بتاريخ اللقطة أو قبله، "
                      "ونشرة مستقبلية لا تُستعمل مقاماً؛ لذلك لا علاوة لهذه "
                      "اللقطة (غياب لا صفر)")
        else:
            reason = html.escape(snap.get("error") or "عدد العروض المفلترة أدنى من حد النشر (10 لكل جهة)")
        headline = f"""
        <section class="headline gap-box">
          {early_banner}
          <p class="metric-label">آخر محاولة رصد بدأت: {when} — منصة Binance P2P</p>
          <p class="big-gap">لا رقم رئيسياً اليوم</p>
          <p>تعذّر إصدار علاوة يُعتدّ بها في هذه اللقطة. السبب الموثّق: <span dir="ltr">{reason}</span>.
          غياب الرقم لا يعني ثبات العلاوة ولا تطابقها مع السعر الرسمي، ولن نعرض رقماً قديماً على أنه اليوم.</p>
          {cap_note}
          {correction_html}
          <p class="coverage">لقطاتنا المنشورة: {n_points}، بدأت {first_date}. التحديث مجدول كل 6 ساعات عبر GitHub Actions،
          لكن GitHub قد يؤخر الجدولة أو يسقطها؛ وقت آخر لقطة أعلاه هو المرجع، وغياب نقطة فجوة رصد لا غياب سوق.
          تنزيل البيانات: <a href="data/series.csv">سلسلة اللقطات بصيغة CSV</a> ·
          <a href="data/latest.json">أحدث لقطة بصيغة JSON</a> ·
          <a href="docs/methodology.md">المنهجية الكاملة</a></p>
        </section>"""
        dist_section = ""
        pay_section = ""
        quote_section = ""
        buy = sell = None
    else:
        buy, sell = snap["user_buy"], snap["user_sell"]
        conf_note = ""
        if snap["status"] == "low_confidence":
            below = [label for label, side in (("الشراء", buy), ("البيع", sell))
                     if side["n_filtered"] < 20]
            below_txt = " وجهة ".join(below) if below else "إحدى الجهتين"
            conf_note = (f'<p class="warn">عيّنة صغيرة: الرقم الرئيسي من أفضل 10 عروض من أصل '
                         f'{buy["n_filtered"]} عرضاً مفلتراً شراءً و{sell["n_filtered"]} بيعاً، وجهة {below_txt} '
                         f'دون حدّنا للثقة العادية (20 مفلترة)، '
                         f'والعروض قد تتكرر لمعلن واحد. لا مجال ثقة إحصائي محسوب؛ الرقم يُقرأ بحذر.</p>')
        # حساسية المقام: العلاوة مقابل سعر مبيع المصرف وحده
        sens_buy = (buy["median_best10_syp"] - off["sell_syp_per_usd"]) / off["sell_syp_per_usd"] * 100
        sens_sell = (sell["median_best10_syp"] - off["sell_syp_per_usd"]) / off["sell_syp_per_usd"] * 100
        headline = f"""
        <section class="headline">
          {early_banner}
          <div class="strip">
            <div class="strip-main">
              <p class="metric-label">علاوة شراء المستخدم لـ USDT المعلنة على Binance</p>
              {premium_with_count(buy['premium_pct'], buy['n_filtered'], "premium", official=off)}
              <p class="strip-sub">وسيط أفضل 10 عروض (أرخصها شراءً للمستخدم): <b dir="ltr">{fmt(buy['median_best10_syp'])}</b> ليرة جديدة لكل USDT<br>
              (عروض تقبل طلباً بـ15,000 ليرة)</p>
            </div>
            <div class="strip-side strip-sell">
              <p class="metric-label">علاوة بيع المستخدم لـ USDT المعلنة على Binance</p>
              {premium_with_count(sell['premium_pct'], sell['n_filtered'], "premium-2", official=off)}
              <p class="strip-sub">وسيط أفضل 10 عروض (أعلاها بيعاً للمستخدم): <b dir="ltr">{fmt(sell['median_best10_syp'])}</b> ليرة جديدة<br>
              (عروض تقبل طلباً بـ15,000 ليرة)</p>
            </div>
            <div class="strip-side strip-official">
              <p class="metric-label">السعر الرسمي المرجعي</p>
              <p class="premium-2 neutral" dir="ltr">{fmt(off['mid_syp_per_usd'])}</p>
              <p class="strip-sub">ليرة جديدة للدولار، متوسط شراء المصرف {fmt(off['buy_syp_per_usd'])} / مبيع المصرف {fmt(off['sell_syp_per_usd'])}<br>
              نشرة {ar_date(off['bulletin_date'])}</p>
            </div>
          </div>
          <p class="when">بدأ الرصد {when}، وسُحبت الجهتان تباعاً خلال اللقطة نفسها.</p>
          {conf_note}
          {cap_note}
          {correction_html}
          <p class="official-note">النشرة {age_txt}؛ {html.escape(off.get('source_warning') or '')}؛
          و{official_secondary_note(off)}.
          المقام آخر نشرة بتاريخ اللقطة أو قبله، وهو متوسط شراء المصرف ومبيعه؛ مقابل سعر مبيع المصرف وحده ({fmt(off['sell_syp_per_usd'])})
          تصبح العلاوتان {fmt_pct(sens_buy)} و{fmt_pct(sens_sell)}.</p>
          <p class="coverage">لقطاتنا: {n_points} حتى الآن، بدأت {first_date}. التحديث مجدول كل 6 ساعات عبر GitHub Actions وقد يتأخر أو يسقط؛ وقت آخر لقطة هو المرجع.
          تنزيل البيانات: <a href="data/series.csv">سلسلة اللقطات بصيغة CSV</a> ·
          <a href="data/latest.json">أحدث لقطة بصيغة JSON</a> ·
          <a href="docs/methodology.md">المنهجية الكاملة</a></p>
        </section>"""

        # ذيل البيع المنخفض، محسوباً من الأسعار نفسها
        tail = [p for p in sell["filtered_prices_syp_sorted"] if p < off["mid_syp_per_usd"]]
        tail_txt = ""
        if tail:
            tail_txt = (f'وفي جهة البيع ذيل منخفض: {len(tail)} عروض بين {fmt(min(tail))} و{fmt(max(tail))} ليرة '
                        f'({len(tail) / sell["n_filtered"] * 100:.1f}% من العروض المفلترة)، يعرض أصحابها شراء '
                        f'USDT من المستخدم بأقل من الرسمي نفسه؛ وسيط كل العروض {fmt(sell["median_all_filtered_syp"])} '
                        f'({fmt_pct(sell["premium_median_all_pct"])}) مقابل وسيط أفضل 10 عند '
                        f'{fmt(sell["median_best10_syp"])} ({fmt_pct(sell["premium_pct"])}).')

        def full_row(label, buy_val, sell_val):
            return (f'<tr><th scope="row">{label}</th>'
                    f"<td dir='ltr'>{buy_val}</td><td dir='ltr'>{sell_val}</td></tr>")

        def kept(side):
            if side.get("n_unfiltered_total"):
                return f"{side['n_filtered']} ({side['n_filtered'] / side['n_unfiltered_total'] * 100:.0f}%)"
            return str(side["n_filtered"])

        full_table = f"""
          <div class="table-wrap">
          <table class="full-snap">
            <caption>اللقطة كاملة بالأرقام، لا الرقم الرئيسي وحده (الليرة جديدة لكل USDT)</caption>
            <thead><tr><th scope="col"></th><th scope="col">شراء المستخدم</th><th scope="col">بيع المستخدم</th></tr></thead>
            <tbody>
            {full_row("عروض قبل فلتر المبلغ", buy.get("n_unfiltered_total") or "—", sell.get("n_unfiltered_total") or "—")}
            {full_row("عروض بعد الفلتر (تقبل 15,000 ليرة)", kept(buy), kept(sell))}
            {full_row("وسيط أفضل 10 وعلاوته", f"{fmt(buy['median_best10_syp'])} ({fmt_pct(buy['premium_pct'])})", f"{fmt(sell['median_best10_syp'])} ({fmt_pct(sell['premium_pct'])})")}
            {full_row("وسيط كل العروض المفلترة وعلاوته", f"{fmt(buy['median_all_filtered_syp'])} ({fmt_pct(buy['premium_median_all_pct'])})", f"{fmt(sell['median_all_filtered_syp'])} ({fmt_pct(sell['premium_median_all_pct'])})")}
            {full_row("الربيع الأول / الربيع الثالث", f"{fmt(buy['q1_syp'])} / {fmt(buy['q3_syp'])}", f"{fmt(sell['q1_syp'])} / {fmt(sell['q3_syp'])}")}
            {full_row("أدنى / أعلى عرض مفلتر", f"{fmt(buy['min_filtered_syp'])} / {fmt(buy['max_filtered_syp'])}", f"{fmt(sell['min_filtered_syp'])} / {fmt(sell['max_filtered_syp'])}")}
            {full_row("مرفوض بفحص الوحدة", buy["rejected_unit_count"], sell["rejected_unit_count"])}
            </tbody>
          </table>
          </div>"""

        dist_section = f"""
        <section>
          <h2>أين تقع العروض فعلاً، لا الوسيط وحده؟</h2>
          <p>كل نقطة عرضٌ واحد يقبل طلباً بـ15,000 ليرة جديدة. الخط العمودي المتصل وسيط أفضل 10 عروض
          في جهته، والمتقطع القصير وسيط كل العروض المفلترة، والرمادي المتقطع هو السعر الرسمي المرجعي.</p>
          <p>في جهة الشراء الذيل أثقل: وسيط كل العروض المفلترة {fmt(buy['median_all_filtered_syp'])} ليرة
          (علاوة {fmt_pct(buy['premium_median_all_pct'])}) مقابل وسيط أفضل 10 عند {fmt(buy['median_best10_syp'])}
          ({fmt_pct(buy['premium_pct'])})، لأن عروضاً معلنة تصل إلى {fmt(buy['max_filtered_syp'])} ليرة.
          الرقم الرئيسي إذن يصف أرخص شريحة، لا منتصف كل العروض. {tail_txt}</p>
          {chart_pair(svg_distribution(snap), svg_distribution(snap, compact=True))}
          <p class="caption">توزيع العروض المفلترة في لقطة بدأ رصدها {when_short}. المحور بالليرة الجديدة لكل USDT،
          ومرّر أو اضغط مطولاً على أي نقطة لترى سعرها. أرخص سعر معلن للشراء {fmt(buy['best_price_syp_labelled'])}
          وأعلى سعر للبيع {fmt(sell['best_price_syp_labelled'])}؛ هذه أسعار طرفية، لا السعر المعتاد.
          الوحدة ليرة جديدة لكل USDT، والمدى الظاهر من {fmt(min(buy['min_filtered_syp'], sell['min_filtered_syp']))}
          إلى {fmt(max(buy['max_filtered_syp'], sell['max_filtered_syp']))}، والمصدر عروض Binance P2P العامة،
          والتحديث مجدول كل 6 ساعات وقد يتأخر أو يسقط.{' هذه اللقطة مقصوصة بسقف التصفح في جهة ' + ' وجهة '.join(capped_side_labels(snap)) + '، فالنقاط هي العروض المجلوبة فقط لا كل المفلترة.' if capped_side_labels(snap) else ''}</p>
          {full_table}
        </section>"""

        # طرق الدفع + تحويل 100 USDT
        pay_names = {"ShamCash": "شام كاش", "BANK": "تحويل مصرفي",
                     "SpecificBank": "مصرف محدد تختاره أنت", "WesternUnion": "ويسترن يونيون"}

        def pay_table(side, caption):
            medians = side.get("payment_method_median_syp") or {}
            rows = ""
            for k, v in side["payment_method_offer_counts"].items():
                med_cell = f"<td dir='ltr'>{fmt(medians[k])}</td>" if k in medians else ""
                rows += (f'<tr><th scope="row">{pay_names.get(k, html.escape(k))}</th>'
                         f"<td dir='ltr' class='num-col'>{v}</td>{med_cell}</tr>")
            total = sum(side["payment_method_offer_counts"].values())
            med_head = '<th scope="col">وسيط أسعارها</th>' if medians else ""
            total_note = payment_total_note(total, side["n_filtered"])
            return f"""<div>
            <table class="pay"><caption>{caption}</caption>
            <thead><tr><th scope="col">طريقة الدفع</th><th scope="col">عروض</th>{med_head}</tr></thead>
            <tbody>{rows}</tbody></table>
            <p class="caption">{total_note}</p>
            </div>"""

        sham_buy = buy["payment_method_offer_counts"].get("ShamCash", 0)
        sham_sell = sell["payment_method_offer_counts"].get("ShamCash", 0)
        pay_median_note = ""
        if not (buy.get("payment_method_median_syp") or sell.get("payment_method_median_syp")):
            pay_median_note = (" لا تحفظ هذه اللقطة سعراً لكل طريقة دفع على حدة، فلا نعرف من أرشيفها إن كان "
                               "وسيط شام كاش وحده يختلف عن الرقم المجمّع؛ الساحب بات يحسبه للقطات التالية.")
        pay_section = f"""
        <section>
          <h2>كيف تُدفع هذه الأسعار؟ شام كاش بمعظمها</h2>
          <p>طريقة الدفع ليست تفصيلاً: ليرة شام كاش ليست ليرة مصرفية ولا نقداً في اليد، ولكل قناة
          كلفتها وحدودها. هيمنت شام كاش على العروض المفلترة في الجهتين ({sham_buy} من {buy['n_filtered']}
          شراءً و{sham_sell} من {sell['n_filtered']} بيعاً)، فالرقم المجمّع عملياً رقمُ شام كاش بمعظمه،
          ونقول ذلك بدل تقديمه كأنه «السوق» كله.{pay_median_note}</p>
          <div class="two-col">
            {pay_table(buy, "عروض شراء المستخدم المفلترة")}
            {pay_table(sell, "عروض بيع المستخدم المفلترة")}
          </div>
          <h3>ماذا يعني الرقم بمبلغ ملموس؟</h3>
          <div class="table-wrap">
          <table class="convert">
            <caption>100 USDT عند وسيطَي هذه اللقطة، حسابياً فقط</caption>
            <thead><tr><th scope="col"></th><th scope="col">ليرة جديدة</th></tr></thead>
            <tbody>
            <tr><th scope="row">شراءً عند وسيط أفضل 10 ({fmt(buy['median_best10_syp'])})</td><td dir="ltr">{fmt(buy['median_best10_syp']*100, 0)}</td></tr>
            <tr><th scope="row">بيعاً عند وسيط أفضل 10 ({fmt(sell['median_best10_syp'])})</td><td dir="ltr">{fmt(sell['median_best10_syp']*100, 0)}</td></tr>
            <tr><th scope="row">لو عومل USDT كدولار واحد بسعر النشرة ({fmt(off['mid_syp_per_usd'])})</td><td dir="ltr">{fmt(off['mid_syp_per_usd']*100, 0)}</td></tr>
            </tbody>
          </table>
          </div>
          <p>هذا حساب عند الوسيطين، لا وعد تنفيذ: الوسيط متوسط عرضين وليس عرضاً قائماً بذاته،
          فلا أحد يضمن تنفيذ 100 USDT بهذا الرقم، والفلتر أصلاً كان طلب 15,000 ليرة لا 100 USDT.
          الأسعار قبل أي رسوم أو كلف تحويل، وليست نصيحة شراء أو بيع.</p>
        </section>"""

        quote_section = f"""
  <p>كيف تقتبس الرقم: «وسيط أفضل 10 عروض شراء مستخدم لـ USDT المعلنة على Binance P2P بمبلغ
  15,000 ليرة جديدة ({quote_parenthetical(buy, snap['status'], when_short)}) بلغ {fmt(buy['median_best10_syp'])} ليرة جديدة، أي {fmt_pct(buy['premium_pct'])} فوق
  متوسط نشرة مصرف سوريا المركزي بتاريخ {ar_date(off['bulletin_date'])}
  ({fmt(off['mid_syp_per_usd'])} ليرة جديدة، آخر نشرة بتاريخ اللقطة أو قبله؛
  تحذير مصدرها في أعلى الصفحة).
  عروض معلنة لا صفقات منفّذة».</p>"""

    # شرح الجهتين والمثال والفارق (بعد الرقم والرسم)
    spread_txt = ""
    if buy and sell:
        pp = buy["premium_pct"] - sell["premium_pct"]
        filter_usdt = 15000 / buy["median_best10_syp"]
        spread_txt = (f"<p>في هذه اللقطة الفارق بين وسيط الشراء ووسيط البيع يعادل "
                      f"<b dir=\"ltr\">{fmt(snap['spread_pct_of_sell_median'], 1)}%</b> من وسيط البيع، "
                      f"وهو غير فرق العلاوتين ({fmt(pp, 1)} نقطة مئوية). وفلتر 15,000 ليرة يعادل نحو "
                      f"{filter_usdt:.0f} USDT بوسيط شراء هذه اللقطة.</p>")
    explain_section = f"""
        <section>
          <h2>شراء المستخدم وبيع المستخدم: من يدفع لمن؟</h2>
          <p>«سعر شراء المستخدم» هو ما تدفعه أنت بالليرة لتحصل على USDT من صاحب العرض.
          و«سعر بيع المستخدم» هو ما تقبضه أنت بالليرة حين تبيع USDT لصاحب العرض. الأول أعلى من
          الثاني عادة، والفرق بين الوسيطين مؤشر على اتساع الفارق المعلن بين الجهتين، لا كلفة
          شراء ثم بيع فوراً مضمونة التنفيذ لشخص بعينه. لذلك لا ندمج الجهتين في رقم واحد.</p>
          {spread_txt}
          <p>مثال بأرقام مدوّرة: رسمي 100 ليرة جديدة ووسيط شراء 110 ليرات جديدة، فالعلاوة ‎+10%‎.
          لا يعني هذا أن الدولار النقدي يُباع بـ110، ولا أن صفقة نُفّذت بهذا السعر؛ العرض إعلان،
          وصاحبه قد يرفض أو يغيّر السعر في المحادثة.</p>
        </section>"""

    # لقطاتنا: نقاط غير موصولة حتى اكتمال عتبة الأسابيع نفسها التي يختفي
    # عندها تنبيه أول الطريق (21 يوماً و12 لقطة)، فلا يوحي خط بين لقطات
    # قليلة باتجاه يناقض التنبيه. الجدول يبقى كما هو في كل حال.
    buy_segments = series_segments(series, "user_buy_premium_pct")
    sell_segments = series_segments(series, "user_sell_premium_pct")
    mature = series_mature(n_points, span_days)
    if n_points >= 1:
        series_chart = chart_pair(
            svg_line_chart([(buy_segments, BUY_COLOR, "علاوة شراء المستخدم"),
                            (sell_segments, SELL_COLOR, "علاوة بيع المستخدم")],
                           "علاوتا شراء المستخدم وبيعه عبر الزمن", label_last=True,
                           connect=mature),
            svg_line_chart([(buy_segments, BUY_COLOR, "علاوة شراء المستخدم"),
                            (sell_segments, SELL_COLOR, "علاوة بيع المستخدم")],
                           "علاوتا شراء المستخدم وبيعه عبر الزمن", compact=True,
                           label_last=True, connect=mature))
        published_word = "منشورتان" if n_points == 2 else "منشورة"
        if mature:
            series_note = (f"{snapshots_count_text(n_points)} {published_word} حتى الآن. الخط ينقطع عند أي صف "
                           f"فجوة رصد أو عيّنة غير كافية في السلسلة، ولا يُوصل فوقه.")
        else:
            # الإحالة إلى التنبيه مشروطة بوجوده الفعلي في الصفحة لا بإعادة
            # حساب النضج وحده، فلا تبقى إحالة معلقة إن تغيّر منطق التنبيه.
            banner_ref = ("وهي العتبة نفسها التي يختفي عندها تنبيه أول الطريق أعلاه، "
                          if early_banner else "")
            series_note = (f"{snapshots_count_text(n_points)} {published_word} حتى الآن، مرسومة نقاطاً غير "
                           f"موصولة بخط عمداً: لا خط قبل أن تمتد السلسلة "
                           f"{EARLY_SERIES_MIN_SPAN_DAYS} يوماً على الأقل وتبلغ "
                           f"{EARLY_SERIES_MIN_POINTS} لقطة منشورة، {banner_ref}حتى لا يوحي الرسم باتجاه لم تكتمل "
                           f"أسابيعه بعد. الأرقام نفسها في الجدول أسفل الرسم.")
    else:
        series_chart = ""
        series_note = "لا لقطات منشورة بعد؛ لا خطّ اتجاه ولا حديث عن ارتفاع أو انخفاض."
    series_note += (" التحديث مجدول كل 6 ساعات عبر GitHub Actions، لكن الجدولة قد تتأخر أو تسقط؛ "
                    "فغياب نقطة فجوة رصد لا يعني غياب سوق.")

    rows_html = ""
    for r in reversed(series[-14:]):
        status_ar = {"ok": "منشورة", "low_confidence": "عيّنة صغيرة",
                     "insufficient_sample": "عيّنة غير كافية", "gap": "فجوة رصد"}.get(r["status"], r["status"])
        if (r.get("user_buy_page_cap_reached") in ("1", "true", "True")
                or r.get("user_sell_page_cap_reached") in ("1", "true", "True")):
            status_ar += " — مقصوصة بسقف التصفح"
        if r.get("premium_correction_date"):
            status_ar += f" — مقام مصحح {r['premium_correction_date']}"
        # قيمة المقام وتاريخ نشرته بجانب علاوتي كل صف، لا في الشريط وحده
        official_cell = (f"{fmt(r['official_mid_syp'])} ({r['official_bulletin_date']})"
                         if r.get("official_mid_syp") else "لا نشرة سابقة")
        rows_html += (f"<tr><td dir='ltr'>{r['timestamp_utc'][:16].replace('T', ' ')}</td>"
                      f"<td>{status_ar}</td>"
                      f"<td dir='ltr'>{fmt(r['user_buy_median_best10_syp'])}</td>"
                      f"<td dir='ltr'>{fmt_pct(r['user_buy_premium_pct'])}</td>"
                      f"<td dir='ltr'>{fmt(r['user_sell_median_best10_syp'])}</td>"
                      f"<td dir='ltr'>{fmt_pct(r['user_sell_premium_pct'])}</td>"
                      f"<td dir='ltr'>{official_cell}</td></tr>")

    series_section = f"""
        <section>
          <h2>لقطاتنا حتى الآن</h2>
          <p>{series_note}</p>
          {series_chart}
          <div class="table-wrap">
          <table class="snapshots">
            <caption>آخر اللقطات (الأحدث أولاً، بدء الرصد بتوقيت غرينتش؛ عمود الرسمي قيمة المقام وتاريخ نشرته بجانب العلاوتين، وعدد العروض في الشريط وجدول اللقطة الكاملة أعلاه)</caption>
            <thead><tr><th scope="col">الرصد</th><th scope="col">الحالة</th><th scope="col">وسيط أفضل 10 شراء</th><th scope="col">علاوته</th>
            <th scope="col">وسيط أفضل 10 بيع</th><th scope="col">علاوته</th><th scope="col">الرسمي (نشرة)</th></tr></thead>
            <tbody>{rows_html}</tbody>
          </table>
          </div>
        </section>"""

    # سياق تشرين الثاني CC BY، بوصف دقيق لملفه
    bf_points = [(datetime.strptime(r["date"], "%Y-%m-%d"), float(r["premium_pct"]))
                 for r in backfill if r.get("premium_pct")]
    if bf_points:
        bf_officials = [float(r["official"]) for r in backfill if r.get("official")]
        bf_premiums = [v for _, v in bf_points]
        bf_chart = chart_pair(
            svg_line_chart([([bf_points], "#76818F", "علاوة P2PStat")],
                           "علاوة تشرين الثاني 2026 من P2PStat", dashed=True),
            svg_line_chart([([bf_points], "#76818F", "علاوة P2PStat")],
                           "علاوة تشرين الثاني 2026 من P2PStat", compact=True, dashed=True))
        bf_section = f"""
        <section>
          <h2>تشرين الثاني 2026 عند P2PStat: تعريف مختلف</h2>
          <p>قبل أن نبدأ الرصد بأنفسنا، نشر موقع P2PStat تقريراً عن سوريا لتشرين الثاني 2026 ببيانات
          يومية من {bf_points[0][0].day} إلى {bf_points[-1][0].day} تشرين الثاني ({len(bf_points)} يوماً؛
          لا بيانات ليومي 1 و2 في الملف المنشور)، وكل أيامها موسومة عندهم بأن عروضها قليلة.
          علاوتهم هناك بتعريفهم هم: منصات متعددة، ومقام رسمي يومي مختلف عن نشرة المصرف عندنا
          (قيمه اليومية بين {fmt(min(bf_officials), 1)} و{fmt(max(bf_officials), 1)} ليرة)، وفي ملفهم
          المنشور تُشتق العلاوة من عمود الإغلاق اليومي مقسوماً على مقامهم الرسمي، ولا نعيد تعريفها.
          لذلك نعرضها رمادية متقطعة كسياق تاريخي فقط، ولا نصلها بسلسلتنا.</p>
          {bf_chart}
          <p class="caption">علاوة USDT اليومية عند P2PStat من {ar_date_short(bf_points[0][0])} إلى
          {ar_date_short(bf_points[-1][0])} {bf_points[-1][0].year}، ومداها {fmt(min(bf_premiums), 1)}%–{fmt(max(bf_premiums), 1)}%
          بتعريفهم ومقامهم؛ لا يُستنتج منه أن العلاوة انخفضت إلى أرقام اليوم، فالمقام والتعريف والمنصات
          كلها مختلفة. مرّر أو اضغط مطولاً على أي نقطة لترى يومها وقيمتها.
          المصدر: P2PStat (2026)، تقرير سوق سوريا P2P، تشرين الثاني 2026،
          <a href="https://p2pstat.com/reports/syp-2026-11/">صفحة التقرير</a>، برخصة المشاع الإبداعي
          <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>، دون تعديل على القيم.
          الملف: <a href="data/backfill_p2pstat_2026-11_daily_ccby.csv">بيانات تشرين الثاني بصيغة CSV</a>؛
          أعمدته كما نشرها أصحابها، وفيها قيم كسرية لعدد العروض وفارق سالب في بعض الأيام لا نشرحها ولا نعيد حسابها.</p>
        </section>"""
    else:
        bf_section = ""

    page = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>علاوتا شراء وبيع USDT المعلنتان على Binance مقابل السعر الرسمي السوري</title>
<meta name="description" content="وسيط أسعار عروض USDT المعلنة على Binance P2P بالليرة السورية الجديدة، لشراء المستخدم وبيعه منفصلين، مقارنة بمتوسط نشرة مصرف سوريا المركزي. عروض معلنة لا صفقات منفذة.">
<link rel="canonical" href="https://fahad0samara.github.io/Syrian-USDT-Premium-Indicator/">
<meta property="og:type" content="website">
<meta property="og:title" content="علاوتا شراء وبيع USDT المعلنتان على Binance مقابل السعر الرسمي السوري">
<meta property="og:description" content="وسيط أسعار عروض USDT المعلنة على Binance P2P بالليرة السورية الجديدة، لشراء المستخدم وبيعه منفصلين، مقارنة بمتوسط نشرة مصرف سوريا المركزي. عروض معلنة لا صفقات منفذة.">
<meta property="og:url" content="https://fahad0samara.github.io/Syrian-USDT-Premium-Indicator/">
<meta name="twitter:card" content="summary">
<meta name="twitter:title" content="علاوتا شراء وبيع USDT المعلنتان على Binance مقابل السعر الرسمي السوري">
<meta name="twitter:description" content="وسيط أسعار عروض USDT المعلنة على Binance P2P بالليرة السورية الجديدة، لشراء المستخدم وبيعه منفصلين، مقارنة بمتوسط نشرة مصرف سوريا المركزي. عروض معلنة لا صفقات منفذة.">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Arabic:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root{{--bg:#FAF9F6;--ink:#1A2332;--muted:#5B6675;--line:#E3E0D8;--link:#0F766E;--buy:{BUY_COLOR};--sell:{SELL_COLOR}}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);
 font-family:"IBM Plex Sans Arabic","Noto Sans Arabic",Tahoma,Arial,sans-serif;
 font-size:17px;line-height:1.85;letter-spacing:0;font-variant-numeric:tabular-nums}}
main{{max-width:920px;margin:0 auto;padding:28px 20px 60px}}
header{{border-bottom:2px solid var(--ink);padding-bottom:14px}}
header h1{{font-size:30px;line-height:1.45;margin:0 0 8px;font-weight:600}}
header p{{margin:0;color:var(--muted);font-size:15.5px}}
section{{border-top:1px solid var(--line);padding:26px 0 6px;margin-top:26px}}
section.headline{{border-top:none;margin-top:8px}}
h2{{font-size:24px;line-height:1.5;margin:0 0 12px;font-weight:600}}
h3{{font-size:18px;margin:22px 0 6px;font-weight:600}}
p{{margin:0 0 14px}}
/* هدف لمس لا يقل عن 44px مهما كانت مقاييس الخط الاحتياطي؛ الهامش السالب
   يعوّض الارتفاع فلا تتسع الأسطر (44-24=20 أدنى من ارتفاع السطر) */
a{{color:var(--link);display:inline-block;min-height:44px;padding-block:8px;
 margin-block:-12px}}
:focus-visible{{outline:3px solid var(--link);outline-offset:2px}}
.strip{{display:grid;grid-template-columns:1.25fr 1.12fr 0.95fr;gap:0}}
.strip>div{{padding:6px 22px 6px 0}}
.strip>div+div{{border-inline-start:1px solid var(--line);padding-inline-start:22px}}
.metric-label{{color:var(--muted);font-size:14.5px;margin:0 0 2px}}
.premium{{font-size:52px;line-height:1.15;font-weight:600;color:var(--buy);margin:0;
 text-align:right;unicode-bidi:isolate;font-variant-numeric:tabular-nums}}
.premium-2{{font-size:38px;line-height:1.25;font-weight:600;color:var(--sell);margin:0;
 text-align:right;unicode-bidi:isolate;font-variant-numeric:tabular-nums}}
.premium-2.neutral{{color:var(--muted)}}
.premium-row{{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}}
.offers-count{{color:var(--muted);font-size:14.5px;margin:0;white-space:nowrap}}
.early-banner{{margin:0 0 16px;font-size:15.5px}}
.strip-sub{{color:var(--muted);font-size:14.5px;line-height:1.7;margin:4px 0 0}}
.strip-sub b{{unicode-bidi:isolate}}
.when{{margin-top:18px;font-size:15.5px}}
.warn{{background:#FEF3C7;color:#92400E;padding:10px 14px;font-size:15px}}
.official-note,.coverage{{color:var(--muted);font-size:14px;line-height:1.75}}
.big-gap{{font-size:40px;font-weight:600;margin:6px 0}}
svg{{width:100%;height:auto;display:block}}
.chart-mobile{{display:none}}
.axis{{font-size:13px;fill:var(--muted);font-variant-numeric:tabular-nums}}
.axis-strong{{font-size:14px;font-weight:600}}
.row-label{{font-size:15px;font-weight:600}}
.caption{{color:var(--muted);font-size:13.5px;line-height:1.75}}
table{{border-collapse:collapse;width:100%;font-size:14.5px;font-variant-numeric:tabular-nums}}
caption{{text-align:start;font-weight:600;padding-bottom:6px}}
th,td{{border-bottom:1px solid var(--line);padding:7px 8px;text-align:start}}
td[dir=ltr]{{white-space:nowrap;text-align:right}}
th{{color:var(--muted);font-weight:500}}
.table-wrap{{overflow-x:auto}}
table.snapshots{{min-width:560px}}
table.pay{{max-width:340px}} table.convert{{max-width:420px;table-layout:fixed}}
table.convert th:last-child,table.convert td:last-child{{width:32%}}
table.pay .num-col{{width:70px}}
.two-col{{display:grid;grid-template-columns:1fr 1fr;gap:28px}}
.spec th:first-child{{color:var(--muted);width:30%}}
th[scope=row]{{color:var(--ink);font-weight:500}}
ul{{margin:0 0 14px;padding-inline-start:22px}}
li{{margin-bottom:6px}}
footer{{border-top:2px solid var(--ink);margin-top:34px;padding-top:16px;
 color:var(--muted);font-size:14px;line-height:1.8}}
@media(max-width:680px){{
 body{{font-size:16px}} main{{padding:18px 16px 44px}}
 header h1{{font-size:24px}} header p{{font-size:14.5px;line-height:1.7}}
 section{{padding:20px 0 4px;margin-top:20px}}
 h2{{font-size:21px}}
 .chart-desktop{{display:none}} .chart-mobile{{display:block}}
 /* التاريخ والتحذير مباشرة تحت الرقم الرئيسي، فوق طية الشاشة */
 .headline{{display:grid;grid-template-columns:1fr 1fr;column-gap:18px}}
 .headline .strip{{display:contents}}
 .strip-main{{grid-column:1/-1;order:1;border-bottom:1px solid var(--line);
   padding:2px 0 12px;margin-bottom:4px}}
 .headline .when{{grid-column:1/-1;order:2;margin:10px 0 8px}}
 .headline .warn{{grid-column:1/-1;order:3;margin:0 0 14px}}
 .headline .early-banner{{order:0;margin:0 0 14px}}
 .strip-sell{{order:4;padding:2px 0 6px}}
 .strip-official{{order:5;border-inline-start:1px solid var(--line);
   padding:2px 0 6px;padding-inline-start:18px}}
 .headline .official-note{{grid-column:1/-1;order:6;margin-top:12px}}
 .headline .coverage{{grid-column:1/-1;order:7}}
 .headline .gap-box,.headline>p{{grid-column:1/-1}}
 .premium{{font-size:40px}} .premium-2{{font-size:30px}}
 .metric-label{{font-size:13.5px}} .strip-sub{{font-size:13.5px;line-height:1.6}}
 .two-col{{grid-template-columns:1fr}}
 .spec th:first-child{{width:34%}}
 table.full-snap{{table-layout:fixed;font-size:13px}}
 table.full-snap th:first-child,table.full-snap td:first-child{{width:42%}}
 table.full-snap td{{white-space:normal;padding:7px 5px}}
 table.snapshots{{min-width:0;table-layout:fixed;font-size:12.5px}}
 table.snapshots th,table.snapshots td{{padding:6px 4px;white-space:normal;overflow-wrap:break-word}}
 table.snapshots th:nth-child(1),table.snapshots td:nth-child(1){{width:20%}}
 table.snapshots th:nth-child(2),table.snapshots td:nth-child(2){{width:14%}}
 table.snapshots th:nth-child(3),table.snapshots td:nth-child(3),
 table.snapshots th:nth-child(5),table.snapshots td:nth-child(5){{width:14%}}
 table.snapshots th:nth-child(4),table.snapshots td:nth-child(4),
 table.snapshots th:nth-child(6),table.snapshots td:nth-child(6){{width:11%}}
 table.snapshots th:nth-child(7),table.snapshots td:nth-child(7){{width:16%}}
}}
</style>
</head>
<body>
<main>
<header>
  <h1>علاوتا شراء وبيع USDT المعلنتان على Binance مقابل السعر الرسمي السوري</h1>
  <p>نقيس شيئاً واحداً فقط: وسيط أسعار عروض USDT المعلنة على منصة واحدة، بالليرة السورية
  الجديدة، لشراء المستخدم وبيعه منفصلين، مقارنة بمتوسط نشرة مصرف سوريا المركزي.
  عروض معلنة لا صفقات منفّذة، وليس هذا سعر الدولار النقدي في سوريا.</p>
</header>

{headline}
{dist_section}
{explain_section}
{pay_section}
{series_section}
{bf_section}

<section>
  <h2>كيف حُسب الرقم، وأين حدوده؟</h2>
  <table class="spec">
    <tr><th scope="row">المنصة والزوج</th><td>Binance P2P، USDT مقابل ما تسميه المنصة SYP؛ نعامل الأسعار كليرة جديدة لأن مستواها (نحو 140) يطابق الوحدة الجديدة بعد إعادة التسمية (100 قديمة = 1 جديدة)، وهذا استنتاج من مستوى السعر لا تصريح من المنصة.</td></tr>
    <tr><th scope="row">فلتر المبلغ</th><td>عروض تقبل طلباً بـ15,000 ليرة جديدة كما تطبّقه واجهة المنصة غير الموثّقة؛ بدونه تتصدّر عروض بحدود صغيرة جداً أو ضخمة جداً تشوّه الوسيط.</td></tr>
    <tr><th scope="row">ما لا نفلتره</th><td>لا فلتر إضافي على نوع المعلن أو كونه تاجراً موثّقاً أو سجلّ إتمامه.</td></tr>
    <tr><th scope="row">الرقم الرئيسي</th><td>وسيط أفضل 10 عروض مفلترة لكل جهة على حدة. {BEST10_DEFINITION} وبجانبه في جدول اللقطة الكاملة وسيط كل العروض والربيعان والعدد قبل الفلتر وبعده وأدنى وأعلى عرض.</td></tr>
    <tr><th scope="row">العلاوة والتقريب</th><td>(وسيط الجهة − متوسط الرسمي المرجعي) ÷ متوسط الرسمي × 100 لكل جهة وحدها، تُحسب من الوسيط غير المقرَّب ثم تُقرَّب لمنزلة عشرية واحدة، فإعادة الحساب من الوسيط المعروض بمنزلتين قد تختلف بجزء من المئة؛ والتقريب نصف-لأعلى في اللقطات التالية.</td></tr>
    <tr><th scope="row">الرسمي المرجعي</th><td>{(fmt(off['mid_syp_per_usd']) + ' ليرة جديدة (متوسط شراء المصرف ' + fmt(off['buy_syp_per_usd']) + ' / مبيع المصرف ' + fmt(off['sell_syp_per_usd']) + ')، نشرة ' + ar_date(off['bulletin_date']) + '؛ وهو آخر نشرة بتاريخ اللقطة أو قبله من جدول النشرات، ونشرة مستقبلية لا تُستعمل، وإن لا نشرة سابقة فلا علاوة.') if off else 'لا نشرة رسمية بتاريخ هذه اللقطة أو قبله في جدول النشرات؛ لذلك لا علاوة لها، ونشرة مستقبلية لا تُستعمل مقاماً.'}</td></tr>
    <tr><th scope="row">فحص الوحدة</th><td>سعر خارج 50–500 ليرة جديدة يُرفض ويُعدّ، ولا يُقسم على 100 أبداً؛ خطأ الوحدة لا يُصلَح بصمت.</td></tr>
    <tr><th scope="row">متى نثق بالرقم</th><td>20 عرضاً مفلتراً فأكثر لكل جهة لثقة عادية، و10–19 عيّنة صغيرة موسومة، وأقل من 10 لا رقم رئيسياً بل فجوة موثّقة؛ ولا مجال ثقة إحصائي محسوب.</td></tr>
    <tr><th scope="row">ما يُحفظ</th><td>لا أسماء معلنين ولا أرقام إعلانات ولا ملف خام من المنصة؛ لكن قائمة أسعار العروض المفلترة مرتّبة محفوظة في ملف أحدث لقطة لرسم التوزيع، فيمكن إعادة حساب الوسائط والعلاوات منها، ولا يمكن إعادة بناء التصفية من عروض ما قبل الفلتر.</td></tr>
    <tr><th scope="row">سقف التصفح</th><td>حتى 100 عرض مفلتر لكل جهة (5 صفحات × 20)؛ أي لقطة تبلغ السقف تُوسم مقصوصة ولا تُقدَّم كاملة.</td></tr>
    <tr><th scope="row">وتيرة الرصد</th><td>مجدولة كل 6 ساعات عبر GitHub Actions؛ الجدولة قد تتأخر أو تسقط، وفشل السحب يكتب فجوة موثقة، وغياب نقطة لا يعني غياب سوق.</td></tr>
  </table>
  <p class="caption">{(html.escape(off.get('source_warning') or '') + '؛ و' + official_secondary_note(off) + '. المصدر المسحوب: <a href="' + html.escape(off['source_url'], quote=True) + '">صفحة نشرات المصرف</a>،') if off else 'لا نشرة سابقة لهذه اللقطة في جدول النشرات.'}
  وتفصيل مطابقة المصدرين في <a href="docs/methodology.md">المنهجية الكاملة</a>.{' ' + trade_type_note(snap) if trade_type_note(snap) else ''}</p>
  <h3>حدود لا يجوز تجاوزها في القراءة</h3>
  <ul>
    <li>عروض معلنة لا صفقات منفّذة، وعدد العروض ليس حجماً ولا سيولة منفّذة، والعروض قد تتكرر لمعلن واحد فليست أصواتاً مستقلة بالضرورة.</li>
    <li>USDT ليس دولاراً نقدياً؛ سعره يحمل مخاطر المنصة والمُصدِر والتجميد.</li>
    <li>الرسمي مرجع إداري قد لا يستطيع الجمهور التعامل به فعلياً؛ العلاوة بُعدٌ عنه، لا «كلفة إضافية» محسومة.</li>
    <li>من لا يملك حساباً أو توثيقاً على Binance، ومن يتعامل نقداً أو عبر وسطاء محليين، غير ممثّلين هنا.</li>
    <li>واجهة بيانات Binance المستخدمة غير موثّقة رسمياً وقد تتغير أو تُحجب؛ عندها تظهر فجوة موثّقة لا رقم بديل صامت.</li>
    <li>لا نصيحة تداول أو تحويل أموال في هذه الصفحة، واتساع العلاوة أو ضيقها ليس «فرصة» بحد ذاته.</li>
  </ul>
</section>

<footer>
  <p>المصادر: عروض Binance P2P العامة؛ {('نشرة مصرف سوريا المركزي بتاريخ ' + ar_date(off['bulletin_date']) + ' مع التحذير أعلاه') if off else 'لا نشرة رسمية سابقة لهذه اللقطة'}؛ وسياق تشرين الثاني: P2PStat (2026)، تقرير سوق سوريا P2P، تشرين الثاني 2026،
  برخصة المشاع الإبداعي <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>، دون تعديل على القيم.
  منهجية الإصدار {snap['methodology_version']}، وقاعدة المقام المؤرخ (آخر نشرة بتاريخ اللقطة أو قبله) من الإصدار 1.1 بتاريخ 2 كانون الثاني 2027، والتفصيل في <a href="docs/methodology.md">المنهجية الكاملة</a>.</p>
{quote_section}
  <p>الترخيص: كود المشروع برخصة MIT. أما قيم عروض Binance المشتقة فلا ندّعي حقاً فيها ولا نمنح
  رخصة عليها؛ حق إعادة نشرها غير محسوم، والصفحة بحثية غير تجارية، فلا تُقتبس تجارياً حتى يُحسم
  قرار الترخيص. تفصيل ذلك في ملف ترخيص البيانات المرافق للمشروع.</p>
</footer>
</main>
</body>
</html>
"""
    out = os.path.join(ROOT, "index.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"كُتب {out} ({len(page)} حرفاً)، حالة اللقطة: {snap['status']}")


if __name__ == "__main__":
    main()
