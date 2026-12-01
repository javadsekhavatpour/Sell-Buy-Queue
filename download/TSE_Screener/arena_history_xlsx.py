#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
arena_history_xlsx.py — تاریخچهٔ لحظه‌ای tradersarena.ir برای یک نماد → فایل اکسل

چه چیزی می‌گیرد؟
  ۱) اسنپ‌شات لحظه‌ای (/data/{ins}/info) — بدون لاگین: همهٔ ستون‌های بانک خام
     (قیمت‌ها، حجم/ارزش/تعداد کل، خریدار/فروشندهٔ حقیقی و حقوقی، ۵ ردیف خرید/فروش)
  ۲) تاریخچهٔ مومنتوم روزهای گذشته (/{ins}/histo-momentums/{yyyymmdd}) — این
     endpoint نیاز به لاگین دارد (تست: HTTP 401 AUTHENTICATION_REQUIRED)؛ اگر
     اکانت دارید کوکی لاگین مرورگر را با --cookie بدهید تا شیت هر روز ساخته شود.

استفاده:
  python arena_history_xlsx.py --ins 4942127026063388 --name کاما -o کاما_تاریخچه.xlsx
  python arena_history_xlsx.py --ins 4942127026063388 --days 5 --cookie "auth=...; sessionid=..."
  python arena_history_xlsx.py --ins 4942127026063388 --date 20261129,20261130
  (بدون --date و بدون --days = فقط امروز + اسنپ‌شات)

کد نماد (ins_code) را از نشانی صفحهٔ نماد بردارید:
  https://tradersarena.ir/4942127026063388  ← همان عدد
  http://www.tsetmc.com/instInfo/4942127026063388
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import date as _date, timedelta
from pathlib import Path

BASE = "https://tradersarena.ir"
UA = {"User-Agent": "Mozilla/5.0", "X-Requested-With": "XMLHttpRequest"}


