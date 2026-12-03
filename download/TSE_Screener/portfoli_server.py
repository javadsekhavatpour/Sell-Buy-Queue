#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
portfoli_server.py — سرور لایو داشبورد «portfoli»

داشبورد را باز می‌کند و داده را مستقیم از بانک‌های خام (data/raw/raw_*.sqlite)
به‌صورت زنده می‌خواند؛ صفحه هر ۳۰ ثانیه یک بار خودش را تازه می‌کند (بدون رفرش صفحه).

اجرا (فایل را داخل ریشهٔ TSE_Screener کپی کنید، کنار portfoli.html):
    python portfoli_server.py                ← http://localhost:8017
    python portfoli_server.py --port 8080
    python portfoli_server.py --root مسیر/دیگر/TSE_Screener   (پیش‌فرض: پوشهٔ همین فایل)

نکته: در حالت لایو نیازی به export_portfoli_data.py نیست؛ همان موتور ساخت داده
(export_portfoli_data.build_payload) در هر درخواست مستقیم از sqlite می‌خواند.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import threading
import urllib.parse
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import export_portfoli_data as exp  # noqa: E402  (هم‌پوشان با این فایل)

DEFAULT_PORT = 8017

HISTORY_SQL = """
CREATE TABLE IF NOT EXISTS computed_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    saved_at TEXT NOT NULL,
    date_jalali TEXT NOT NULL,
    fetch_hms TEXT NOT NULL,
    symbol TEXT NOT NULL,
    payload TEXT NOT NULL,
    UNIQUE(symbol, date_jalali, fetch_hms)
)
"""


def save_history(payload: dict, root: Path) -> int:
    """ذخیرهٔ سطرهای محاسبه‌شده در data/raw/portfoli_history.sqlite (بدون تکرار).

    هر بار که داشبورد داده می‌گیرد، اگر نمونهٔ تازه‌ای در بانک خام باشد، نسخهٔ
    محاسبه‌شدهٔ کامل آن (همهٔ شاخص‌های مشتق) اینجا بایگانی می‌شود تا بعداً برای
    شبیه‌سازی و مرور در دسترس باشد.
    """
    hist = root / "data" / "raw" / "portfoli_history.sqlite"
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    con = sqlite3.connect(str(hist))
    added = 0
    try:
        con.execute(HISTORY_SQL)
        for r in payload.get("rows", []):
            if not r.get("date_jalali") or not r.get("fetch_hms"):
                continue
            cur = con.execute(
                "INSERT OR IGNORE INTO computed_samples "
                "(saved_at, date_jalali, fetch_hms, symbol, payload) VALUES (?,?,?,?,?)",
                (now, str(r["date_jalali"]), str(r["fetch_hms"]), str(r["symbol"]),
                 json.dumps(r, ensure_ascii=False)))
            added += cur.rowcount
        con.commit()
    finally:
        con.close()
    return added


def history_summary(root: Path) -> dict:
    """خلاصهٔ بایگانی محاسبات — تاریخ‌ها، تعداد نمونه‌ها و بازهٔ زمانی هر روز."""
    hist = root / "data" / "raw" / "portfoli_history.sqlite"
    if not hist.exists():
        return {"dates": []}
    con = sqlite3.connect(str(hist))
    try:
        rs = con.execute(
            "SELECT date_jalali, COUNT(*), COUNT(DISTINCT fetch_hms), "
            "MIN(fetch_hms), MAX(fetch_hms) FROM computed_samples "
            "GROUP BY date_jalali ORDER BY date_jalali"
        ).fetchall()
    finally:
        con.close()
    return {"dates": [{"date_jalali": d, "samples": n, "ticks": t,
                       "first": f, "last": l} for d, n, t, f, l in rs]}


def _norm_date(s: str | None) -> str | None:
    """نرمال‌سازی تاریخ شمسی: 1405-08-30 و 1405/8/30 → 1405/08/30."""
    s = (s or "").strip().replace("-", "/").replace(".", "/")
    if not s:
        return None
    parts = s.split("/")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return f"{parts[0]}/{int(parts[1]):02d}/{int(parts[2]):02d}"
    return s


def _symbol_best_day(root: Path, symbol: str) -> str | None:
    """آخرین روزِ «پرنمونه»ٔ خودِ نماد — برای بازپخش تک‌نمادِ بدون تاریخِ صریح.

    روزی با ≥۱۰ نمونه ترجیح دارد؛ وگرنه آخرین روزِ دارای نمونه. بدون این،
    بازپخش تک‌نماد به تاریخِ «بیشینهٔ کل بانک‌ها» می‌افتاد که برای نمادی که
    جمع‌آوری‌اش روزی متوقف مانده (اهرم/دابور) یا همان روز فقط ۲-۳ نمونه دارد
    (رانیز) → «اطلاعات ندارد» (گزارش مکرر کاربر — رفع نهایی).
    """
    db = root / "data" / "raw" / f"raw_{symbol}.sqlite"
    if not db.exists():
        return None
    con = sqlite3.connect(str(db))
    try:
        rs = con.execute("SELECT date_jalali, COUNT(*) FROM raw_snapshots "
                         "GROUP BY date_jalali ORDER BY date_jalali").fetchall()
    except sqlite3.Error:
        return None
    finally:
        con.close()
    good = [d for d, n in rs if d and n >= 10]
    any_day = [d for d, n in rs if d]
    return (good or any_day or [None])[-1]


# ستون‌های بانک خام — برای ساخت بانکِ نمادهای بدون بانک از جمع‌آوری tradersarena
_RAW_COLS = ("fetch_time", "fetch_hms", "date_jalali", "symbol", "ins_code",
             "api_date", "api_last_trade_time", "api_symbol_status",
             "pl", "pc", "pf", "py", "pmax", "pmin", "tvol", "tval", "tno",
             "pd1", "qd1", "zd1", "pd2", "qd2", "zd2", "pd3", "qd3", "zd3",
             "pd4", "qd4", "zd4", "pd5", "qd5", "zd5",
             "po1", "qo1", "zo1", "po2", "qo2", "zo2", "po3", "qo3", "zo3",
             "po4", "qo4", "zo4", "po5", "qo5", "zo5",
             "buy_i_volume", "sell_i_volume", "buy_n_volume", "sell_n_volume",
             "buy_counti", "sell_counti", "buy_countn", "sell_countn",
             "plc", "plp", "pcc", "pcp")

# جدول یکسان برای نمونه‌گیر لحظه‌ای و backfill ابتدای روز
_RAW_DDL = ("CREATE TABLE IF NOT EXISTS raw_snapshots (id INTEGER PRIMARY KEY "
            "AUTOINCREMENT, " + ", ".join(
                f"{c} {'REAL' if c in ('plp', 'pcp') else 'TEXT' if c in (
                    'fetch_time', 'fetch_hms', 'date_jalali', 'symbol', 'ins_code',
                    'api_date', 'api_last_trade_time', 'api_symbol_status') else 'INTEGER'}"
                for c in _RAW_COLS) + ")")


def _hms_of(h: int) -> str:
    """hEven عددی HHMMSS → «09:00:44»."""
    return f"{h // 10000:02d}:{(h // 100) % 100:02d}:{h % 100:02d}"

# نمونه‌گیرهای زندهٔ tradersarena — {نماد: {running, samples, last, stop}}
_ARENA_SAMPLERS: dict = {}

# ── کلید خاموش/روشن جمع‌آوری لحظه‌ای tradersarena (تصمیم کاربر) ──
# «پروژه جمع‌آوری اطلاعات لحظه‌ای در داشبورد پرتفوی فعلاً متوقف می‌کنم …
#  بانک‌های raw فقط توسط raw_collector ساخته شود» — با False، مسیرهای
# /api/arena_collect و /api/pf_backfill_today و /api/arena_history پیام
# «خاموش» می‌دهند و autosync فقط سابقهٔ روزانهٔ TSETMC (history.sqlite) را
# پر می‌کند، نه بانک‌های raw. برای بازگشت جمع‌آوری لحظه‌ای: True کنید.
ARENA_COLLECT_ENABLED = False


def _raw_collector_cfg(root: Path) -> tuple[dict, Path]:
    """خواندن config/symbols.json — (دادهٔ کامل، مسیر فایل) برای چک/افزودن."""
    f = root / "config" / "symbols.json"
    try:
        return json.loads(f.read_text(encoding="utf-8")), f
    except Exception:
        return {"symbols": []}, f


def _raw_check(root: Path) -> dict:
    """چک سادهٔ داشبورد پرتفوی با raw_collector (تصمیم کاربر):
    هر نماد پرتفوی که در symbols.json نیست (یا بی‌کد است) → همین‌جا با کد
    نمادش اضافه می‌شود؛ raw_collector کانفیگ را هر دوره تازه می‌خواند و در
    دورهٔ بعدی جمع‌آوری‌اش را شروع می‌کند — بدون ری‌استارت لازم. خروجی وضعیت
    فرایند جمع‌آور هم می‌دهد (فایل PID از خودِ raw_collector)."""
    cfg, cf = _raw_collector_cfg(root)
    syms = cfg.get("symbols", [])
    have = {_fa_norm(s.get("name") or ""): s for s in syms if s.get("name")}
    added, need_ins, present = [], [], []
    for it in _pf_items(root):
        name = (it.get("name") or "").strip()
        if not name:
            continue
        key = _fa_norm(name)
        if key in have and (have[key].get("ins_code") or it.get("ins")):
            if key in have and it.get("ins") and not have[key].get("ins_code"):
                have[key]["ins_code"] = str(it["ins"])   # بی‌کد بود → کد پرتفوی
                if name not in added:
                    added.append(name)
            else:
                present.append(name)
            continue
        ins = (it.get("ins") or "").strip() or _arena_resolve_ins(root, name) or ""
        if not ins:
            need_ins.append(name)
            continue
        tmpl = next((s for s in syms if s.get("trading_hours")), {})
        entry = {"name": name, "ticker": name, "ins_code": str(ins),
                 "market_type": tmpl.get("market_type", "stock"),
                 "market_label": tmpl.get("market_label", "سهام عادی"),
                 "trading_hours": tmpl.get("trading_hours")
                 or {"pre_open": ["08:45", "09:00"], "continuous": ["09:00", "12:30"]}}
        syms.append(entry)
        have[key] = entry
        added.append(name)
    if added:
        try:
            cfg["symbols"] = syms
            cf.parent.mkdir(parents=True, exist_ok=True)
            cf.write_text(json.dumps(cfg, ensure_ascii=False, indent=1),
                          encoding="utf-8")
        except Exception as e:
            return {"ok": False, "error": f"نوشتن symbols.json نشد: {e}"}
    return {"ok": True, "added": added, "present": present, "need_ins": need_ins,
            "raw_names": [s.get("name") for s in syms if s.get("name")],
            "raw_running": _raw_collector_pid(root) is not None,
            "note": ("raw_collector کانفیگ را هر دوره تازه می‌خواند — نمادهای "
                     "تازه در دورهٔ بعدی (~۳۰ ثانیه) جمع می‌شوند؛ ری‌استارت فقط "
                     "اگر فرایند اصلاً روشن نیست یا وضعیتش خراب است لازم است")}


def _raw_collector_pid(root: Path) -> int | None:
    """PID فرایند raw_collector از فایل PID — اگر زنده بود، وگرنه None."""
    try:
        pid = int((root / "data" / "raw_collector.pid").read_text().strip())
    except Exception:
        return None
    if sys.platform == "win32":
        try:
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED
            if h:
                ctypes.windll.kernel32.CloseHandle(h)
                return pid
            return None
        except Exception:
            return None
    try:
        os.kill(pid, 0)   # زنده؟
        return pid
    except (ProcessLookupError, PermissionError, OSError):
        return None


