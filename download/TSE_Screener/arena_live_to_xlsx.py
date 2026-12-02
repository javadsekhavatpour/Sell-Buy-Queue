#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""اسکریپت مجزای جمع‌آوری لحظه‌ای tradersarena → اکسل (همهٔ فیلدها).

مثال کاربر: https://tradersarena.ir/14079693677610396#momentums-pane

منابع (به ترتیب):
  ۱) /data/{ins}/info     — اسنپ‌شات لحظه‌ای کامل؛ عمومی و بدون لاگین ✓
  ۲) /data/{ins}/momentums — پنل مومنتوم‌های لحظه‌ای؛ فقط با کوکی لاگین

شیت‌های اکسل:
  «اسنپ‌شات لحظه‌ای»     — همهٔ فیلدهای /info (کلید، مقدار — هیچ فیلدی حذف نمی‌شود)
  «لحظه‌ای (زمان‌دار)»    — فقط حالت --watch: هر واکشی یک سطر؛ ستون‌ها = اجتماع همهٔ کلیدها
  «momentums (کوکی)»     — آیتم‌های momentums اگر کوکی معتبر بود
  «ساختار پاسخ»          — هر مقدار تکی با مسیر کامل
  «متن خام»              — عیناً متن پاسخ HTTP (حتی خطا/صفحهٔ لاگین)
  «گزارش»                — کد نماد، وضعیت هر endpoint، تعداد واکشی‌ها، زمان

کوکی: خودکار از data/arena_cookie.txt (همان فایل سرور) یا --cookie / --cookie-file.
بدون کوکی هم بخش /info کار می‌کند — سروری برای اجرا لازم نیست.

مصرف:
    python arena_live_to_xlsx.py --ins 14079693677610396
    python arena_live_to_xlsx.py --url "https://tradersarena.ir/14079693677610396#momentums-pane"
    python arena_live_to_xlsx.py --ins 14079693677610396 --watch 30        # هر ۳۰ ثانیه، تا Ctrl+C
    python arena_live_to_xlsx.py --ins 14079693677610396 --cookie "arena_session=..."
    python arena_live_to_xlsx.py --from-file پاسخ.json                      # تست بدون شبکه

پیش‌نیاز: pip install openpyxl
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")


def xl_safe(v):
    """هر مقدار برای سلول اکسل قابل‌نوشتن شود؛ کدهای ۱۷ رقمی متن می‌شوند."""
    if isinstance(v, (dict, list, tuple)):
        return json.dumps(v, ensure_ascii=False)[:500]
    if isinstance(v, int) and abs(v) > 2**53:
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
        out.append([path or "(root)", f"لیست ({len(obj)} آیتم)", "— عیناً در شیت آیتم‌ها"])
        for i, v in enumerate(obj[:50]):
            flatten(v, f"{path}[{i}]", out)
        if len(obj) > 50:
            out.append([f"{path}[50…{len(obj)-1}]", "…", "باقی آیتم‌ها"])
    else:
        out.append([path or "(root)", type(obj).__name__, xl_safe(obj)])


def find_items(payload):
    """اولین لیستِ داده در پاسخ — در هر تودرتویی."""
    def rec(o, d):
        if d > 4:
            return None
        if isinstance(o, list):
            return o or None
        if isinstance(o, dict):
            for v in o.values():
                if isinstance(v, list) and v:
                    return v
            for v in o.values():
                r = rec(v, d + 1)
                if r:
                    return r
        return None
    return rec(payload, 0)


def autowidth(ws):
    for col in ws.columns:
        w = max((len(str(c.value)) for c in col if c.value is not None), default=8)
        ws.column_dimensions[col[0].column_letter].width = min(max(w + 2, 9), 46)


def fetch(url: str, cookie: str, timeout: int = 15) -> tuple[str, str]:
    """(وضعیت، متن پاسخ)"""
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "X-Requested-With": "XMLHttpRequest",
        "Referer": "https://tradersarena.ir/",
        **({"Cookie": cookie} if cookie else {}),
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return "ok", resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", errors="replace")[:2000]
        except Exception:
            body = ""
        return f"HTTP {e.code}", body
    except Exception as e:
        return f"خطا: {type(e).__name__}", str(e)[:300]