def _get(url: str, cookie: str | None = None, timeout: int = 20):
    """GET با هدر مرورگر؛ خروجی (کد وضعیت، متن پاسخ)."""
    h = dict(UA)
    if cookie:
        h["Cookie"] = cookie
    req = urllib.request.Request(url, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, (e.read() or b"").decode("utf-8", errors="replace")
    except Exception as e:
        return 0, str(e)


def snapshot_rows(ins: str, cookie: str | None) -> tuple[list[str], list[list]]:
    """اسنپ‌شات لحظه‌ای → (هدرها، یک سطر). بدون لاگین کار می‌کند."""
    code, body = _get(f"{BASE}/data/{ins}/info", cookie)
    if code != 200:
        return ["خطا"], [[f"دریافت اسنپ‌شات ناموفق — HTTP {code}: {body[:120]}"]]
    try:
        d = json.loads(body)
    except Exception:
        return ["خطا"], [["پاسخ JSON نبود"]]
    header = ["کلید", "معنی", "مقدار"]
    names = {
        "datei": "تاریخ شمسی", "timei": "زمان", "state": "وضعیت معامله",
        "op": "اولین", "hi": "بیشترین", "lo": "کمترین", "y": "دیروز",
        "c": "آخرین", "cl": "پایانی", "u": "سقف مجاز", "l": "کف مجاز",
        "vol": "حجم کل", "val": "ارزش کل (ریال)", "tc": "تعداد معاملات",
        "rbc": "تعداد خریداران حقیقی", "rsc": "تعداد فروشندگان حقیقی",
        "rbv": "حجم خرید حقیقی", "rsv": "حجم فروش حقیقی",
        "lbc": "تعداد خریداران حقوقی", "lsc": "تعداد فروشندگان حقوقی",
        "lbv": "حجم خرید حقوقی", "lsv": "حجم فروش حقوقی",
        "omn": "حجم مبنا", "omx": "ضریب نوسان", "ppe": "قدرت خرید ٪",
        "pps": "قدرت فروش ٪", "buy": "ارزش خرید حقیقی (ریال)",
        "sel": "ارزش فروش حقیقی (ریال)", "tr": "ارزش کل معاملات",
        "rt": "قدرت نقدینگی",
    }
    rows = [[k, names.get(k, ""), d.get(k)] for k in names if k in d]
    for i in range(1, 6):   # پنج ردیف خرید/فروش
        rows += [
            [f"bp{i}", f"قیمت بهترین خرید ردیف {i}", d.get(f"bp{i}")],
            [f"bv{i}", f"حجم بهترین خرید ردیف {i}", d.get(f"bv{i}")],
            [f"bc{i}", f"تعداد سفارش خرید ردیف {i}", d.get(f"bc{i}")],
            [f"ap{i}", f"قیمت بهترین فروش ردیف {i}", d.get(f"ap{i}")],
            [f"av{i}", f"حجم بهترین فروش ردیف {i}", d.get(f"av{i}")],
            [f"ac{i}", f"تعداد سفارش فروش ردیف {i}", d.get(f"ac{i}")],
        ]
    return header, rows


def history_sheet(wb, ins: str, ymd: str, cookie: str | None, log: list[str]) -> bool:
    """یک روز → یک شیت. True اگر دادهٔ معتبر بود."""
    from openpyxl import Workbook  # noqa: PLC0415 (ناموفق → پیام روشن)
    code, body = _get(f"{BASE}/{ins}/histo-momentums/{ymd}", cookie)
    if code == 401:
        log.append(f"• {ymd}: HTTP 401 — این بخش نیاز به لاگین پولی tradersarena دارد؛ "
                   "کوکی لاگین را با --cookie بدهید")
        return False
    if code != 200:
        log.append(f"• {ymd}: HTTP {code} — رد شد")
        return False
    try:
        d = json.loads(body)
    except Exception:
        log.append(f"• {ymd}: پاسخ JSON نبود — رد شد")
        return False
    # ساختار عمومی: لیستی از دیکشنری/لیست — هر شکلی را به جدول تبدیل می‌کنیم
    items = d if isinstance(d, list) else None
    if items is None:
        for v in (d or {}).values():
            if isinstance(v, list) and v:
                items = v
                break
    if not items:
        log.append(f"• {ymd}: پاسخ بدون داده (شاید روز بازار نبوده) — رد شد")
        return False
    first = items[0]
    ws = wb.create_sheet(f"momentum_{ymd}")
    if isinstance(first, dict):
        keys = list(first.keys())
        ws.append(keys)
        for it in items:
            ws.append([it.get(k) for k in keys])
    elif isinstance(first, (list, tuple)):
        ws.append([f"ستون {i+1}" for i in range(len(first))])
        for it in items:
            ws.append(list(it))
    else:
        ws.append(["مقدار"])
        for it in items:
            ws.append([it])
    log.append(f"• {ymd}: {len(items)} ردیف → شیت momentum_{ymd}")
    return True


def main() -> None:
    ap = argparse.ArgumentParser(description="تاریخچهٔ لحظه‌ای tradersarena → اکسل")
    ap.add_argument("--ins", required=True, help="کد ۱۸ رقمی نماد (از نشانی صفحهٔ نماد)")
    ap.add_argument("--name", default="", help="نام فارسی نماد (برای نام فایل/شیت)")
    ap.add_argument("--date", default="", help="روزها به شکل 20261201 یا 20261201,20261130")
    ap.add_argument("--days", type=int, default=0, help="N روز گذشته (از امروز مرورگر)")
    ap.add_argument("--cookie", default="", help="کوکی لاگین tradersarena برای بخش تاریخچه")
    ap.add_argument("-o", "--output", default="")
    a = ap.parse_args()

    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    log: list[str] = []

    # ۱) اسنپ‌شات لحظه‌ای — همیشه
    ws = wb.create_sheet("اسنپ‌شات لحظه‌ای")
    hdr, rows = snapshot_rows(a.ins, a.cookie or None)
    ws.append(hdr)
    for r in rows:
        ws.append(r)
    ws.column_dimensions["B"].width = 28

    # ۲) روزهای تاریخچه
    days: list[str] = []
    if a.date:
        days = [d.strip().replace("-", "") for d in a.date.split(",") if d.strip()]
    elif a.days > 0:
        today = _date.today()
        days = [(today - timedelta(days=k)).strftime("%Y%m%d") for k in range(a.days)]
    else:
        days = [_date.today().strftime("%Y%m%d")]
    ok = sum(history_sheet(wb, a.ins, d, a.cookie or None, log) for d in days)

    out = a.output or (f"{a.name or 'نماد'}_تاریخچه_tradersarena.xlsx")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    wl = wb.create_sheet("گزارش")
    for ln in log:
        wl.append([ln])
    wl.append([f"جمع شیت‌های تاریخچهٔ معتبر: {ok} از {len(days)}"])
    wb.save(out)
    print(f"✓ {out} — اسنپ‌شات لحظه‌ای + {ok} شیت تاریخچه")
    for ln in log:
        print("  " + ln)
    if ok == 0 and days:
        print("  یادآوری: تاریخچهٔ روزهای گذشته فقط با کوکی لاگین (پلن پولی tradersarena) داده می‌دهد.")


if __name__ == "__main__":
    sys.exit(main())