def _raw_restart(root: Path) -> dict:
    """بستن فرایند raw_collector با PID و اجرای دوبارهٔ مستقل (جدا از سرور).

    خواست کاربر: «دکمهٔ ریستارت Raw_collector فعال شود برای جمع‌آوری از این
    ساعت و تاریخ به بعد». لاگ فرایند جدید → data/raw_collector.log؛ فایل PID
    را خودِ raw_collector می‌نویسد (اول اجرا) و هنگام پایان پاک می‌کند.
    """
    import subprocess
    import time as _t
    old = _raw_collector_pid(root)
    killed = None
    if old is not None:
        try:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/F", "/PID", str(old)],
                               capture_output=True, timeout=15)
            else:
                os.kill(old, 15)   # SIGTERM — خروج تمیز با finally خودش
            killed = old
            _t.sleep(1.5)
        except Exception:
            pass
    else:
        # بدون فایل PID — روی POSIX می‌شود با pkill پیدا کرد؛ روی ویندوز نه
        if sys.platform != "win32":
            try:
                subprocess.run(["pkill", "-f", "raw_collector.py"],
                               capture_output=True, timeout=15)
                killed = -1   # با pkill — PID دقیق نامعلوم
                _t.sleep(1.5)
            except Exception:
                pass
    scr = root / "raw_collector.py"
    if not scr.exists():
        return {"ok": False, "killed": killed,
                "error": f"raw_collector.py در ریشهٔ «{root}» نیست — اجرای دوباره ممکن نشد"}
    logf = (root / "data" / "raw_collector.log").open("ab")
    kw = {"cwd": str(root), "stdout": logf, "stderr": subprocess.STDOUT}
    if sys.platform == "win32":
        kw["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True   # مستقل از سرور — با بستن سرور نمی‌میرد
    try:
        pr = subprocess.Popen([sys.executable, str(scr)], **kw)
    except Exception as e:
        logf.close()
        return {"ok": False, "killed": killed,
                "error": f"اجرای دوبارهٔ raw_collector نشد: {e}"}
    _t.sleep(1.5)
    alive = _raw_collector_pid(root) is not None or pr.poll() is None
    return {"ok": True, "killed": killed, "new_pid": pr.pid, "alive": alive,
            "log": "data/raw_collector.log",
            "note": "جمع‌آوری نمادهای symbols.json از همین ساعت به بعد — "
                    "دقیقه‌های قبل از راه‌اندازی بانک ندارد"}


def _ins_cache_put(cf: Path, cache: dict, name: str, ins: str) -> None:
    """ثبت کد نماد در کش data/ins_codes.json — دفعهٔ بعد بدون شبکه."""
    try:
        cache[name] = {"ins_code": str(ins), "ts": int(time.time())}
        cf.parent.mkdir(parents=True, exist_ok=True)
        cf.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass


def _pf_items(root: Path) -> list[dict]:
    """نمادهای پرتفوی از ui_state.json — به ترتیب وزن نزولی (مثل ترتیب جداول)."""
    f = root / "data" / "ui_state.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except Exception:
        return []
    items = ((data or {}).get("pf") or {}).get("items") or []
    out: list[dict] = []
    for it in items:
        if isinstance(it, dict) and (it.get("name") or "").strip():
            out.append({"name": it["name"].strip(), "ins": (it.get("ins") or "").strip(),
                        "weight": it.get("weight") or 0})
    out.sort(key=lambda x: -(x["weight"] or 0))
    return out


def _pf_symbol_names(root: Path) -> list[str]:
    return [it["name"] for it in _pf_items(root)]


# ── همگام‌سازی خودکار پرتفوی (خواست کاربر: بدون دکمه، از TSETMC آنلاین) ──
# روش tradersarena به خواست کاربر کنار گذاشته شد؛ فقط TSETMC.
_PF_SYNC_EVENT = threading.Event()
_PF_SYNC_STATE: dict = {"last_fp": None, "last_result": None, "error": None}


def _pf_fingerprint(root: Path) -> str:
    return json.dumps([[i["name"], i["ins"]] for i in _pf_items(root)],
                      ensure_ascii=False)


def _invalidate_computed(root: Path) -> None:
    """کش محاسباتی /history را کهنه کن — بدون حذف فایل (سازگار با ویندوز):
    source_rows را -1 می‌گذاریم تا load_computed آن را «ناهم‌رو با بانک خام»
    ببیند و بار بعدی /history از بانک خام بازمحاسبه و ذخیره کند."""
    cdb = root / "data" / "raw" / "history_computed.sqlite"
    if not cdb.exists():
        return
    try:
        con = sqlite3.connect(str(cdb), timeout=3)
        con.execute("CREATE TABLE IF NOT EXISTS computed_meta "
                    "(k TEXT PRIMARY KEY, v TEXT)")
        con.execute("INSERT OR REPLACE INTO computed_meta (k, v) "
                    "VALUES ('source_rows', '-1')")
        con.commit()
        con.close()
    except sqlite3.Error:
        pass


def _pf_autosync(root: Path) -> dict:
    """یک پاس همگام‌سازی خودکار پرتفوی با بانک‌ها — هیچ دکمه‌ای لازم نیست.

    برای هر نماد پرتفوی: کد نماد از فیلد/کش/پیکربندی/جستجوی TSETMC →
    ۱) سابقهٔ روزانهٔ ۴۰۰ روزه از TSETMC در history.sqlite (کفِ ۳۰ روز پوشیده است)
    ۲) شروع نمونه‌گیر لحظه‌ای (هر ~۳۰ ثانیه → raw_نماد.sqlite)
    نمادهای حذف‌شده از پرتفوی → توقف نمونه‌گیرشان.
    """
    import requests as _rq
    import history_collector as hc
    items = _pf_items(root)
    log: list[str] = []
    started: list[str] = []
    hist_ok = 0
    conn = hc.init_db(root / "data" / "raw" / "history.sqlite")
    try:
        with _rq.Session() as ses:
            for it in items:
                name, ins = it["name"], it.get("ins") or ""
                if not ins:
                    ins = _arena_resolve_ins(root, name) or ""
                if not ins:
                    log.append(f"✗ {name}: کد نماد پیدا نشد — فیلد «کد نماد» پرتفوی")
                    continue
                try:
                    res = hc.collect_symbol(ses, conn, name, str(ins), 400)
                    hist_ok += 1
                    log.append(f"✓ {name}: سابقهٔ +{res.get('added')} روز "
                               f"(تا {res.get('newest') or '?'})")
                except Exception as e:
                    log.append(f"✗ {name}: سابقه — {str(e)[:100]}")
                st = _ARENA_SAMPLERS.get(name)
                if not ARENA_COLLECT_ENABLED:
                    continue   # بانک‌های raw فقط از raw_collector — تصمیم کاربر
                if not (st and st.get("running") and not st.get("stop")):
                    threading.Thread(target=_arena_sampler,
                                     args=(root, name, str(ins), 30),
                                     daemon=True, name=f"arena-{name}").start()
                    started.append(name)
                    log.append(f"▶ {name}: نمونه‌گیر لحظه‌ای شروع شد (هر ~۳۰ ثانیه؛ "
                               "در جلسهٔ معاملاتی زنده پر می‌شود)")
        pf_names = {i["name"] for i in items}
        for nm, st in _ARENA_SAMPLERS.items():
            if nm not in pf_names and st.get("running") and not st.get("stop"):
                st["stop"] = True
                log.append(f"⏹ {nm}: از پرتفوی حذف شده — نمونه‌گیر متوقف شد")
    finally:
        conn.close()
    if hist_ok:
        _invalidate_computed(root)   # /history بار بعد از خام بازمحاسبه می‌کند
    return {"ok": True, "collected": hist_ok, "samplers_started": started, "log": log}


def _pf_autosync_worker(root: Path) -> None:
    """حلقهٔ پس‌زمینه — در استارت سرور یک‌بار، و بعد از هر تغییر پرتفوی."""
    import time as _t
    _PF_SYNC_STATE["beat"] = "worker started"
    while True:
        _PF_SYNC_STATE["beat"] = "waiting for event"
        _PF_SYNC_EVENT.wait()
        _PF_SYNC_STATE["beat"] = "woken — debounce 4s"
        _PF_SYNC_EVENT.clear()
        _t.sleep(4)            # debounce — دنبالهٔ تغییرات UI جمع شود
        try:
            fp = _pf_fingerprint(root)
            _PF_SYNC_STATE["beat"] = f"fp={fp[:60]}"
            if fp == _PF_SYNC_STATE.get("last_fp"):
                continue       # تغییری در پرتفوی نیست — رد
            out = _pf_autosync(root)
            _PF_SYNC_STATE["last_fp"] = fp
            _PF_SYNC_STATE["last_result"] = out
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with open(root / "data" / "pf_autosync.log", "a", encoding="utf-8") as f:
                f.write(f"── {ts} ──\n" + "\n".join(out["log"]) + "\n")
        except Exception as e:   # هیچ‌وقت نمیرد — خطا در state و ادامه
            _PF_SYNC_STATE["error"] = f"{type(e).__name__}: {e}"


def _start_pf_autosync(root: Path) -> None:
    """استارت کارگر همگام‌سازی + یک اجرا در راه‌اندازی سرور."""
    threading.Thread(target=_pf_autosync_worker, args=(root,),
                     daemon=True, name="pf-autosync").start()
    _PF_SYNC_EVENT.set()   # اولین اجرا — بعد از تغییر پرتفوی هم دوباره set می‌شود


def _fa_norm(s: str) -> str:
    """یکسان‌سازی نویسه‌های عربی/فارسی برای مقایسهٔ نام نماد.

    عنوان رسمی بسیاری از نمادها در TSETMC با «ك/ي» عربی است (مثل «اسیاتك»)
    در حالی که کاربر «ک/ی» فارسی می‌نویسد — بدون این یکسان‌سازی، تطبیق
    نتیجهٔ جستجو شکست می‌خورد و «کد نماد پیدا نشد» می‌دهد.
    """
    return ((s or "").replace("ي", "ی").replace("ك", "ک").replace("ة", "ه")
            .replace("\u200c", "").strip().lower())


def _arena_resolve_ins(root: Path, name: str) -> str | None:
    """ins_code نماد را از چند منبع پیدا می‌کند (نمادهای تازهٔ پرتفوی مثل فکور):

    ۱) کش data/ins_codes.json  ۲) config/symbols.json  ۳) جستجوی آنلاین TSETMC
    (searchapi — از داخل ایران باز می‌شود). ناموفق → None؛ کاربر می‌تواند کد را
    دستی در فیلد «کد نماد» پرتفوی وارد کند و دکمهٔ جمع‌آوری آن را می‌فرستد.
    """
    import time
    name = (name or "").strip()
    if not name:
        return None
    cf = root / "data" / "ins_codes.json"
    cache: dict = {}
    try:
        cache = json.loads(cf.read_text(encoding="utf-8")) if cf.exists() else {}
        hit = cache.get(name)
        if hit and hit.get("ins_code"):
            return str(hit["ins_code"])
    except Exception:
        cache = {}
    try:   # ۲) پیکربندی پروژه
        cfg = json.loads((root / "config" / "symbols.json").read_text(encoding="utf-8"))["symbols"]
        s = next((x for x in cfg if x.get("name") == name and x.get("ins_code")), None)
        if s:
            _ins_cache_put(cf, cache, name, str(s["ins_code"]))
            return str(s["ins_code"])
    except Exception:
        pass
    try:   # ۳) جستجوی آنلاین TSETMC — اولین نتیجهٔ هم‌نام
        import urllib.request as _ur
        q = urllib.parse.quote(name)
        url = ("https://searchapi.tsetmc.com/api/Search/GetSecuritiesSearch"
               f"?sai=0&ftrt=0&t=0&q={q}")
        req = _ur.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with _ur.urlopen(req, timeout=10) as r:
            d = json.loads(r.read().decode("utf-8"))
        lst = d.get("instrumentList") or d.get("data") or []
        for it in lst:
            ins = str(it.get("insCode") or it.get("inscode") or "")
            nm = str(it.get("lVal18AFC") or it.get("lVal18")
                     or it.get("lVal30") or it.get("title") or "")
            # مقایسه با یکسان‌سازی ك/ک و ي/ی — عنوان رسمی اسیاتک و مشابه‌ها
            # در TSETMC با «ك» عربی است و بدون این، تطبیق شکست می‌خورد
            if ins and (_fa_norm(name) in _fa_norm(nm) or _fa_norm(nm) in _fa_norm(name)):
                _ins_cache_put(cf, cache, name, ins)
                return ins
    except Exception:
        pass
    return None


def _arena_sampler(root: Path, name: str, ins_code: str, interval: int) -> None:
    """حلقهٔ نمونه‌گیری لحظه‌ای tradersarena → درج در بانک خامِ نماد.

    با هر نتیجهٔ تازه (تاریخ+ساعت متفاوت) یک سطر به raw_snapshots اضافه می‌شود؛
    نتیجهٔ تکراری رد می‌شود. از فریم بعد، بازپخش و جدول لایو همان نماد از همین
    بانک تغذیه می‌شوند (اهرم/دابور — نمادهای بدون جمع‌آور).
    """
    import time as _t
    db = root / "data" / "raw" / f"raw_{name}.sqlite"
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db), check_same_thread=False)
    con.execute(_RAW_DDL)
    con.commit()
    st = _ARENA_SAMPLERS.setdefault(name, {"running": True, "samples": 0,
                                           "last": None, "stop": False})
    # آخرین (تاریخ، ساعت) بانک — تا بعد از ری‌استارت سرور، همان اسنپ‌شاتِ
    # بسته‌بازار دوباره درج نشود
    try:
        r0 = con.execute("SELECT date_jalali, fetch_hms FROM raw_snapshots "
                         "ORDER BY id DESC LIMIT 1").fetchone()
        last_key = (r0[0], r0[1] or "") if r0 else None
    except sqlite3.Error:
        last_key = None
    tick = 0
    try:
        while not st.get("stop"):
            row = exp._arena_row(ins_code, name)
            if row and row.get("date_jalali"):
                key = (row["date_jalali"], row.get("fetch_hms") or "")
                if key != last_key:
                    qs = ",".join("?" * len(_RAW_COLS))
                    con.execute(f"INSERT INTO raw_snapshots ({','.join(_RAW_COLS)}) "
                                f"VALUES ({qs})", [row.get(c) for c in _RAW_COLS])
                    con.commit()
                    st["samples"] += 1
                    st["last"] = f"{key[0]} — {key[1]}"
                    last_key = key
            tick += 1
            # روش tradersarena به خواست کاربر کنار گذاشته شد — دقیقه‌های گذشته
            # فقط با دکمهٔ دستی «↩ پرکردن سابقهٔ دقیقه‌ای»؛ نمونه‌گیر فقط لحظه‌ای می‌گیرد
            _t.sleep(interval)
    finally:
        con.close()
        st["running"] = False