def load_cookie(args) -> str:
    if args.cookie:
        return args.cookie.strip()
    cf = Path(args.cookie_file) if args.cookie_file else \
        Path(args.root) / "data" / "arena_cookie.txt"
    if cf.exists():
        return cf.read_text(encoding="utf-8", errors="replace").strip()
    return ""


def ins_from_arg(args) -> str:
    if args.ins:
        return args.ins.strip()
    m = re.search(r"/(\d{6,})", args.url or "")
    return m.group(1) if m else ""


def json_of(text: str):
    if text.lstrip().startswith(("{", "[")):
        try:
            return json.loads(text)
        except Exception:
            return None
    return None


def items_sheet(wb, items, title):
    """شیت جدولی از آیتم‌ها با اجتماع همهٔ کلیدها."""
    ws = wb.create_sheet(title)
    first = items[0]
    if isinstance(first, dict):
        keys: list = []
        for it in items:
            for k in (it.keys() if isinstance(it, dict) else []):
                if k not in keys:
                    keys.append(k)
        ws.append(keys)
        for it in items:
            ws.append([xl_safe(it.get(k)) if isinstance(it, dict) else None for k in keys])
    elif isinstance(first, (list, tuple)):
        ws.append([f"ستون {i+1}" for i in range(len(first))])
        for it in items:
            ws.append([xl_safe(v) for v in (it if isinstance(it, (list, tuple)) else [it])])
    else:
        ws.append(["مقدار"])
        for it in items:
            ws.append([xl_safe(it)])
    autowidth(ws)
    return ws


