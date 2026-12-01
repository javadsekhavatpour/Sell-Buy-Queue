#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""اسکریپت مجزای آزمایشی — تمام فیلدهای پاسخ tradersarena/histo-momentums → اکسل.

برای یک نماد و یک تاریخ، آدرس
    https://tradersarena.ir/{ins_code}/histo-momentums/{YYYYMMDD}
را با کوکی لاگین می‌گیرد و «همهٔ فیلدهایی که پاسخ می‌دهد» عیناً در اکسل می‌ریزد:

شیت‌ها:
  «همهٔ فیلدها»      — جدول آیتم‌ها با اجتماع همهٔ کلیدها (حتی اگر کلیدها بین آیتم‌ها فرق کنند)
  «ساختار پاسخ»      — هر مقدار تکی پاسخ با مسیر کاملش (برای پاسخ‌های تودرتو)
  «متن خام»          — عیناً متن پاسخ HTTP (اگر JSON نبود — مثلاً صفحهٔ لاگین)
  «گزارش»            — آدرس، وضعیت، تعداد آیتم‌ها، کلیدها، زمان

کوکی: خودکار از {root}/data/arena_cookie.txt (همان فایل دکمهٔ «↩ سابقهٔ دقیقه‌ای»
سرور) خوانده می‌شود؛ یا با --cookie / --cookie-file دستی بدهید.

مصرف:
    python arena_histo_to_xlsx.py                       # مثال خودتان: نماد بالا، امروز
    python arena_histo_to_xlsx.py --ins 67126881188552864 --date 20261201
    python arena_histo_to_xlsx.py --days 3              # سه روز اخیر — هر روز یک شیت
    python arena_histo_to_xlsx.py --cookie "arena_session=..." 
    python arena_histo_to_xlsx.py --from-file پاسخ.json # تست بدون شبکه

پیش‌نیاز: pip install openpyxl
خروجی: histo_{ins}_{date}.xlsx کنار همین اسکریپت (یا مسیر --out)
"""
import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = "https://tradersarena.ir"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")


def find_items(payload, depth: int = 0):
    """اولین لیستِ داده در پاسخ — در هر تودرتویی (مثل همان منطق سرور)."""
    if depth > 4:
        return None
    if isinstance(payload, list):
        return payload if payload else None
    if isinstance(payload, dict):
        for v in payload.values():
            if isinstance(v, list) and v:
                return v
        for v in payload.values():
            if isinstance(v, dict):
                r = find_items(v, depth + 1)
                if r:
                    return r
    return None


def xl_safe(v):
    """هر مقدار ناشناخته‌ای برای سلول اکسل قابل‌نوشتن شود."""
    if isinstance(v, (dict, list, tuple)):
        return json.dumps(v, ensure_ascii=False)[:500]
    if isinstance(v, int) and abs(v) > 2**53:   # اکسل فقط ۱۵ رقم معنادار — کد ۱۸ رقمی می‌شکند
        return str(v)
    if isinstance(v, str) and len(v) > 500:
        return v[:500] + "…"
    return v


def flatten(obj, path: str, out: list):
    """هر مقدار تکی پاسخ با مسیر کامل — شیت «ساختار پاسخ»."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            flatten(v, f"{path}.{k}" if path else str(k), out)
    elif isinstance(obj, list):
        if not obj:
            out.append([path or "(root)", "لیست خالی", ""])
            return
        out.append([path or "(root)", f"لیست ({len(obj)} آیتم)", "— عیناً در شیت «همهٔ فیلدها»"])
        for i, v in enumerate(obj[:50]):   # ۵۰ آیتم اول برای دیدن ساختار
            flatten(v, f"{path}[{i}]", out)
        if len(obj) > 50:
            out.append([f"{path}[50…{len(obj)-1}]", "…", "باقی آیتم‌ها در شیت «همهٔ فیلدها»"])
    else:
        out.append([path or "(root)", type(obj).__name__, xl_safe(obj)])


