#!/usr/bin/env python3
"""تصحيح مقام مؤرخ معلن للبيانات المحفوظة، يُشغَّل مرة عند الدمج.

يصحح data/latest.json وكل صف في data/series.csv مقامه ليس آخر نشرة
بتاريخ اللقطة (UTC) أو قبله من data/official_bulletins.json:
- latest.json: إعادة حساب حرفية من الأسعار المفلترة المحفوظة، والأصل
  (النشرة والعلاوات) محفوظ داخل كتلة correction.
- series.csv: العلاوات الأصلية تبقى في عمودي *_premium_pct_original مع
  تاريخ التصحيح وملاحظته في الصف نفسه؛ إعادة الحساب من وسيط أفضل 10
  المقرَّب المحفوظ في الصف (الأسعار المفلترة لا تُحفظ لكل صف)، إلا صف
  أحدث لقطة فيأخذ قيم latest.json الحرفية. هذا موسوم في ملاحظة الصف.
- صف لا نشرة سابقة لتاريخه: علاوته تصير فارغة (غياب لا صفر) وأصليته
  محفوظة.
إعادة التشغيل لا تغيّر شيئاً ثانية (idempotent). لا شبكة، لا تداول.
"""
import csv
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch  # noqa: E402

CORRECTION_DATE = "2027-01-02"


def correct_series_rows(rows, latest_snap=None, correction_date=CORRECTION_DATE):
    """يصحح صفوف السلسلة في الذاكرة؛ يعيد (الصفوف، عدد الصفوف المصححة)."""
    changed = 0
    for row in rows:
        correct = fetch.official_for_snapshot(row["timestamp_utc"])
        stored_mid = row.get("official_mid_syp") or ""
        stored_date = row.get("official_bulletin_date") or ""
        correct_mid = str(correct["mid_syp_per_usd"]) if correct else ""
        # المقارنة رقمية: 138.0 في CSV و138 في JSON الرقم نفسه
        same = (stored_date == (correct["bulletin_date"] if correct else "")
                and (stored_mid == correct_mid or (
                    stored_mid and correct_mid
                    and float(stored_mid) == float(correct_mid))))
        if same:
            continue
        # أصلية الصف تُحفظ قبل أي كتابة، ولا تُطمس إن كان مصححاً قبلاً
        for side in ("user_buy", "user_sell"):
            original_col = f"{side}_premium_pct_original"
            if not row.get(original_col):
                row[original_col] = row.get(f"{side}_premium_pct") or ""
        basis = "stored_rounded_median_best10_raw_prices_not_stored_per_row"
        for side in ("user_buy", "user_sell"):
            median_raw = row.get(f"{side}_median_best10_syp") or ""
            if (latest_snap and latest_snap["timestamp_utc"] == row["timestamp_utc"]
                    and latest_snap.get(side)):
                # صف أحدث لقطة: القيمة الحرفية من الأسعار المفلترة المحفوظة
                premium = latest_snap[side].get("premium_pct")
                basis = "filtered_prices_syp_sorted_from_latest_json"
            elif median_raw and correct:
                premium = fetch.round_half_up(
                    fetch.premium_pct(float(median_raw),
                                      correct["mid_syp_per_usd"]), 4)
            else:
                premium = None
            row[f"{side}_premium_pct"] = premium if premium is not None else ""
        row["official_mid_syp"] = correct["mid_syp_per_usd"] if correct else ""
        row["official_bulletin_date"] = correct["bulletin_date"] if correct else ""
        row["premium_correction_date"] = correction_date
        row["premium_correction_note"] = (
            f"denominator_correction_{correction_date}: "
            f"bulletin {stored_date or 'none'} mid {stored_mid or 'none'} -> "
            f"bulletin {correct['bulletin_date'] if correct else 'none'} "
            f"mid {correct['mid_syp_per_usd'] if correct else 'none'}; "
            f"basis={basis}; original premiums preserved")
        changed += 1
    return rows, changed


def main():
    with open(fetch.LATEST_JSON, encoding="utf-8") as f:
        snap = json.load(f)
    snap, snap_changed = fetch.correct_snapshot_denominator(
        snap, correction_date=CORRECTION_DATE)
    if snap_changed:
        with open(fetch.LATEST_JSON, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=2)
            f.write("\n")
    with open(fetch.SERIES_CSV, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    rows, rows_changed = correct_series_rows(rows, latest_snap=snap)
    # إعادة الكتابة دائماً بالترويسة الحالية: ترحيل أعمدة التصحيح لصفوف
    # قديمة فارغةً، والقيم نفسها لا تتغير إلا في الصفوف المصححة أعلاه
    with open(fetch.SERIES_CSV, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fetch.SERIES_FIELDS,
                                extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k) or "" for k in fetch.SERIES_FIELDS})
    print(f"latest.json: {'صُحح' if snap_changed else 'مقامه صحيح أصلاً'}؛ "
          f"series.csv: صُحح {rows_changed} صف من {len(rows)} "
          f"(تصحيح مؤرخ {CORRECTION_DATE}، الأصليات محفوظة)")
    if snap.get("user_buy") and snap.get("official"):
        print(f"آخر لقطة {snap['timestamp_utc']}: شراء "
              f"{snap['user_buy']['premium_pct']}% وبيع "
              f"{snap['user_sell']['premium_pct']}% على مقام "
              f"{snap['official']['mid_syp_per_usd']} "
              f"(نشرة {snap['official']['bulletin_date']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