def _pf_backfill_today(root: Path, name: str, ins_code: str, force: bool = False) -> dict:
    """پرکردن بانک خامِ نماد از ابتدای روز تا الان — بدون لاگین (خواست کاربر).

    از دو API عمومی TSETMC (کشف‌شده از باندل SPA):
      • Trade/GetTradeIntraDay/{ins} — هر دقیقهٔ معامله: باز/بیشینه/کمینه/بسته/حجم
        (volume دقیقه‌ای است — جمعش ≈ حجم کل روز؛ اینجا تجمعی می‌شود مثل tvol)
      • BestLimits/GetBestLimitsLastDayHistory/{ins} — دفتر سفارش‌ها با timestamp؛
        نزدیک‌ترین snapshot قبل از هر دقیقه → ۵ ردیف خرید/فروش همان دقیقه
    از اسنپ‌شات لحظه‌ای tradersarena هم فقط دیروز/وضعیت + حقیقی/حقوقی کل روز که
    فقط روی آخرین سطر می‌نشیند (سری درست بماند). سطر تکراری (تاریخ+ساعت موجود
    در بانک) رد می‌شود؛ سطرهای ناقص با منطق _merged_sample قابل استفاده‌اند.

    force=False (دکمهٔ گروهی «⏪ پرکردن از ابتدای روز»): نمادهایی که نمونه‌گیر
    روشن دارند یا بانک امروزشان سطر دارد رد می‌شوند — فقط نمادهای فاقد دادهٔ
    امروز پر می‌شوند (خواست کاربر). force=True (دکمهٔ ⏪ تکی جلوی ردیف): بدون
    skip — برای پرکردن دستی همان نماد.
    """
    import urllib.request as _ur

    def tse(path: str):
        req = _ur.Request(f"https://cdn.tsetmc.com{path}", headers={
            "User-Agent": "Mozilla/5.0", "Referer": "https://old.tsetmc.com/",
            "Accept": "application/json, text/plain, */*"})
        with _ur.urlopen(req, timeout=25) as r:
            return json.loads(r.read().decode("utf-8"))

    try:
        minutes = sorted((tse(f"/api/Trade/GetTradeIntraDay/{ins_code}")
                          .get("tradeIntraDay") or []),
                         key=lambda x: x.get("hEven") or 0)
    except Exception as e:
        return {"ok": False, "error": f"داخل‌روز TSETMC نیامد: {e}", "symbol": name}
    if not minutes:
        return {"ok": False, "error": "داخل‌روز خالی بود (بازار بسته؟)", "symbol": name}

    # دیروز/وضعیت + تاریخ جلسه — قبل از واکشی سنگین دفتر سفارش‌ها تا skip ارزان بماند
    snap = exp._arena_row(str(ins_code), name) or {}
    jal = snap.get("date_jalali") or _to_jalali_str(
        *map(int, datetime.now().strftime("%Y-%m-%d").split("-")))
    if not force:
        if _ARENA_SAMPLERS.get(name, {}).get("running"):
            return {"ok": True, "skip": True, "symbol": name, "date_jalali": jal,
                    "reason": "نمونه‌گیر لحظه‌ای این نماد روشن است — دادهٔ امروزش خودش جمع می‌شود"}
        try:
            con0 = sqlite3.connect(str(root / "data" / "raw" / f"raw_{name}.sqlite"),
                                   timeout=10)
            n0 = con0.execute("SELECT COUNT(*) FROM raw_snapshots "
                              "WHERE date_jalali = ?", (jal,)).fetchone()[0]
            con0.close()
            if n0:
                return {"ok": True, "skip": True, "symbol": name, "date_jalali": jal,
                        "reason": f"بانک خام امروزش {n0} سطر دارد"}
        except sqlite3.Error:
            pass   # بانک هنوز ساخته نشده — پر می‌کنیم

    book: dict[int, dict] = {}
    try:   # دفتر سفارش‌ها — فقط snapshotهای پیش از نخستین دقیقهٔ معامله لازم‌اند
        for it in (tse(f"/api/BestLimits/GetBestLimitsLastDayHistory/{ins_code}")
                   .get("bestLimitsHistory") or []):
            book.setdefault(int(it.get("hEven") or 0), {})[int(it.get("number") or 1)] = it
        book_ts = sorted(book)
    except Exception:
        book, book_ts = {}, []

    rows: list[dict] = []
    cum_vol = cum_val = 0.0
    pmax_r = pmin_r = None
    pf_day = minutes[0].get("openPrice")
    bi = -1   # اشاره‌گر دفتر سفارش‌ها
    last_i = len(minutes) - 1
    for i, m in enumerate(minutes):
        h = int(m.get("hEven") or 0)
        c, v = m.get("closePrice"), (m.get("volume") or 0)
        cum_vol += v or 0
        cum_val += (v or 0) * (c or 0)
        if m.get("maxPrice") is not None:
            pmax_r = m["maxPrice"] if pmax_r is None else max(pmax_r, m["maxPrice"])
        if m.get("minPrice") is not None:
            pmin_r = m["minPrice"] if pmin_r is None else min(pmin_r, m["minPrice"])
        while bi + 1 < len(book_ts) and book_ts[bi + 1] <= h:
            bi += 1
        lv = book.get(book_ts[bi], {}) if bi >= 0 else {}
        row = {cc: None for cc in _RAW_COLS}
        row.update({
            "fetch_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "fetch_hms": _hms_of(h), "date_jalali": jal,
            "symbol": name, "ins_code": str(ins_code),
            "api_symbol_status": snap.get("api_symbol_status"),
            "pl": c, "pc": c, "pf": pf_day, "py": snap.get("py"),
            "pmax": pmax_r, "pmin": pmin_r,
            "tvol": int(cum_vol), "tval": int(cum_val),
        })
        if i == last_i:   # حقیقی/حقوقی و تعداد معاملات کل روز — فقط آخرین دقیقه
            row.update({"tno": snap.get("tno"),
                        "buy_i_volume": snap.get("buy_i_volume"),
                        "sell_i_volume": snap.get("sell_i_volume"),
                        "buy_counti": snap.get("buy_counti"),
                        "sell_counti": snap.get("sell_counti"),
                        "buy_n_volume": snap.get("buy_n_volume"),
                        "sell_n_volume": snap.get("sell_n_volume"),
                        "buy_countn": snap.get("buy_countn"),
                        "sell_countn": snap.get("sell_countn")})
        for n, it in lv.items():
            row[f"pd{n}"] = it.get("pMeDem")
            row[f"qd{n}"] = it.get("qTitMeDem")
            row[f"zd{n}"] = it.get("zOrdMeDem")
            row[f"po{n}"] = it.get("pMeOf")
            row[f"qo{n}"] = it.get("qTitMeOf")
            row[f"zo{n}"] = it.get("zOrdMeOf")
        rows.append(row)

    db = root / "data" / "raw" / f"raw_{name}.sqlite"
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db), timeout=15)
    con.execute(_RAW_DDL)
    have = {r[0] for r in con.execute(
        "SELECT fetch_hms FROM raw_snapshots WHERE date_jalali = ?", (jal,))}
    added = skipped = 0
    for row in rows:
        if row["fetch_hms"] in have:
            skipped += 1
            continue
        qs = ",".join("?" * len(_RAW_COLS))
        con.execute(f"INSERT INTO raw_snapshots ({','.join(_RAW_COLS)}) "
                    f"VALUES ({qs})", [row.get(cc) for cc in _RAW_COLS])
        added += 1
    con.commit()
    con.close()
    return {"ok": True, "symbol": name, "date_jalali": jal, "added": added,
            "skipped": skipped, "minutes": len(minutes),
            "from_hms": _hms_of(int(minutes[0].get("hEven") or 0)),
            "to_hms": _hms_of(int(minutes[-1].get("hEven") or 0)),
            "book_snaps": len(book_ts)}


def _arena_cookie(root: Path, explicit: str = "") -> str:
    """کوکی لاگین tradersarena — پارامتر صریح > فایل data/arena_cookie.txt.

    کوکی صریح در فایل کش می‌شود تا نمونه‌گیر و دفعات بعد بدون ارسال مجدد
    از همان استفاده کنند. سشن کاربر به صفحهٔ خاصی وابسته نیست؛ فقط باید
    لاگین‌شده باشد.
    """
    cf = root / "data" / "arena_cookie.txt"
    if explicit:
        try:
            cf.write_text(explicit.strip(), encoding="utf-8")
        except OSError:
            pass
        return explicit.strip()
    try:
        return cf.read_text(encoding="utf-8").strip() if cf.exists() else ""
    except OSError:
        return ""