def load_cookie(args) -> str:
    if args.cookie:
        return args.cookie.strip()
    cf = Path(args.cookie_file) if args.cookie_file else \
        Path(args.root) / "data" / "arena_cookie.txt"
    if cf.exists():
        return cf.read_text(encoding="utf-8", errors="replace").strip()
    return ""


def fetch(ins: str, greg: str, cookie: str) -> tuple[str, str]:
    """(وضعیت، متن پاسخ) — وضعیت: ok / http{code} / exception"""
    url = f"{BASE}/{ins}/histo-momentums/{greg}"
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "X-Requested-With": "XMLHttpRequest",
        "Referer": f"{BASE}/",
        **({"Cookie": cookie} if cookie else {}),
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return "ok", resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", errors="replace")[:2000]
        except Exception:
            body = ""
        return f"HTTP {e.code}", body
    except Exception as e:
        return f"خطا: {type(e).__name__}", str(e)[:300]


def autowidth(ws):
    for col in ws.columns:
        w = max((len(str(c.value)) for c in col if c.value is not None), default=8)
        ws.column_dimensions[col[0].column_letter].width = min(max(w + 2, 9), 44)


def write_day(wb, greg: str, status: str, text: str, payload, single: bool) -> dict:
    """شیت‌های یک روز — خروجی: خلاصه برای گزارش."""
    tag = "" if single else f" {greg}"
    info = {"date": greg, "status": status, "items": 0, "keys": []}

    ws_i = wb.create_sheet(f"همهٔ فیلدها{tag}")
    ws_s = wb.create_sheet(f"ساختار پاسخ{tag}")
    ws_t = wb.create_sheet(f"متن خام{tag}")

    items = None
    if payload is not None:
        items = find_items(payload)
        # شیت ساختار — هر مقدار تکی با مسیر
        rows: list = []
        flatten(payload, "", rows)
        ws_s.append(["مسیر", "نوع", "مقدار"])
        for r in rows:
            ws_s.append([xl_safe(x) for x in r])
        autowidth(ws_s)

        if items:
            first = items[0]
            if isinstance(first, dict):
                keys: list = []
                for it in items:            # اجتماع کلیدها به ترتیب اولین دیده‌شدن
                    for k in it.keys() if isinstance(it, dict) else []:
                        if k not in keys:
                            keys.append(k)
                ws_i.append(keys)
                for it in items:
                    ws_i.append([xl_safe(it.get(k)) if isinstance(it, dict) else None
                                 for k in keys])
                info["keys"] = keys
            elif isinstance(first, (list, tuple)):
                ws_i.append([f"ستون {i+1}" for i in range(len(first))])
                for it in items:
                    vals = list(it) if isinstance(it, (list, tuple)) else [it]
                    ws_i.append([xl_safe(v) for v in vals])
                info["keys"] = [f"ستون {i+1}" for i in range(len(first))]
            else:
                ws_i.append(["مقدار"])
                for it in items:
                    ws_i.append([xl_safe(it)])
            info["items"] = len(items)
        autowidth(ws_i)

    # شیت متن خام — عیناً پاسخ؛ اگر JSON نبود (صفحهٔ لاگین) این تنها شاهد است
    ws_t.append([f"وضعیت HTTP: {status} — طول متن: {len(text)}"])
    for i in range(0, min(len(text), 60_000), 500):
        ws_t.append([text[i:i + 500]])
    autowidth(ws_t)
    return info