def main() -> int:
    ap = argparse.ArgumentParser(
        description="جمع‌آوری لحظه‌ای tradersarena → اکسل با همهٔ فیلدها",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ins", default="14079693677610396",
                    help="کد نماد tradersarena (پیش‌فرض: مثال شما)")
    ap.add_argument("--url", default=None,
                    help="نشانی صفحهٔ نماد — کد نماد از خودش برداشته می‌شود")
    ap.add_argument("--cookie", default=None, help="کوکی لاگین tradersarena")
    ap.add_argument("--cookie-file", default=None,
                    help="فایل کوکی (پیش‌فرض: data/arena_cookie.txt کنار پروژه)")
    ap.add_argument("--root", default=str(HERE),
                    help="پوشهٔ TSE_Screener برای یافتن data/arena_cookie.txt")
    ap.add_argument("--watch", type=int, default=0,
                    help="حالت جمع‌آوری پیوسته: هر N ثانیه یک واکشی (حداقل ۵) تا Ctrl+C")
    ap.add_argument("--out", default=None, help="مسیر فایل اکسل خروجی")
    ap.add_argument("--from-file", default=None,
                    help="به‌جای شبکه، اسنپ‌شات /info را از این فایل JSON بخوان")
    args = ap.parse_args()

    try:
        from openpyxl import Workbook
    except ImportError:
        print("✗ کتابخانهٔ openpyxl نصب نیست — بزنید:  pip install openpyxl", file=sys.stderr)
        return 2

    ins = ins_from_arg(args)
    if not ins:
        print("✗ کد نماد پیدا نشد --ins/--url را بدهید", file=sys.stderr)
        return 2

    cookie = load_cookie(args)
    out = Path(args.out) if args.out else \
        HERE / f"live_{ins}{'_watch' if args.watch else ''}.xlsx"

    wb = Workbook()
    wb.remove(wb.active)
    report: list[list] = [
        ["اسکریپت مجزای جمع‌آوری لحظه‌ای tradersarena"],
        ["کد نماد (ins)", ins],
        ["زمان اجرا", datetime.now().strftime("%Y-%m-%d %H:%M:%S")],
        ["کوکی", (cookie[:10] + f"…({len(cookie)} کاراکتر)") if cookie else "بدون کوکی"],
        ["منبع", args.from_file or "شبکه"],
        [],
        ["endpoint", "وضعیت", "نتیجه"],
    ]

    def one_cycle(cycle: int):
        """یک واکشی کامل: /info (+ momentums اگر کوکی) → شیت‌ها؛ برمی‌گرداند وضعیت."""
        # ۱) اسنپ‌شات لحظه‌ای — عمومی، بدون لاگین
        if args.from_file:
            status, text = "از فایل", Path(args.from_file).read_text(
                encoding="utf-8", errors="replace")
        else:
            status, text = fetch(f"https://tradersarena.ir/data/{ins}/info", cookie)
        payload = json_of(text)
        if payload is not None:
            if cycle == 0:
                ws_kv = wb.create_sheet(f"اسنپ‌شات لحظه‌ای")
                for k, v in payload.items():
                    ws_kv.append([str(k), xl_safe(v)])
                autowidth(ws_kv)
                ws_fl = wb.create_sheet(f"ساختار پاسخ")
                rows: list = []
                flatten(payload, "", rows)
                ws_fl.append(["مسیر", "نوع", "مقدار"])
                for r in rows:
                    ws_fl.append([xl_safe(x) for x in r])
                autowidth(ws_fl)
            # حالت پیوسته: هر اسنپ‌شات یک سطر زمان‌دار
            if args.watch:
                ws_t = wb[f"لحظه‌ای (زمان‌دار)"] if "لحظه‌ای (زمان‌دار)" in wb.sheetnames \
                    else wb.create_sheet("لحظه‌ای (زمان‌دار)")
                keys = list(payload.keys())
                if ws_t.max_row == 1 and not ws_t["A1"].value:
                    ws_t.append(["fetch_time"] + keys)
                ws_t.append([datetime.now().strftime("%H:%M:%S")]
                            + [xl_safe(payload.get(k)) for k in keys])
                autowidth(ws_t)
            # ۲) momentums — فقط با کوکی لاگین
            if cycle == 0:
                st_m, txt_m = ("—", "") if not cookie else (
                    fetch(f"https://tradersarena.ir/data/{ins}/momentums", cookie))
                pay_m = json_of(txt_m) if st_m == "ok" else None
                items = find_items(pay_m) if pay_m is not None else None
                report.append([f"/data/{ins}/info", status,
                               f"{len(payload)} فیلد" if isinstance(payload, dict) else "پاسخ"])
                if cookie:
                    report.append([f"/data/{ins}/momentums", st_m,
                                   f"{len(items)} آیتم" if items else "بدون آیتم/دسترسی"])
                if items:
                    items_sheet(wb, items, "momentums (کوکی)")
            # متن خام فقط چرخهٔ اول — در حالت پیوسته شیت انباشته نشود
            if cycle == 0:
                ws_raw = wb.create_sheet("متن خام")
                ws_raw.append([f"وضعیت HTTP: {status} — طول متن: {len(text)}"])
                for i in range(0, min(len(text), 60_000), 500):
                    ws_raw.append([text[i:i + 500]])
                autowidth(ws_raw)
        else:
            report.append([f"/data/{ins}/info", status, "JSON نیست" +
                           (" — صفحهٔ لاگین/خطا" if text.lstrip().startswith("<") else "")])
            if cycle == 0:
                ws_raw = wb.create_sheet("متن خام")
                ws_raw.append([f"وضعیت HTTP: {status} — طول متن: {len(text)}"])
                for i in range(0, min(len(text), 60_000), 500):
                    ws_raw.append([text[i:i + 500]])
                autowidth(ws_raw)
        return status

    try:
        if args.watch:
            iv = max(args.watch, 5)
            print(f"حالت پیوسته — هر {iv} ثانیه یک واکشی؛ توقف: Ctrl+C — خروجی: {out}")
            c = 0
            while True:
                st = one_cycle(c)
                wb.save(out)
                print(f"  {datetime.now().strftime('%H:%M:%S')} واکشی {c+1}: {st} ✓ ذخیره شد")
                c += 1
                report.append(["چرخه", str(c), f"آخرین وضعیت {st}"])
                time.sleep(iv)
        else:
            st = one_cycle(0)
            print(f"وضعیت /info: {st}")
    except KeyboardInterrupt:
        print("\n⏹ توقف — فایل ذخیره شد")

    ws_r = wb.create_sheet("گزارش")
    for r in report:
        ws_r.append(r)
    ws_r.append([])
    ws_r.append(["«اسنپ‌شات لحظه‌ای» همهٔ فیلدهای /data/{ins}/info است — بدون کوکی. "
                 "این فایل را برای سازنده بفرستید تا نگاشت به بانک خام بسته شود"])
    autowidth(ws_r)
    wb.save(out)
    print(f"✓ اکسل ذخیره شد: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
