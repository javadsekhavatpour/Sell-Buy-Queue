#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
history_collector.py — جمع‌آورِ سابقهٔ روزانهٔ نمادها (فقط دادهٔ خام TSETMC)

روش دریافت — همان دو endpoint سابقهٔ ریپوی مرجع dashboard (update_input.py):
  ClosingPrice/GetClosingPriceDailyList/{insCode}/{days}  ← سابقهٔ قیمت و معاملات
  ClientType/GetClientTypeHistory/{insCode}               ← سابقهٔ حقیقی/حقوقی
                                                              (حجم + ارزش + تعداد)

اصل بانک خام (همان فلسفهٔ raw_collector.py):
  - فقط مقادیر خام پاسخ TSETMC ذخیره می‌شود — بدون هیچ شاخص محاسبه‌ای؛
    جریان پول، نسبت‌ها و واکنش قیمت در زمان نمایش، با فرمول‌های
    export_portfoli_data.py ساخته می‌شوند (history_dashboard.py).
  - نکتهٔ مهم: سابقهٔ حقیقی/حقوقی «ارزش ریالی واقعی» را هم می‌دهد
    (buy_I_Value / sell_I_Value) — همان چیزی که endpoint لایو ندارد.

جلوگیری از رکورد تکراری:
  PRIMARY KEY (symbol, date_greg) + INSERT OR REPLACE → اجرای دوباره فقط
  همان ردیف را به‌روز می‌کند؛ هیچ ردیف دوباره‌ای ساخته نمی‌شود.

محل ذخیره: data/raw/history.sqlite — جدول history_daily (کنار بانک‌های raw_{نماد}).

اجرا:
  python history_collector.py                      # همهٔ نمادهای symbols.json، ۴۰۰ روز
  python history_collector.py --days 120           # بازهٔ کوتاه‌تر
  python history_collector.py --symbols سرود,کپارس # زیرمجموعه
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from early_warning.price_range import to_jalali  # noqa: E402  — همان تبدیل پروژه
from tse_fields import derived_values  # noqa: E402  — فیلدهای نمایشی TSETMC

API_BASE = "https://cdn.tsetmc.com/api"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://old.tsetmc.com/",
    "Origin": "https://old.tsetmc.com",
}

# فیلدهای خام — مپ ۱:۱ با کلیدهای پاسخ TSETMC؛ نام ستون بانک = کد فیلتر
# TSETMC (مطابق tse_fields.py — فیلترنویسی دیده‌بان بازار)
PRICE_MAP = {   # GetClosingPriceDailyList → closingPriceDaily[]
    "pDrCotVal":       "pl",        # آخرین قیمت معامله
    "pClosing":        "pc",        # قیمت پایانی
    "priceFirst":      "pf",        # اولین قیمت
    "priceYesterday":  "py",        # قیمت دیروز
    "priceMax":        "pmax",      # بیشترین روز
    "priceMin":        "pmin",      # کمترین روز
    "qTotTran5J":      "tvol",      # حجم کل معاملات
    "qTotCap":         "tval",      # ارزش کل (ریال)
    "zTotTran":        "tno",       # تعداد معاملات
}
CT_MAP = {      # GetClientTypeHistory → clientType[] — فرم فیلتر (ct).* 
    "buy_I_Volume":    "buy_i_volume",    # (ct).Buy_I_Volume — حجم خرید حقیقی
    "buy_I_Value":     "buy_i_value",     # (ct).Buy_I_Value — ارزش واقعی خرید حقیقی (ریال)
    "buy_I_Count":     "buy_counti",      # (ct).Buy_CountI — تعداد خریداران حقیقی
    "buy_N_Volume":    "buy_n_volume",    # (ct).Buy_N_Volume — حجم خرید حقوقی
    "buy_N_Value":     "buy_n_value",     # (ct).Buy_N_Value — ارزش خرید حقوقی
    "buy_N_Count":     "buy_countn",      # (ct).Buy_CountN — تعداد خریداران حقوقی
    "sell_I_Volume":   "sell_i_volume",
    "sell_I_Value":    "sell_i_value",
    "sell_I_Count":    "sell_counti",
    "sell_N_Volume":   "sell_n_volume",
    "sell_N_Value":    "sell_n_value",
    "sell_N_Count":    "sell_countn",
}