# کلیدهای احتمالی فیلدها در پاسخ histo-momentums — ابتدا نام دقیق ستون بانک خام
# امتحان می‌شود، بعد نام‌های مرسوم دیگر. ساختار واقعی پاسخ با کوکی کاربر
# «ستون‌های پاسخ» در گزارش پنل نشان داده می‌شود تا نگاشت کامل شود.
_MINUTE_ALIASES: dict = {
    "fetch_hms": ("fetch_hms", "timei", "time", "hms", "tm", "t", "hhmmss", "hhmm"),
    "pl": ("pl", "last", "price", "c", "lp"),
    "pc": ("pc", "cl", "closing", "close", "cp"),
    "py": ("py", "y", "prev", "yesterday"),
    "op": ("op", "o", "open", "first"),
    "hi": ("hi", "h", "high", "max", "pmax"),
    "lo": ("lo", "l", "low", "min", "pmin"),
    "tvol": ("tvol", "vol", "v", "volume"),
    "tval": ("tval", "val", "value"),
    "tno": ("tno", "tc", "cnt", "count"),
    "datei": ("datei", "date", "d"),
}
for _bk in ("pd1", "qd1", "zd1", "pd2", "qd2", "zd2", "pd3", "qd3", "zd3",
            "pd4", "qd4", "zd4", "pd5", "qd5", "zd5",
            "po1", "qo1", "zo1", "po2", "qo2", "zo2", "po3", "qo3", "zo3",
            "po4", "qo4", "zo4", "po5", "qo5", "zo5",
            "bp1", "bv1", "bc1", "bp2", "bv2", "bc2", "bp3", "bv3", "bc3",
            "bp4", "bv4", "bc4", "bp5", "bv5", "bc5",
            "ap1", "av1", "ac1", "ap2", "av2", "ac2", "ap3", "av3", "ac3",
            "ap4", "av4", "ac4", "ap5", "av5", "ac5",
            "rbv", "rsv", "lbv", "lsv", "rbc", "rsc", "lbc", "lsc",
            "buy_i_volume", "sell_i_volume", "buy_n_volume", "sell_n_volume",
            "buy_counti", "sell_counti", "buy_countn", "sell_countn"):
    _MINUTE_ALIASES[_bk] = (_bk,)