def main() -> int:
    ap = argparse.ArgumentParser(
        description="همهٔ فیلدهای پاسخ tradersarena/histo-momentums → اکسل",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ins", default="67126881188552864",
                    help="کد نماد tradersarena (پیش‌فرض: مثال شما)")
    ap.add_argument("--date", default=None,
                    help="تاریخ میلادی YYYYMMDD (پیش‌فرض: امروز)")
    ap.add_argument("--days", type=int, default=1,
                    help="از این تاریخ به عقب چند روز (پیش‌فرض ۱)")
    ap.add_argument("--cookie", default=None, help="کوکی لاگین tradersarena")
    ap.add_argument("--cookie-file", default=None,
                    help="فایل کوکی (پیش‌فرض: data/arena_cookie.txt کنار پروژه)")
    ap.add_argument("--root", default=str(HERE),
                    help="پوشهٔ TSE_Screener برای یافتن data/arena_cookie.txt")
    ap.add_argument("--out", default=None, help="مسیر فایل اکسل خروجی")
    ap.add_argument("--from-file", default=None,
                    help="به‌جای شبکه، پاسخ را از این فایل JSON بخوان (تست بدون کوکی)")
    args = ap.parse_args()

    try:
        from openpyxl import Workbook
    except ImportError:
        print("✗ کتابخانهٔ openpyxl نصب نیست — بزنید:  pip install openpyxl", file=sys.stderr)
        return 2

    cookie = load_cookie(args)
    if not cookie and not args.from_file:
        print("⚠ کوکیی پیدا نشد (data/arena_cookie.txt) — احتمالاً پاسخ ۴۰۱/صفحهٔ لاگین می‌شود؛ "
              "با --cookie بدهید یا فایل را بسازید")

    today = datetime.now()
    days = max(1, min(args.days, 10))
    dates = [(today - timedelta(days=k)).strftime("%Y%m%d")
             for k in range(days if not args.date else 0)]
    if args.date:
        d0 = datetime.strptime(args.date, "%Y%m%d")
        dates = [(d0 - timedelta(days=k)).strftime("%Y%m%d") for k in range(days)]

    out = Path(args.out) if args.out else \
        HERE / f"histo_{args.ins}_{dates[0]}.xlsx"

    wb = Workbook()
    wb.remove(wb.active)
    infos: list[dict] = []
    for greg in dates:
        if args.from_file:
            status, text = "از فایل", Path(args.from_file).read_text(
                encoding="utf-8", errors="replace")
        else:
            status, text = fetch(args.ins, greg, cookie)
        payload = None
        if status in ("ok", "از فایل") and text.lstrip().startswith(("{", "[")):
            try:
                payload = json.loads(text)
            except Exception:
                payload = None
        infos.append(write_day(wb, greg, status, text, payload, single=days == 1))
        i = infos[-1]
        print(f"• {greg}: {status} — {i['items']} آیتم"
              + (f"، کلیدها: {', '.join(map(str, i['keys'][:12]))}"
                 + ("…" if len(i["keys"]) > 12 else "") if i["keys"] else ""))

    # شیت گزارش — همه چیز برای ارسال به سازنده
    ws = wb.create_sheet("گزارش")
    ws.append(["اسکریپت آزمایشی — تمام فیلدهای پاسخ histo-momentums"])
    ws.append(["آدرس", f"{BASE}/{args.ins}/histo-momentums/{{تاریخ}}"])
    ws.append(["کد نماد (ins)", args.ins])
    ws.append(["زمان اجرا", datetime.now().strftime("%Y-%m-%d %H:%M:%S")])
    ws.append(["کوکی", (cookie[:10] + f"…({len(cookie)} کاراکتر)") if cookie else "بدون کوکی"])
    ws.append(["منبع", args.from_file or "شبکه"])
    ws.append([])
    ws.append(["تاریخ", "وضعیت HTTP", "تعداد آیتم", "کلیدها"])
    for i in infos:
        ws.append([i["date"], i["status"], i["items"], ", ".join(map(str, i["keys"]))])
    ws.append([])
    ws.append(["این فایل را برای سازنده بفرستید — با «کلیدها» نگاشت کامل بانک خام بسته می‌شود"])
    autowidth(ws)

    wb.save(out)
    print(f"✓ اکسل ذخیره شد: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