ID_COLS = ["symbol", "ins_code", "date_greg", "date_jalali"]
VALUE_COLS = list(PRICE_MAP.values()) + list(CT_MAP.values())
# فیلدهای نمایشی TSETMC — از pl/pc/py در لحظهٔ جمع‌آوری ساخته می‌شوند
DERIVED_COLS = ["plc", "plp", "pcc", "pcp"]
ALL_COLS = ID_COLS + VALUE_COLS + DERIVED_COLS


def api_get(session: requests.Session, path: str, tries: int = 3) -> dict:
    for t in range(tries):
        try:
            r = session.get(f"{API_BASE}{path}", headers=HEADERS, timeout=30)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            if t == tries - 1:
                raise
            time.sleep(1.5 * (t + 1))
    return {}


def init_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    cols = ",\n    ".join(
        f"{c} {'TEXT' if c in ID_COLS else 'REAL'}" for c in ALL_COLS
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS history_daily (\n"
        f"    {cols},\n"
        "    PRIMARY KEY (symbol, date_greg)\n"   # رکورد تکراری ممکن نیست
        ") WITHOUT ROWID"
    )
    conn.commit()
    return conn


def _num(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def collect_symbol(session: requests.Session, conn: sqlite3.Connection,
                   name: str, ins_code: str, days: int) -> dict:
    """دریافت و ادغام سابقهٔ قیمت + حقیقی/حقوقی یک نماد.

    سیاست بانک (درخواست کاربر): تاریخ‌های موجود در بانک دست‌نخورده می‌مانند؛
    فقط روزهای جدید اضافه می‌شوند و «آخرین روزِ پاسخ TSETMC» یک‌بار بازنویسی
    می‌شود (احتمال ناقص‌بودن جمع‌آوری وسط جلسه — آپدیت آخرین اطلاعات تا تاریخ روز).
    خروجی: {added, refreshed, skipped, ct_days, newest} — newest = تاریخ جلالی
    بروزترین روز پاسخ برای گزارش.
    """
    price_items = api_get(session, f"/ClosingPrice/GetClosingPriceDailyList/{ins_code}/{days}"
                          ).get("closingPriceDaily") or []
    ct_items = api_get(session, f"/ClientType/GetClientTypeHistory/{ins_code}"
                       ).get("clientType") or []

    # ادغام بر تاریخ میلادی yyyymmdd — سابقهٔ حقیقی/حقوقی کل عمر نماد را می‌دهد
    by_date: dict[int, dict] = {}
    for p in price_items:
        d = int(p["dEven"])
        row = by_date.setdefault(d, {})
        for k, v in PRICE_MAP.items():
            row[v] = _num(p.get(k))
    ct_days = 0
    for h in ct_items:
        d = int(h["recDate"])
        if days and d not in by_date and price_items and \
           d < int(price_items[0]["dEven"]) - (days * 2):
            continue  # خارج از بازهٔ درخواستی — فقط جلوی دادهٔ بی‌قیمت را می‌گیریم
        row = by_date.setdefault(d, {})
        for k, v in CT_MAP.items():
            row[v] = _num(h.get(k))
        ct_days += 1

    # تاریخ‌های موجود بانک — مبنای «موجود آپدیت نشود»
    existing = {r[0] for r in conn.execute(
        "SELECT date_greg FROM history_daily WHERE symbol = ?", (name,))}
    bank_newest = max((int(k) for k in existing), default=None)
    newest_fetch = max(by_date) if by_date else None   # بروزترین روز پاسخ TSETMC
    # روز مبنا برای «آپدیت آخرین اطلاعات»: فقط وقتی از بروزترین روزِ بانک
    # عقب‌تر نیست (وگرنه بانک جلوتر است و هیچ تاریخ موجودی نباید لمس شود)
    refreshable = newest_fetch if (bank_newest is None or
                                   (newest_fetch or 0) >= bank_newest) else None

    n_added = n_refresh = n_skip = 0
    newest_jal = None
    for d, vals in sorted(by_date.items()):
        gy, gm, gd = d // 10000, (d // 100) % 100, d % 100
        try:
            jal = to_jalali(date(gy, gm, gd))
        except ValueError:
            continue  # تاریخ نامعتبر پاسخ
        rec = {"symbol": name, "ins_code": str(ins_code), "date_greg": str(d),
               "date_jalali": jal}
        rec.update({k: vals.get(k) for k in VALUE_COLS})
        # فیلدهای نمایشی TSETMC (plc/plp/pcc/pcp) — از pl/pc/py همان روز
        rec.update(derived_values(rec.get("pl"), rec.get("pc"), rec.get("py")))
        # فقط روزهایی که قیمت دارند (پاسخ حقیقی/حقوقی گاهی روز بدون معامله دارد)
        # — رفع اشکال: کلید بانک «pc» است نه «close_price» (KeyError روی هر نماد)
        if rec.get("pc") is None:
            continue
        key = str(d)
        if key in existing and d != refreshable:
            n_skip += 1
            continue   # تاریخ موجود — دست‌نخورده
        conn.execute(
            f"INSERT OR REPLACE INTO history_daily ({', '.join(ALL_COLS)}) "
            f"VALUES ({', '.join('?' for _ in ALL_COLS)})",
            [rec[c] for c in ALL_COLS])
        if key in existing:
            n_refresh += 1   # فقط آخرین روز پاسخ — تکمیل جمع‌آوری وسط جلسه
        else:
            n_added += 1
        if d == newest_fetch:
            newest_jal = jal
    conn.commit()
    return {"added": n_added, "refreshed": n_refresh, "skipped": n_skip,
            "ct_days": ct_days, "newest": newest_jal}


def main() -> None:
    ap = argparse.ArgumentParser(description="جمع‌آوری سابقهٔ روزانهٔ نمادها — فقط دادهٔ خام")
    ap.add_argument("--days", type=int, default=400, help="بازهٔ سابقهٔ قیمت (روز، پیش‌فرض ۴۰۰)")
    ap.add_argument("--symbols", type=str, default=None, help="نمادها با کاما (پیش‌فرض: همه)")
    args = ap.parse_args()

    cfg = (ROOT / "config" / "symbols.json").read_text(encoding="utf-8")
    symbols = __import__("json").loads(cfg)["symbols"]
    if args.symbols:
        want = [s.strip() for s in args.symbols.split(",")]
        symbols = [s for s in symbols if s["name"] in want]

    db = ROOT / "data" / "raw" / "history.sqlite"
    conn = init_db(db)
    print(f"بانک سابقه: {db} — {len(symbols)} نماد، بازهٔ {args.days} روز")
    print("سیاست: تاریخ‌های موجود دست‌نخورده — فقط روز جدید + بازنویسی آخرین روز پاسخ TSETMC")
    tot_add = tot_ref = tot_skip = 0
    with requests.Session() as ses:
        for s in symbols:
            if s.get("ok", True) is False or not s.get("ins_code"):
                print(f"  {s['name']}: بدون ins_code — رد شد")
                continue
            t0 = time.time()
            try:
                res = collect_symbol(ses, conn, s["name"], s["ins_code"], args.days)
                tot_add += res["added"]; tot_ref += res["refreshed"]; tot_skip += res["skipped"]
                msg = (f"  {s['name']}: {res['added']} روز جدید"
                       + (f" + آخرین روز ({res['newest']}) به‌روزرسانی شد" if res["refreshed"] else "")
                       + f" | {res['skipped']} روز موجود دست‌نخورده"
                       + f" | حقیقی/حقوقی: {res['ct_days']} روز"
                       + f" — {time.time()-t0:.1f}s")
                print(msg)
            except Exception as e:
                print(f"  {s['name']}: خطا — {e}")
    # شمار کل بدون تکرار
    rows = conn.execute("SELECT COUNT(*) FROM history_daily").fetchone()[0]
    syms = conn.execute("SELECT COUNT(DISTINCT symbol) FROM history_daily").fetchone()[0]
    print(f"✓ این اجرا: {tot_add} روز جدید، {tot_ref} به‌روزرسانی آخرین روز، "
          f"{tot_skip} روز موجود رد شد | کل بانک: {rows} ردیف، {syms} نماد")
    # بانک محاسباتی — میانگین‌های ۵/۱۰/۲۰/۳۰ و شاخص‌ها «در لحظهٔ جمع‌آوری»
    # محاسبه و در history_computed.sqlite (جدا از بانک خام) ذخیره می‌شوند
    try:
        import history_dashboard
        t0 = time.time()
        res = history_dashboard.refresh_computed(ROOT)
        if res.get("ok"):
            print(f"✓ بانک محاسباتی: {res['symbols']} نماد ذخیره شد "
                  f"(history_computed.sqlite) — {time.time()-t0:.1f}s")
        else:
            print(f"بانک محاسباتی: خطا — {res.get('error')}")
    except Exception as e:
        print(f"بانک محاسباتی: خطا — {e}")


if __name__ == "__main__":
    main()