def _to_jalali_str(y: int, m: int, d: int) -> str:
    """میلادی → شمسی «1405/09/10» — از early_warning اگر بود، وگرنه محلی."""
    try:
        from datetime import date as _dt
        from early_warning.price_range import to_jalali  # noqa: PLC0415
        return to_jalali(_dt(y, m, d))
    except Exception:
        pass
    # نسخهٔ محلی — همان الگوریتم early_warning.price_range.to_jalali
    gy_d, gm_d, gd_d = y - 1600, m - 1, d - 1
    g_day_no = (365 * gy_d + (gy_d + 3) // 4 - (gy_d + 99) // 100
                + (gy_d + 399) // 400)
    g_day_no += [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334][gm_d]
    if m > 2 and ((y % 4 == 0 and y % 100 != 0) or y % 400 == 0):
        g_day_no += 1
    g_day_no += gd_d
    j_day_no = g_day_no - 79
    j_np = j_day_no // 12053
    j_day_no %= 12053
    jy = 979 + 33 * j_np + 4 * (j_day_no // 1461)
    j_day_no %= 1461
    if j_day_no >= 366:
        jy += (j_day_no - 1) // 365
        j_day_no = (j_day_no - 1) % 365
    elif j_day_no == 365:
        # آخرین روز سال کبیسهٔ شمسی (۱۴۰۳/۱۲/۳۰ و امثالش) — حلقهٔ ماه‌ها از آن رد نمی‌شود
        return f"{jy:04d}/12/30"
    j_months = [31, 31, 31, 31, 31, 31, 30, 30, 30, 30, 30, 29]
    jm = 0
    while j_day_no >= j_months[jm]:
        j_day_no -= j_months[jm]
        jm += 1
    return f"{jy:04d}/{jm + 1:02d}/{j_day_no + 1:02d}"


def _minute_items_to_rows(items: list, date_greg: str, name: str,
                          ins_code: str) -> list[dict]:
    """آیتم‌های پاسخ histo-momentums → سطرهای خامِ سازگار با بانک (بهترین تلاش).

    هر فیلد از نام دقیق ستون بانک یا نام‌های مرسوم پر می‌شود؛ نام‌ناشناخته‌ها
    نادیده می‌مانند (بدون شکست). plc/plp و pcc/pcp از py محاسبه می‌شوند.
    """
    yy, mm, dd = (date_greg[:4], date_greg[4:6], date_greg[6:8])
    jdate = _to_jalali_str(int(yy), int(mm), int(dd))
    rows: list[dict] = []
    for it in items:
        if not isinstance(it, dict):
            if isinstance(it, (list, tuple)) and it:
                it = {f"f{i}": v for i, v in enumerate(it)}   # لیست خام — حداقلِ نگاشت
            else:
                continue
        r: dict = {"date_jalali": jdate, "symbol": name, "ins_code": str(ins_code),
                   "api_date": it.get("datei") or date_greg, "fetch_time": ""}
        for col, aliases in _MINUTE_ALIASES.items():
            for a in aliases:
                if a in it and it[a] not in (None, ""):
                    r[col] = it[a]
                    break
        # ساعت ثبت — از هر کلید ساعتِ پیدا‌شده
        hms = r.get("fetch_hms") or ""
        hs = str(hms)
        if len(hs) == 4 and hs.isdigit():
            hs = f"{hs[:2]}:{hs[2:4]}:00"
        elif len(hs) == 6 and hs.isdigit():
            hs = f"{hs[:2]}:{hs[2:4]}:{hs[4:6]}"
        if hs and ":" not in hs:
            hs = ""
        r["fetch_hms"] = hs
        # نسبت‌های درصدی از قیمت دیروز
        try:
            py = float(r.get("py") or 0)
            if py:
                if r.get("pl") is not None and r.get("plc") is None:
                    pl = float(r["pl"])
                    r["plc"], r["plp"] = pl - py, round((pl - py) / py * 100, 2)
                if r.get("pc") is not None and r.get("pcc") is None:
                    pc = float(r["pc"])
                    r["pcc"], r["pcp"] = pc - py, round((pc - py) / py * 100, 2)
        except (TypeError, ValueError):
            pass
        rows.append(r)
    return [r for r in rows if r.get("fetch_hms")]


def _find_items(payload, depth: int = 0):
    """اولین لیستِ داده در پاسخ را در هر تودرتویی پیدا می‌کند.

    پاسخ tradersarena ممکن است مستقیم لیست باشد یا زیر کلیدهایی مثل
    data/items/list — ساختار واقعی هنوز دیده نشده، پس بازگشتی می‌گردیم.
    لیست‌داخل‌لیست هم باز می‌شود ([[...],[...]] → آیتم‌های درونی).
    """
    if depth > 4:
        return None
    if isinstance(payload, list):
        # لیستِ ردیف‌ها — هر آیتم می‌تواند dict یا لیستِ مقادیر یک ردیف باشد؛
        # خودِ همین لیست برمی‌گردد تا هیچ ردیفی از دست نرود
        return payload if payload else None
    if isinstance(payload, dict):
        for v in payload.values():
            if isinstance(v, list) and v:
                return v
        for v in payload.values():
            if isinstance(v, dict):
                r = _find_items(v, depth + 1)
                if r:
                    return r
    return None


def _xl_safe(v):
    """هر مقدار ناشناخته‌ای برای اکسل قابل‌نوشتن شود — dict/list → متن JSON."""
    if isinstance(v, (dict, list, tuple)):
        return json.dumps(v, ensure_ascii=False)[:500]
    return v


def _arena_backfill(root: Path, name: str, ins_code: str, cookie: str,
                    days: int, log: list[str]) -> dict:
    """دقیقه‌های گذشتهٔ tradersarena (histo-momentums) → بانک خامِ نماد.

    برای هر روز: GET با کوکی → ذخیرهٔ payload خام در جدول arena_momentum_raw
    → نگاشت آیتم‌ها به سطرهای خام و درج سطرهای تکرینشده در raw_snapshots.
    بازگشت: خلاصهٔ هر روز + «ستون‌های پاسخ» برای باز کردن نگاشت کامل.
    """
    import time as _t
    import urllib.request as _ur
    from datetime import date as _dt, timedelta as _td
    db = root / "data" / "raw" / f"raw_{name}.sqlite"
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db), check_same_thread=False)
    con.execute(_RAW_DDL)
    con.execute("CREATE TABLE IF NOT EXISTS arena_momentum_raw "
                "(ins_code TEXT, date_greg TEXT, payload TEXT, fetched_at TEXT, "
                "UNIQUE(ins_code, date_greg))")
    con.commit()
    days_res: list[dict] = []
    keys_sample: list[str] = []
    today = _dt.today()
    for k in range(days):   # امروز به عقب — روزهای تعطیل پاسخ خالی می‌دهند
        d = today - _td(days=k)
        greg = d.strftime("%Y%m%d")
        url = f"https://tradersarena.ir/{ins_code}/histo-momentums/{greg}"
        entry: dict = {"date": greg, "inserted": 0, "status": "error", "note": ""}
        try:
            req = _ur.Request(url, headers={"User-Agent": "Mozilla/5.0",
                                            "X-Requested-With": "XMLHttpRequest",
                                            "Cookie": cookie})
            with _ur.urlopen(req, timeout=25) as resp:
                body = resp.read().decode("utf-8", errors="replace")
            payload = json.loads(body)
            items = _find_items(payload)
            if not items:
                entry["status"], entry["note"] = "empty", "پاسخ بدون داده (روز بازار نبوده؟)"
            else:
                con.execute("INSERT OR REPLACE INTO arena_momentum_raw "
                            "(ins_code, date_greg, payload, fetched_at) VALUES (?,?,?,?)",
                            (str(ins_code), greg, body,
                             datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                rows = _minute_items_to_rows(items, greg, name, ins_code)
                have = {(r[0], r[1]) for r in con.execute(
                    "SELECT date_jalali, fetch_hms FROM raw_snapshots").fetchall()}
                new = [r for r in rows if (r["date_jalali"], r["fetch_hms"]) not in have]
                new.sort(key=lambda r: r["fetch_hms"])
                for r in new:
                    con.execute(f"INSERT INTO raw_snapshots ({','.join(_RAW_COLS)}) "
                                f"VALUES ({','.join('?' * len(_RAW_COLS))})",
                                [r.get(c) for c in _RAW_COLS])
                con.commit()
                entry["status"], entry["inserted"] = "ok", len(new)
                first = items[0]
                if isinstance(first, dict):
                    keys_sample = sorted(first.keys())[:40]
                entry["first_item"] = json.dumps(first, ensure_ascii=False)[:400]
                entry["note"] = (f"{len(items)} آیتم خوانده شد، {len(new)} سطر تازه درج شد"
                                 if rows else
                                 f"{len(items)} آیتم هست ولی هیچ کلید شناخته‌شده‌ای "
                                 "پیدا نشد — پاسخ خام ذخیره شد؛ اکسل 📊 همین نماد را "
                                 "بگیرید و بفرستید تا نگاشت کامل شود")
        except _ur.HTTPError as e:
            entry["status"] = "auth" if e.code in (401, 403) else "error"
            entry["note"] = f"HTTP {e.code} — کوکی معتبر نیست/منقضی شده" if e.code in (401, 403) \
                else f"HTTP {e.code}"
        except Exception as e:
            entry["note"] = str(e)[:120]
        days_res.append(entry)
        log.append(f"• {greg}: {entry['status']} +{entry['inserted']} — {entry['note']}")
        _t.sleep(0.3)
    con.close()
    return {"symbol": name, "ins_code": str(ins_code), "days": days_res,
            "keys_sample": keys_sample}


# کشِ پاسخ بازپخش — کلید (نماد، تاریخ، سقف فریم، پنجره روند، امضای بانک‌ها).
# دکمهٔ بازپخشِ پشت‌سرهم دیگر محاسبهٔ مجدد نمی‌شود؛ با هر نوشتهٔ تازه در بانک‌ها
# امضا عوض می‌شود و کش خودبه‌خود باطل است.
_REPLAY_CACHE: dict = {}


def _bank_signature(root: Path) -> tuple:
    sig = []
    for db in sorted((root / "data" / "raw").glob("raw_*.sqlite")):
        try:
            st = db.stat()
            sig.append((db.name, st.st_mtime_ns, st.st_size))
        except OSError:
            pass
    return tuple(sig)


def _replay_frames(root: Path, symbol: str, date: str | None, max_frames: int,
                   trend_window: int) -> dict:
    """فریم‌های بازپخش از بانک خام — کل جدول یا فقط یک نماد.

    portfoli_sim تنبل import می‌شود؛ build_frames همان محاسبات لایو را روی
    نمونه‌های همان لحظه اجرا می‌کند و _meta برای نمایش داشبورد بازسازی می‌شود.
    بازپخش تک‌نمادِ بدون تاریخ → بهترین روزِ خودِ همان نماد (_symbol_best_day).
    """
    # پوشهٔ ریشهٔ پروژه (--root) ممکن است پیش‌تر در sys.path درج شده باشد و
    # نسخهٔ قدیمی portfoli_sim از آنجا لود شود — نسخهٔ همین‌پوشه باید برنده باشد
    sys.path.insert(0, str(HERE))
    import portfoli_sim as psim  # noqa: PLC0415  (تنبل — فقط برای بازپخش)
    if symbol and not date:
        date = _symbol_best_day(root, symbol)
    date, per_symbol, per_cfg = psim.collect_day(root, date)
    if symbol:
        if symbol not in per_symbol:
            # پیام خودتشخیصی — بانک همین ریشه هست؟ چه تاریخ‌هایی دارد؟ (بازخورد
            # کاربر: «در بانک RAW_فخوز اطلاعات هست ولی بازپخش می‌گوید نیست»)
            db = root / "data" / "raw" / f"raw_{symbol}.sqlite"
            hint = ""
            if db.exists():
                try:
                    con = sqlite3.connect(str(db), timeout=10)
                    rr = con.execute("SELECT date_jalali, COUNT(*) FROM raw_snapshots "
                                     "GROUP BY date_jalali ORDER BY date_jalali DESC "
                                     "LIMIT 3").fetchall()
                    con.close()
                except sqlite3.Error:
                    rr = []
                if rr:
                    hint = (" — بانک raw_" + symbol + ".sqlite همین ریشه هست ولی "
                            "تاریخ‌هایش: " + "، ".join(f"{r[0]} ({r[1]} سطر)" for r in rr)
                            + "؛ تاریخ «" + (date or "?") + "» در آن نیست")
                else:
                    hint = f" — بانک raw_{symbol}.sqlite همین ریشه هست ولی خالی است"
            else:
                hint = (" — بانک raw_" + symbol + ".sqlite در «" + str(root / "data" / "raw")
                        + "» نیست؛ بانکی که دادهٔ آن را دیده‌اید در پوشهٔ سرور دیگری است "
                        "(مثلاً پوشهٔ raw_collector) — هر دو اسکریپت را از یک پوشه اجرا کنید "
                        "یا بانک را به data/raw همین ریشه کپی کنید")
            raise ValueError(f"برای نماد «{symbol}» در تاریخ {date or 'آخرین روز'} "
                             f"داده‌ای در بانک خام نیست{hint}")
        per_symbol = {symbol: per_symbol[symbol]}
        per_cfg = {symbol: per_cfg[symbol]}
    frames = psim.build_frames(per_symbol, per_cfg, root, date, max_frames, trend_window)
    if not frames:
        raise ValueError(f"برای تاریخ {date or 'آخرین روز'} هیچ نمونه‌ای در بانک خام نیست")
    for f in frames:
        for r in f["rows"]:
            s = per_cfg.get(r["symbol"], {})
            r["_meta"] = {"name": r["symbol"], "market_label": s.get("market_label", ""),
                          "ins_code": str(s.get("ins_code", ""))}
    return {"date": date, "symbol": symbol or None, "frames": frames,
            "trend_window": trend_window}


def available_dates(root: Path) -> list[str]:
    """همهٔ تاریخ‌های موجود در بانک‌های خام — برای پرش به تاریخ در بازپخش."""
    dates: set[str] = set()
    for db in (root / "data" / "raw").glob("raw_*.sqlite"):
        try:
            con = sqlite3.connect(str(db))
            try:
                for (d,) in con.execute("SELECT DISTINCT date_jalali FROM raw_snapshots"):
                    if d:
                        dates.add(str(d))
            finally:
                con.close()
        except sqlite3.Error:
            pass  # بانک قفل/خراب — تاریخ‌های بقیه کافی است
    return sorted(dates)


# ستون‌های گزارش سابقه — (برچسب فارسی، فیلد محاسبه‌شدهٔ build_history_data، نام فیلد بانک یا توضیح محاسبه)
HISTORY_EXPORT_COLS = [
    ("تاریخ", None, "date_jalali"),
    ("نماد", None, "symbol"),
    ("قیمت پایانی", "close_price", "pc"),
    ("٪ نوسان پایانی", "pct_close", "pcp (بانک) یا محاسبه: (پایانی − دیروز) ÷ دیروز × ۱۰۰"),
    ("ورود پول (ریال)", "flow_rial", "محاسبه: ارزش خرید حقیقی − ارزش فروش حقیقی"),
    ("میانگین وزنی ۵ روزه ورود پول (ریال)", "flow_avg5_rial", "محاسبه: میانگین کامل ۵ روز قبل (بدون امروز)"),
    ("میانگین وزنی ۱۰ روزه ورود پول (ریال)", "flow_avg10_rial", "محاسبه: میانگین کامل ۱۰ روز قبل"),
    ("میانگین وزنی ۲۰ روزه ورود پول (ریال)", "flow_avg20_rial", "محاسبه: میانگین کامل ۲۰ روز قبل"),
    ("میانگین وزنی ۳۰ روزه ورود پول (ریال)", "flow_avg30_rial", "محاسبه: میانگین کامل ۳۰ روز قبل"),
    ("حجم روز", "trade_volume", "tvol"),
    ("میانگین وزنی ۵ روزه حجم (سهم)", "vol_avg5", "محاسبه: میانگین کامل ۵ روز قبل"),
    ("میانگین وزنی ۱۰ روزه حجم (سهم)", "vol_avg10", "محاسبه: میانگین کامل ۱۰ روز قبل"),
    ("میانگین وزنی ۲۰ روزه حجم (سهم)", "vol_avg20", "محاسبه: میانگین کامل ۲۰ روز قبل"),
    ("میانگین وزنی ۳۰ روزه حجم (سهم)", "vol_avg30", "محاسبه: میانگین کامل ۳۰ روز قبل"),
    ("قدرت خرید روز", "buy_power", "محاسبه: (ارزش خرید÷تعداد خریداران) ÷ (ارزش فروش÷تعداد فروشندگان)"),
    ("میانگین وزنی قدرت خرید ۵ روز", "buy_power_avg5", "محاسبه: میانگین کامل ۵ روز قبل"),
    ("میانگین وزنی قدرت خرید ۱۰ روز", "buy_power_avg10", "محاسبه: میانگین کامل ۱۰ روز قبل"),
    ("میانگین وزنی قدرت خرید ۲۰ روز", "buy_power_avg20", "محاسبه: میانگین کامل ۲۰ روز قبل"),
    ("میانگین وزنی قدرت خرید ۳۰ روز", "buy_power_avg30", "محاسبه: میانگین کامل ۳۰ روز قبل"),
    ("تعداد خریدار به فروشنده", "bs_count_ratio", "محاسبه: تعداد خریداران ÷ فروشندگان حقیقی"),
    ("درصد خرید حقیقی از کل معاملات", "real_buy_pct", "محاسبه: ارزش خرید حقیقی ÷ ارزش کل × ۱۰۰"),
    ("واکنش قیمت (٪)", "reaction_pct", "محاسبه: جای آخرین قیمت بین کف و سقف مجاز"),
]


def _fmt_compact(v) -> str | None:
    """همهٔ اعداد به شکل خلاصهٔ لاتین 21.24T / 885.43B / 277.88M — کوچک‌تر از میلیون بدون پسوند."""
    if v is None:
        return None
    if isinstance(v, str):
        return v
    try:
        x = float(v)
    except (TypeError, ValueError):
        return v
    a = abs(x)
    if a >= 1e12:
        return f"{x / 1e12:.2f}T"
    if a >= 1e9:
        return f"{x / 1e9:.2f}B"
    if a >= 1e6:
        return f"{x / 1e6:.2f}M"
    return f"{x:,.2f}"


def _history_export_xlsx(root: Path, symbol: str | None,
                         cols: list[str] | None = None) -> bytes:
    """اکسل گزارش «سابقهٔ نمادها» — ستون‌های انتخابی جدول history.html.

    سطر ۱: برچسب فارسی — سطر ۲: نام فیلد بانک خام (یا توضیح محاسبه). بعد از
    ستون‌های جدول، همهٔ ستون‌های بلااستفادهٔ بانک هم می‌آیند (درخواست کاربر:
    ردیف نام فیلد بانک حتی برای فیلدهایی که ستون جدول ندارند). همهٔ اعداد
    خلاصهٔ T/B/M؛ شیت راست‌به‌چپ؛ symbol=* یا خالی یعنی همهٔ نمادها.
    cols = کلیدهای انتخاب‌شده در داشبورد سابقه — به همان ترتیب نمایش جدول.
    """
    import history_dashboard
    data = history_dashboard.build_history_data(root)
    if not data.get("ok"):
        raise ValueError(data.get("error") or "دادهٔ سابقه در دسترس نیست")
    # ستون‌های انتخاب‌شده — تاریخ/نماد همیشه؛ بقیه به ترتیب انتخاب کاربر
    sel_cols = HISTORY_EXPORT_COLS
    if cols:
        want = [c for c in cols if any(e[1] == c for e in HISTORY_EXPORT_COLS)]
        sel_cols = ([e for e in HISTORY_EXPORT_COLS if e[1] is None]
                    + [e for c in want for e in HISTORY_EXPORT_COLS if e[1] == c])
    con = sqlite3.connect(str(root / "data" / "raw" / "history.sqlite"))
    con.row_factory = sqlite3.Row
    try:
        bank_cols = [r[1] for r in con.execute("PRAGMA table_info(history_daily)")]
        used_bank = {src for _, _, src in sel_cols if src in bank_cols}
        unused = [c for c in bank_cols if c not in used_bank and c != "id"]
        if symbol and symbol != "*":
            rs = con.execute("SELECT * FROM history_daily WHERE symbol=?",
                             (symbol,)).fetchall()
        else:
            rs = con.execute("SELECT * FROM history_daily").fetchall()
    finally:
        con.close()
    raw_rows = {(r["symbol"], r["date_jalali"]): dict(r) for r in rs}

    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    ws = wb.active
    ws.title = "سابقهٔ نمادها"
    ws.sheet_view.rightToLeft = True
    fill = PatternFill("solid", fgColor="2F5597")
    hfont = Font(name="Tahoma", size=10, bold=True, color="FFFFFF")
    sfill = PatternFill("solid", fgColor="D9E2F3")
    sfont = Font(name="Tahoma", size=8, italic=True, color="1F3864")
    body = Font(name="Tahoma", size=10)
    al = Alignment(horizontal="center", vertical="center")
    head1 = [lab for lab, _, _ in sel_cols] + unused
    head2 = [src for _, _, src in sel_cols] + unused
    for j, h in enumerate(head1, 1):
        c = ws.cell(row=1, column=j, value=h)
        c.fill, c.font, c.alignment = fill, hfont, al
    for j, s in enumerate(head2, 1):
        c = ws.cell(row=2, column=j, value=s)
        c.fill, c.font, c.alignment = sfill, sfont, al
    picked = [s for s in data["symbols"]
              if not symbol or symbol == "*" or s["name"] == symbol]
    if not picked:
        raise ValueError("نماد در بانک سابقه نیست: " + str(symbol))
    r = 3
    for s in sorted(picked, key=lambda x: x["name"]):
        for row in s["rows"]:
            raw = raw_rows.get((s["name"], row["date_jalali"])) or {}
            vals = [row.get("date_jalali"), s["name"]]
            vals += [row.get(f) for _, f, _src in sel_cols[2:]]
            vals += [raw.get(c) for c in unused]
            for j, v in enumerate(vals, 1):
                c = ws.cell(row=r, column=j, value=_fmt_compact(v))
                c.font, c.alignment = body, al
            r += 1
    for j, w in enumerate([12, 10, 12, 12, 13, 15, 15, 15, 15, 12, 14, 14, 14, 14,
                           12, 14, 14, 14, 14, 14, 18, 12], 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    for j in range(len(sel_cols) + 1, len(head1) + 1):
        ws.column_dimensions[get_column_letter(j)].width = 13
    ws.freeze_panes = "A3"
    bio = BytesIO()
    wb.save(bio)
    return bio.getvalue()


def _replay_export_xlsx(data: dict, root: Path) -> bytes:
    """اکسل خروجی بازپخش: شیت «لحظهٔ انتخابی» + شیت «سری زمانی تا این لحظه».

    سطرها را مرورگر می‌فرستد (ستون‌های نمایان) — هم‌شکل همان جدولی که کاربر
    می‌بیند. سطر ۱ برچسب فارسی، سطر ۲ نام فیلد بانک خام؛ بعد از ستون‌های جدول
    همهٔ ستون‌های بلااستفادهٔ بانک خام هم از نمونهٔ همان لحظه می‌آیند.
    همهٔ اعداد خلاصهٔ T/B/M.
    """
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    cols = data.get("cols") or []
    fill = PatternFill("solid", fgColor="2F5597")
    hfont = Font(name="Tahoma", size=10, bold=True, color="FFFFFF")
    body = Font(name="Tahoma", size=10)
    al = Alignment(horizontal="center", vertical="center")

    def fill_sheet(ws, head, srcs, rows):
        """سطر ۱: هدر فارسی — سطر ۲: نام فیلد بانک خام (یا «—» برای محاسبه‌ای)."""
        ws.sheet_view.rightToLeft = True
        for j, h in enumerate(head, 1):
            c = ws.cell(row=1, column=j, value=h)
            c.fill, c.font, c.alignment = fill, hfont, al
        sfill = PatternFill("solid", fgColor="D9E2F3")
        sfont = Font(name="Tahoma", size=8, italic=True, color="1F3864")
        for j, s in enumerate(srcs, 1):
            c = ws.cell(row=2, column=j, value=s)
            c.fill, c.font, c.alignment = sfill, sfont, al
        for i, r in enumerate(rows, 3):
            for j, v in enumerate(r, 1):
                c = ws.cell(row=i, column=j, value=_fmt_compact(v))
                c.font, c.alignment = body, al
        for j in range(1, len(head) + 1):
            ws.column_dimensions[get_column_letter(j)].width = 13
        ws.freeze_panes = "A3"

    # نام فیلد بانک هر ستون — از FIELD_SOURCESِ همان موتور محاسبه
    srcs = [(exp.FIELD_SOURCES.get(c["en"]) or (c["en"], ""))[0] for c in cols]

    # ستون‌های بلااستفادهٔ بانک خام — همهٔ ستون‌های raw_snapshots که ستون جدول
    # ندارند؛ مقدارشان از نمونهٔ خام همان (نماد، ساعت) می‌آید
    used_bank = {"symbol", "fetch_hms"} | {s for s in srcs if s not in ("—", "")}
    unused: list[str] = []
    bank_by_key: dict = {}
    bank_first: dict = {}
    bdate = data.get("date")
    all_rows = list(data.get("frame_rows") or []) + list(data.get("series_rows") or [])
    for sym in sorted({r.get("symbol") for r in all_rows if r.get("symbol")}):
        db = root / "data" / "raw" / f"raw_{sym}.sqlite"
        if not db.exists():
            continue
        con = sqlite3.connect(str(db))
        con.row_factory = sqlite3.Row
        try:
            if not unused:
                bcols = [x[1] for x in con.execute("PRAGMA table_info(raw_snapshots)")]
                unused = [c for c in bcols
                          if c not in used_bank and c not in ("id", "fetch_time")]
            if bdate:
                rs = con.execute("SELECT * FROM raw_snapshots WHERE date_jalali=?",
                                 (bdate,)).fetchall()
            else:
                rs = con.execute(
                    "SELECT * FROM raw_snapshots WHERE date_jalali="
                    "(SELECT MAX(date_jalali) FROM raw_snapshots)").fetchall()
        finally:
            con.close()
        for rr in rs:
            d = dict(rr)
            bank_by_key[(sym, rr["fetch_hms"])] = d
            bank_first.setdefault(sym, d)

    def _extra(r: dict) -> list:
        b = (bank_by_key.get((r.get("symbol"), r.get("fetch_hms")))
             or bank_first.get(r.get("symbol")) or {})
        return [b.get(c) for c in unused]

    head_tail = [c["fa"] for c in cols] + unused
    src_tail = srcs + unused
    wb = Workbook()
    ws1 = wb.active
    ws1.title = "لحظهٔ انتخابی"
    fill_sheet(ws1, ["نماد"] + head_tail, ["symbol"] + src_tail,
               [[r.get("symbol")] + [r.get(c["en"]) for c in cols] + _extra(r)
                for r in data.get("frame_rows") or []])
    if data.get("series_rows"):
        # شیت سری زمانی فقط برای بازپخش — خروجی لایو (بدون سری) یک شیت دارد
        ws2 = wb.create_sheet("سری زمانی تا این لحظه")
        fill_sheet(ws2, ["زمان", "نماد"] + head_tail, ["fetch_hms", "symbol"] + src_tail,
                   [[r.get("fetch_hms"), r.get("symbol")] + [r.get(c["en"]) for c in cols]
                    + _extra(r) for r in data.get("series_rows") or []])
    bio = BytesIO()
    wb.save(bio)
    return bio.getvalue()


class Handler(BaseHTTPRequestHandler):
    root = HERE  # ریشهٔ پروژه — در main از آرگومان ست می‌شود

    # ── پاسخ‌ها ──
    def _send(self, code: int, body: bytes, ctype: str, disp: str = "") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        # اجازهٔ اتصال صفحهٔ file:// به سرور محلی (CORS)
        self.send_header("Access-Control-Allow-Origin", "*")
        if disp:
            self.send_header("Content-Disposition", disp)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path, _, qs = self.path.partition("?")
        if path in ("/api/data", "/portfoli_data.json"):
            try:
                # طول پنجرهٔ «نمونه‌های اخیر» برای روند — ?w=10..30 (پیش‌فرض ۲۰)
                try:
                    w = int(urllib.parse.parse_qs(qs).get("w", [exp.TREND_WINDOW_DEFAULT])[0])
                except ValueError:
                    w = exp.TREND_WINDOW_DEFAULT
                w = min(max(w, 3), 100)
                # «n روز قبل» دیده‌بان لایو — ?days_back=1..30 (پیش‌فرض ۱ = جلسهٔ قبل):
                # روزِ مبنا برای گروه «جلسهٔ قبل» = چندمین جلسهٔ قبل از امروز
                try:
                    db_ = int(urllib.parse.parse_qs(qs).get("days_back", [1])[0])
                except ValueError:
                    db_ = 1
                db_ = min(max(db_, 1), 30)
                payload = exp.build_payload(self.root, trend_window=w, days_back=db_)
                payload["live"] = True
                try:
                    save_history(payload, self.root)  # بایگانی محاسبات — خرابی‌اش سرویس را قطع نمی‌کند
                except Exception as he:
                    payload["history_error"] = str(he)
                self._send(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
            except Exception as e:  # بانک خراب/قفل؟ پاسخ خطا، نه قطع صفحه
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
        elif path == "/api/history":
            self._send(200, json.dumps(history_summary(self.root), ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")
        elif path == "/api/replay":
            p = urllib.parse.parse_qs(qs)
            symbol = (p.get("symbol", [""])[0] or "").strip()
            date = _norm_date(p.get("date", [""])[0])
            try:
                n = min(max(int(p.get("n", ["600"])[0]), 10), 3000)
            except ValueError:
                n = 600
            try:
                w = min(max(int(p.get("w", [exp.TREND_WINDOW_DEFAULT])[0]), 3), 100)
            except ValueError:
                w = exp.TREND_WINDOW_DEFAULT
            key = (symbol, date, n, w, _bank_signature(self.root))
            hit = _REPLAY_CACHE.get(key)
            if hit is not None:
                self._send(200, hit, "application/json; charset=utf-8")
                return
            try:
                out = _replay_frames(self.root, symbol, date, n, w)
                body = json.dumps(out, ensure_ascii=False).encode("utf-8")
                if len(_REPLAY_CACHE) > 8:   # کش کوچک — جا برای پاسخ‌های تازه
                    _REPLAY_CACHE.clear()
                _REPLAY_CACHE[key] = body
                self._send(200, body, "application/json; charset=utf-8")
            except ValueError as e:  # تاریخ/نماد بی‌داده — پیام فارسی برای صفحه
                self._send(404, json.dumps({"error": str(e)}, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
        elif path == "/api/dates":
            self._send(200, json.dumps({"dates": available_dates(self.root)},
                                       ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")
        elif path == "/api/raw_check":  # چک سادهٔ پرتفوی با لیست جمع‌آوری raw_collector
            # تصمیم کاربر: اگر نماد پرتفوی در symbols.json نیست → اضافه کن؛
            # raw_collector کانفیگ را هر دوره تازه می‌خواند و جمع می‌کند
            self._send(200, json.dumps(
                _raw_check(self.root), ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8")
        elif path == "/api/raw_restart":  # ریستارت فرایند raw_collector (PID → kill → spawn)
            self._send(200, json.dumps(
                _raw_restart(self.root), ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8")
        elif path == "/api/arena_collect":  # نمونه‌گیری زندهٔ tradersarena → بانک خام
            if not ARENA_COLLECT_ENABLED:
                self._send(503, json.dumps({
                    "error": "جمع‌آوری لحظه‌ای tradersarena فعلاً خاموش است — "
                             "بانک‌های raw فقط از raw_collector ساخته می‌شوند "
                             "(تصمیم کاربر: کلید ARENA_COLLECT_ENABLED)"},
                    ensure_ascii=False).encode("utf-8"),
                    "application/json; charset=utf-8")
                return
            p = urllib.parse.parse_qs(qs)
            name = (p.get("symbol", [""])[0] or "").strip()
            act = (p.get("action", ["start"])[0] or "start").lower()
            try:
                interval = min(max(int(p.get("interval", ["30"])[0]), 10), 300)
            except ValueError:
                interval = 30
            # کد نماد: پارامتر ins → کش/pیکربندی → جستجوی TSETMC (نماد تازهٔ پرتفوی)
            ins = (p.get("ins", [""])[0] or "").strip()
            if not ins:
                ins = _arena_resolve_ins(self.root, name) or ""
            if not name or not ins:
                self._send(404, json.dumps({
                    "error": "کد نماد (ins_code) پیدا نشد — در پنل پرتفوی، فیلد "
                             "«کد نماد» را برای «" + (name or "?") + "» پر کنید "
                             "(از نشانی صفحهٔ نماد در tsetmc.com یا tradersarena.ir قابل برداشتن است)",
                    "symbol": name},
                    ensure_ascii=False).encode("utf-8"),
                    "application/json; charset=utf-8")
                return
            st = _ARENA_SAMPLERS.get(name)
            if act == "stop" and st:
                st["stop"] = True
                self._send(200, json.dumps({"ok": True, "stopped": name},
                                           ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
                return
            if act == "status":
                self._send(200, json.dumps({"symbol": name, "sampler": st or None},
                                           ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
                return
            if st and st.get("running"):
                self._send(200, json.dumps({"ok": True, "already": True, "sampler": st},
                                           ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
                return
            th = threading.Thread(target=_arena_sampler,
                                  args=(self.root, name, str(ins), interval),
                                  daemon=True, name=f"arena-{name}")
            th.start()
            self._send(200, json.dumps({
                "ok": True, "started": name, "interval": interval, "ins_code": str(ins),
                "note": "هر ~۳۰ ثانیه یک نمونهٔ کامل به raw_نماد.sqlite اضافه می‌شود؛ "
                        "بازپخش و جدول لایو همین نماد از فریم بعد از همین بانک می‌خوانند.",
                "sampler": _ARENA_SAMPLERS.get(name)},
                ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
        elif path == "/api/pf_backfill_today":  # بانک خام از ابتدای روز — بدون کوکی
            if not ARENA_COLLECT_ENABLED:
                self._send(503, json.dumps({
                    "error": "پرکردن بانک خام از ابتدای روز فعلاً خاموش است — "
                             "بانک‌های raw فقط از raw_collector ساخته می‌شوند "
                             "(تصمیم کاربر: کلید ARENA_COLLECT_ENABLED)"},
                    ensure_ascii=False).encode("utf-8"),
                    "application/json; charset=utf-8")
                return
            # خواست کاربر: نماد تازهٔ پرتفوی که جمع‌آور دیر روشن شده — دقیقه‌های
            # ~۹ صبح تا الان از APIهای عمومی TSETMC در بانک خامش می‌ریزد
            p = urllib.parse.parse_qs(qs)
            name = (p.get("symbol", [""])[0] or "").strip()
            ins = (p.get("ins", [""])[0] or "").strip() or \
                _arena_resolve_ins(self.root, name) or ""
            force = (p.get("force", ["0"])[0] or "0") == "1"
            if not name or not ins:
                self._send(404, json.dumps({
                    "error": "کد نماد (ins_code) پیدا نشد — در پنل پرتفوی، فیلد "
                             "«کد نماد» را برای «" + (name or "?") + "» پر کنید",
                    "symbol": name},
                    ensure_ascii=False).encode("utf-8"),
                    "application/json; charset=utf-8")
                return
            res = _pf_backfill_today(self.root, name, str(ins), force=force)
            self._send(200 if res.get("ok") else 502,
                       json.dumps(res, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")
        elif path == "/api/arena_history":  # دقیقه‌های گذشته با کوکی لاگین → بانک خام
            if not ARENA_COLLECT_ENABLED:
                self._send(503, json.dumps({
                    "error": "پرکردن سابقهٔ دقیقه‌ای فعلاً خاموش است — بانک‌های raw "
                             "فقط از raw_collector ساخته می‌شوند "
                             "(تصمیم کاربر: کلید ARENA_COLLECT_ENABLED)"},
                    ensure_ascii=False).encode("utf-8"),
                    "application/json; charset=utf-8")
                return
            p = urllib.parse.parse_qs(qs)
            name = (p.get("symbol", [""])[0] or "").strip()
            cookie_in = (p.get("cookie", [""])[0] or "").strip()
            try:
                days = min(max(int(p.get("days", ["3"])[0]), 1), 20)
            except ValueError:
                days = 3
            if not cookie_in and "refresh" in p:   # پاک‌کردن کوکی کش‌شده
                try:
                    (self.root / "data" / "arena_cookie.txt").unlink(missing_ok=True)
                except OSError:
                    pass
            cookie = _arena_cookie(self.root, cookie_in)
            if not cookie:
                self._send(400, json.dumps({
                    "error": "کوکی لاگین tradersarena لازم است — در پنل پرتفوی، فیلد "
                             "«کوکی لاگین» را پر کنید (F12 ← Network ← یک درخواست "
                             "tradersarena ← Request Headers ← مقدار کامل Cookie)"},
                    ensure_ascii=False).encode("utf-8"),
                    "application/json; charset=utf-8")
                return
            ins = (p.get("ins", [""])[0] or "").strip() or \
                _arena_resolve_ins(self.root, name) or ""
            if not name or not ins:
                self._send(404, json.dumps({
                    "error": f"کد نماد (ins_code) برای «{name or '?'}» پیدا نشد — "
                             "فیلد «کد نماد» پرتفوی را پر کنید و دوباره بزنید",
                    "symbol": name},
                    ensure_ascii=False).encode("utf-8"),
                    "application/json; charset=utf-8")
                return
            log: list[str] = []
            out = _arena_backfill(self.root, name, str(ins), cookie, days, log)
            out["ok"] = True
            self._send(200, json.dumps(out, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")
        elif path == "/api/arena_export":  # اکسل «چه چیزی ذخیره شده» برای یک نماد
            p = urllib.parse.parse_qs(qs)
            name = (p.get("symbol", [""])[0] or "").strip()
            if not name:
                self._send(400, json.dumps({"error": "نام نماد لازم است"},
                            ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
                return
            db = self.root / "data" / "raw" / f"raw_{name}.sqlite"
            if not db.exists():
                self._send(404, json.dumps({
                    "error": f"بانک خامی برای «{name}» نیست — اول «💾 جمع‌آوری لحظه‌ای» "
                             "یا «↩ پرکردن سابقهٔ دقیقه‌ای» را بزنید"},
                    ensure_ascii=False).encode("utf-8"),
                    "application/json; charset=utf-8")
                return
            try:
                from io import BytesIO  # noqa: PLC0415
                from openpyxl import Workbook  # noqa: PLC0415
            except ImportError:
                self._send(500, json.dumps({
                    "error": "کتابخانهٔ openpyxl نصب نیست — در همان پوشه: "
                             "pip install openpyxl"},
                    ensure_ascii=False).encode("utf-8"),
                    "application/json; charset=utf-8")
                return
            wb = Workbook()
            wb.remove(wb.active)
            notes: list[str] = []
            con = sqlite3.connect(str(db), check_same_thread=False)
            # ۱) سطرهای ذخیره‌شدهٔ بانک خام — همان چیزی که بازپخش می‌خواند
            ws = wb.create_sheet("بانک خام")
            try:
                db_rows = con.execute(
                    f"SELECT {','.join(_RAW_COLS)} FROM raw_snapshots ORDER BY id").fetchall()
            except sqlite3.Error:
                db_rows = []
            ws.append(list(_RAW_COLS))
            for r in db_rows:
                ws.append(list(r))
            notes.append(f"بانک خام: {len(db_rows)} سطر ذخیره‌شده (از جمع‌آوری لحظه‌ای و سابقهٔ دقیقه‌ای)")
            # ۲) پاسخ خام دقیقه‌ای tradersarena — عیناً آنچه آدرس histo-momentums می‌دهد
            try:
                raw_days = con.execute(
                    "SELECT date_greg, payload FROM arena_momentum_raw ORDER BY date_greg DESC"
                ).fetchall()
            except sqlite3.Error:
                raw_days = []
            for greg, payload in raw_days:
                ws2 = wb.create_sheet(f"پاسخ خام {greg}")
                try:
                    items = _find_items(json.loads(payload)) or []
                except Exception:
                    items = []
                    ws2.append(["پاسخ غیر JSON — متن خام:"])
                    ws2.append([str(payload)[:2000]])
                if items:
                    first = items[0]
                    if isinstance(first, dict):
                        keys = list(first.keys())
                        ws2.append(keys)
                        for it in items:
                            ws2.append([_xl_safe(it.get(k)) for k in keys])
                        notes.append(f"پاسخ خام {greg}: {len(items)} آیتم — "
                                     f"ستون‌ها: {', '.join(keys[:25])}"
                                     + ("…" if len(keys) > 25 else ""))
                    elif isinstance(first, (list, tuple)):
                        ws2.append([f"ستون {i+1}" for i in range(len(first))])
                        for it in items:
                            vals = list(it) if isinstance(it, (list, tuple)) else [it]
                            ws2.append([_xl_safe(v) for v in vals])
                        notes.append(f"پاسخ خام {greg}: {len(items)} آیتم — آرایهٔ خام "
                                     f"{len(first)} ستونی (این را بفرستید تا نگاشت شود)")
                    else:
                        ws2.append(["مقدار"])
                        for it in items:
                            ws2.append([_xl_safe(it)])
                else:
                    ws2.append(["بدون آیتم قابل استخراج"])
            if not raw_days:
                notes.append("پاسخ خامی ذخیره نشده — «↩ پرکردن سابقهٔ دقیقه‌ای» با کوکی هنوز "
                             "روی این نماد اجرا نشده یا پاسخ نگرفته")
            con.close()
            # ۳) اسنپ‌شات لحظه‌ای فعلی از همان endpoint زنده
            ins = (p.get("ins", [""])[0] or "").strip() or \
                _arena_resolve_ins(self.root, name) or ""
            ws3 = wb.create_sheet("اسنپ‌شات لحظه‌ای فعلی")
            if ins:
                try:
                    row = exp._arena_row(str(ins), name)
                    if row:
                        for k, v in row.items():
                            ws3.append([k, v])
                    else:
                        ws3.append(["پاسخ زنده خالی بود"])
                except Exception as e:
                    ws3.append([f"خطای دریافت زنده: {e}"])
            else:
                ws3.append(["کد نماد (ins_code) معلوم نیست — در ردیف پرتفوی پر کنید"])
            # ۴) گزارش
            ws4 = wb.create_sheet("گزارش")
            for ln in notes:
                ws4.append([ln])
            ws4.append(["این فایل را برای سازنده بفرستید — با ستون‌های «پاسخ خام» نگاشت "
                        "کامل و همهٔ اطلاعات لحظه‌ای روز به بانک خام وصل می‌شود"])
            buf = BytesIO()
            wb.save(buf)
            self._send(200, buf.getvalue(),
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       'attachment; filename="bank_export.xlsx"')
        elif path == "/api/ui_state":  # پرتفوی/شروط/پریست‌های مشترک مرورگرها
            f = self.root / "data" / "ui_state.json"
            try:
                body = f.read_bytes() if f.exists() else b"{}"
                self._send(200, body, "application/json; charset=utf-8")
            except OSError as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
        elif path in ("/", "/portfoli.html", "/index.html"):
            for f in (HERE / "portfoli.html", self.root / "portfoli.html"):
                if f.exists():
                    self._send(200, f.read_bytes(), "text/html; charset=utf-8")
                    return
            self._send(404, "portfoli.html کنار portfoli_server.py نیست.".encode("utf-8"),
                       "text/plain; charset=utf-8")
        elif path == "/history":  # داشبورد سابقهٔ نمادها
            for f in (HERE / "history.html", self.root / "history.html"):
                if f.exists():
                    self._send(200, f.read_bytes(), "text/html; charset=utf-8")
                    return
            self._send(404, "history.html کنار portfoli_server.py نیست.".encode("utf-8"),
                       "text/plain; charset=utf-8")
        elif path == "/dash_panels.js":  # داشبورد مشترک شروط/پیش‌فرض‌ها/پرتفوی
            for f in (HERE / "dash_panels.js", self.root / "dash_panels.js"):
                if f.exists():
                    self._send(200, f.read_bytes(), "text/javascript; charset=utf-8")
                    return
            self._send(404, "dash_panels.js کنار portfoli_server.py نیست.".encode("utf-8"),
                       "text/plain; charset=utf-8")
        elif path == "/api/hexport":  # گزارش اکسل سابقه — همان ستون‌های جدول history.html
            try:
                p = urllib.parse.parse_qs(qs)
                sym = (p.get("symbol", ["*"])[0] or "*").strip()
                # http.server خط درخواست را latin-1 می‌خواند — اگر مرورگر/ابزار
                # بایت‌های خام UTF-8 فرستاده باشد همین‌جا باز می‌شود
                try:
                    sym = sym.encode("latin-1").decode("utf-8")
                except (UnicodeDecodeError, UnicodeEncodeError):
                    pass
                xls = _history_export_xlsx(self.root, sym)
                if sym == "*":
                    fname = "سابقهٔ همهٔ نمادها.xlsx"
                else:
                    fname = f"سابقهٔ {sym}.xlsx"
                self.send_response(200)
                self.send_header("Content-Type",
                                 "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                self.send_header("Content-Length", str(len(xls)))
                self.send_header(
                    "Content-Disposition",
                    f"attachment; filename=\"history_export.xlsx\"; "
                    f"filename*=UTF-8''{urllib.parse.quote(fname)}")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(xls)
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
        elif path == "/api/hdata":  # دادهٔ داشبورد سابقه — از بانک خام history.sqlite
            try:
                import history_dashboard
                p = urllib.parse.parse_qs(qs)
                syms = [s.strip() for s in p.get("symbols", [""])[0].split(",") if s.strip()]
                # پیش‌فرض latest=1 ← فقط بروزترین سطر هر نماد (بازشدن سریع)؛
                # latest=0 ← کل تاریخچه (انتخاب یک نماد یا «کل تاریخچه»)؛
                # latest=k ← آخرین k روز هر نماد — کنترل «n روز قبل» صفحهٔ سابقه:
                # کاربر n روز قبل را می‌خواهد، کلاینت latest=n+1 می‌فرستد
                latest_raw = p.get("latest", ["1"])[0]
                latest_n = None if latest_raw == "0" else max(1, int(latest_raw or "1"))
                out = history_dashboard.build_history_data(self.root, syms or None,
                                                           latest_n=latest_n)
                # نمادهای پرتفوی (ui_state) اول لیست و با ⭐ — درخواست کاربر:
                # «داشبورد سابقه از نمادهای پرتفوی استفاده کند»
                pf_names = _pf_symbol_names(self.root)
                if pf_names and out.get("symbols"):
                    rank = {n: i for i, n in enumerate(pf_names)}
                    out["symbols"].sort(key=lambda s: (rank.get(s["name"], 9_999),))
                    for s in out["symbols"]:
                        s["pf"] = s["name"] in rank
                if pf_names:
                    # نمادهای پرتفوی که هنوز سابقه‌ای در بانک ندارند — صفحه
                    # راهنمایی نشان می‌دهد تا کاربر ندانسته فکر کند «بروز نیست»
                    have = {s["name"] for s in out.get("symbols", [])}
                    out["pf_missing"] = [n for n in pf_names if n not in have]
                self._send(200, json.dumps(out, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
        elif path == "/api/pf_autosync":  # وضعیت همگام‌سازی خودکار پرتفوی
            res = _PF_SYNC_STATE.get("last_result") or {}
            try:
                tail = (self.root / "data" / "pf_autosync.log").read_text(
                    encoding="utf-8", errors="replace").splitlines()[-30:]
            except OSError:
                tail = []
            self._send(200, json.dumps({
                "ok": True, "last_result": res, "log_tail": tail,
                "error": _PF_SYNC_STATE.get("error"),
                "beat": _PF_SYNC_STATE.get("beat"),
                "samplers": {k: v for k, v in _ARENA_SAMPLERS.items()}},
                ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
        elif path.endswith(".json"):  # فایل‌های replay/دادهٔ کنار پروژه
            for f in (HERE / path.lstrip("/"), self.root / path.lstrip("/")):
                if f.exists() and f.is_file():
                    self._send(200, f.read_bytes(), "application/json; charset=utf-8")
                    return
            self._send(404, b"json not found", "text/plain; charset=utf-8")
        else:
            self._send(404, b"not found", "text/plain; charset=utf-8")

    def do_POST(self) -> None:
        path, _, _ = self.path.partition("?")
        if path == "/api/export":
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0 or n > 30_000_000:
                    raise ValueError("حجم درخواست خروجی نامعتبر است")
                data = json.loads(self.rfile.read(n).decode("utf-8"))
                xls = _replay_export_xlsx(data, self.root)
                fname = f"portfoli_replay_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
                self.send_response(200)
                self.send_header(
                    "Content-Type",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                self.send_header("Content-Length", str(len(xls)))
                self.send_header(
                    "Content-Disposition",
                    "attachment; filename=\"portfoli_export.xlsx\"; filename*=UTF-8''"
                    + urllib.parse.quote(fname))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(xls)
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
        elif path == "/api/hexport":  # اکسل سابقه با ستون‌های انتخابی داشبورد
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0 or n > 5_000_000:
                    raise ValueError("درخواست خروجی نامعتبر است")
                body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                sym = str(body.get("symbol") or "*")
                xls = _history_export_xlsx(self.root, sym, body.get("cols"))
                fname = ("سابقهٔ همهٔ نمادها.xlsx" if sym == "*"
                         else f"سابقهٔ {sym}.xlsx")
                self.send_response(200)
                self.send_header(
                    "Content-Type",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                self.send_header("Content-Length", str(len(xls)))
                self.send_header(
                    "Content-Disposition",
                    "attachment; filename=\"portfoli_export.xlsx\"; filename*=UTF-8''"
                    + urllib.parse.quote(fname))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(xls)
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
        elif path == "/api/hcollect_pf":  # سابقهٔ روزانهٔ نمادهای پرتفوی ← history.sqlite
            try:
                import requests as _rq
                import history_collector as hc
                items = _pf_items(self.root)
                if not items:
                    self._send(400, json.dumps({
                        "error": "پرتفوی خالی است — اول در پنل پرتفوی نمادها را وارد کنید"},
                        ensure_ascii=False).encode("utf-8"),
                        "application/json; charset=utf-8")
                    return
                db = self.root / "data" / "raw" / "history.sqlite"
                conn = hc.init_db(db)
                log: list[str] = []
                okc = 0
                with _rq.Session() as ses:
                    for it in items:
                        name, ins = it["name"], it.get("ins") or ""
                        if not ins:
                            ins = _arena_resolve_ins(self.root, name) or ""
                        if not ins:
                            log.append(f"✗ {name}: کد نماد پیدا نشد — فیلد «کد نماد» پرتفوی")
                            continue
                        try:
                            res = hc.collect_symbol(ses, conn, name, str(ins), 400)
                            okc += 1
                            log.append(f"✓ {name}: +{res.get('added')} روز جدید، "
                                       f"{res.get('refreshed')} بروزرسانی آخرین روز — "
                                       f"تا {res.get('newest') or '?'}")
                        except Exception as e:
                            log.append(f"✗ {name}: {str(e)[:110]}")
                conn.close()
                self._send(200, json.dumps({
                    "ok": okc > 0, "collected": okc, "total": len(items), "log": log,
                    "note": "حالا داشبورد سابقه این نمادها را با ⭐ نشان می‌دهد"},
                    ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
        elif path == "/api/hcollect":  # اجرای history_collector + بایگانی سابقه در portfoli_history
            try:
                import subprocess
                days = 30  # حداقل ۳۰ روز دیفالت — تا ۹۰ روز قابل بایگانی
                n = int(self.headers.get("Content-Length") or 0)
                if n:
                    body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                    days = min(max(int(body.get("days", 30)), 30), 90)
                script = self.root / "history_collector.py"
                if not script.exists():
                    script = HERE / "history_collector.py"
                # ۱) سابقهٔ خام از TSETMC — تاریخ‌های موجود دست‌نخورده، فقط روز
                #    جدید + بازنویسی آخرین روز پاسخ (خواست کاربر)
                proc = subprocess.run(
                    [sys.executable, str(script), "--days", "400"],
                    capture_output=True, text=True, timeout=600, cwd=str(self.root))
                lines = (proc.stdout or "").strip().splitlines()
                # خط خلاصهٔ جمع‌آوری (روز جدید / به‌روزرسانی آخرین روز / ردشده‌ها)
                summary = next((ln for ln in lines if ln.startswith("✓ این اجرا")), "")
                log = lines[-40:]
                # ۲) بایگانی محاسبه‌ها تا N روز گذشته در portfoli_history.sqlite
                import history_dashboard
                bf = history_dashboard.backfill_portfoli_history(self.root, days)
                self._send(200, json.dumps({
                    "ok": proc.returncode == 0 and bf.get("ok"),
                    "log": log,
                    "collect_summary": summary,
                    "backfilled": bf.get("added"),
                    "updated": bf.get("updated"),
                    "archive_days": bf.get("days"),
                    "last_dates": bf.get("last_dates"),
                }, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            except subprocess.TimeoutExpired:
                self._send(504, json.dumps({"error": "جمع‌آوری بیش از ۱۰ دقیقه طول کشید"},
                                           ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
        elif path == "/api/hcollect_local":  # جمع‌آوری سابقه از اکسل‌های لوکال tradersarena
            try:
                import base64
                import history_local_collector as hlc
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}
                days = min(max(int(body.get("days", 30)), 30), 90)
                up_files = [(f.get("name", "file.xlsx"),
                             base64.b64decode(f.get("b64", "")))
                            for f in body.get("files", []) if f.get("b64")]
                folder = (body.get("folder") or body.get("path") or "").strip()
                res = hlc.collect(self.root, folder=folder or None,
                                  files=up_files or None, days=days)
                res["days"] = days
                self._send(200, json.dumps(res, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)},
                                           ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
        elif path == "/api/ui_state":  # ذخیرهٔ پرتفوی/شروط/پریست‌ها — مشترک بین مرورگرها
            # با این مسیر، تعریف پرتفوی (نماد + درصد وزنی) و شروط و پریست‌های
            # ستون در data/ui_state.json کنار پروژه می‌نشیند؛ صفحهٔ لایو و سابقه
            # هنگام بالا آمدن نسخهٔ تازه‌تر سرور را برمی‌دارند — بنابراین تعریف‌ها
            # بین مرورگرها و حتی بین file:// و http://localhost یکسان می‌مانند
            # و با پاک‌شدن کش مرورگر هم از بین نمی‌روند (درخواست کاربر).
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0 or n > 2_000_000:
                    raise ValueError("حجم وضعیت نامعتبر است")
                body = self.rfile.read(n)
                json.loads(body.decode("utf-8"))  # اعتبارسنجی JSON
                f = self.root / "data" / "ui_state.json"
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(body)
                # پرتفوی عوض شد؟ کارگر همگام‌سازی را بیدار کن — سابقهٔ TSETMC
                # نمادهای تازه + شروع نمونه‌گیر لحظه‌ای، خودکار و بدون دکمه
                _PF_SYNC_EVENT.set()
                self._send(200, b'{"ok":true}', "application/json; charset=utf-8")
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
        else:
            self._send(404, b"not found", "text/plain; charset=utf-8")

    def do_OPTIONS(self) -> None:  # preflight — اگر مرورگر بخواهد
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args) -> None:  # بی‌صدا — فقط خطاها در main چاپ می‌شوند
        pass


def main() -> None:
    ap = argparse.ArgumentParser(description="سرور لایو داشبورد portfoli")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--root", default=None,
                    help="ریشهٔ پروژهٔ TSE_Screener (پیش‌فرض: پوشهٔ همین اسکریپت)")
    ap.add_argument("--no-browser", action="store_true", help="باز کردن خودکار مرورگر انجام نشود")
    args = ap.parse_args()

    Handler.root = Path(args.root) if args.root else HERE
    # ریشهٔ پروژه هم در sys.path — history_dashboard/early_warning از ریشهٔ --root
    # پیدا می‌شوند حتی وقتی سرور از پکیج تستِ جدا از پروژه اجرا می‌شود
    if Handler.root != HERE:
        sys.path.insert(0, str(Handler.root))
    url = f"http://localhost:{args.port}/"
    print(f"✓ داشبورد لایو portfoli → {url}")
    print("  دادهٔ لایو از بانک‌های خام؛ تازه‌سازی خودکار هر ۳۰ ثانیه. توقف: Ctrl+C")
    # همگام‌سازی خودکار پرتفوی: سابقهٔ روزانهٔ TSETMC + شروع نمونه‌گیر لحظه‌ای —
    # همین حالا و بعد از هر تغییر پرتفوی، بدون هیچ دکمه‌ای
    _start_pf_autosync(Handler.root)
    print("  همگام‌سازی خودکار پرتفوی فعال — سابقهٔ TSETMC و نمونه‌گیر لحظه‌ای بدون دکمه")
    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
    except KeyboardInterrupt:
        print("\n✓ سرور متوقف شد")


if __name__ == "__main__":
    main()
