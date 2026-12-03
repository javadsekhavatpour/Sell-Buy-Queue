/* ═══════════════════════════════════════════════════════════════════════════
   dash_panels.js — داشبورد مشترک مدیریت (درخواست کاربر ۱۴۰۵-۰۹-۰۸)
   سه تب روی هر صفحهٔ جدول‌دار (دیده‌بان لایو، سابقهٔ نمادها و…):
     ⚡ شروط      — گروه ۱ «مقدار ستون»: فیلد + مقدار/٪تغییر نسبت به جلسهٔ قبل + بیش/کمتر + آستانه
                   گروه ۲ «مقایسه ۲ ستونی»: (فیلد ±عمل ±عدد) قیاس (فیلد ±عمل ±عدد) با >/</=
     🎛 پیش‌فرض‌ها — ساخت مجموعه‌ستون پیش‌فرض با عنوان دلخواه؛ تیکِ گروه = انتخاب همهٔ
                   فیلدهای گروه، بعد حذفِ دستیِ تک‌فیلدها؛ ذخیره/اعمال/ویرایش — مشترک بین صفحات
     💼 پرتفوی   — تعریف نماد + درصد وزنی؛ جایگزین فهرست ثابت نمادها؛ ترتیب جداول =
                   وزن نزولی
   قواعد/پریست‌ها/پرتفوی در localStorage مشترک ذخیره می‌شوند تا در همهٔ صفحات در
   دسترس باشند؛ فیلدهای هر صفحه را صاحبِ همان صفحه با init() می‌دهد. شرطی که
   فیلدش در صفحهٔ فعلی نیست، سنجیده نمی‌شود ولی از فهرست حذف نمی‌گردد.
   مصرف در صفحه:
     DashPanels.init({page, fields:[{en,fa,group}], num(r,en), hist(r,en),
                      rows(), applyCols(cols), onRules(), onPortfolio(), demo?})
     DashPanels.open("rules"|"presets"|"pf") / toggle()
     DashPanels.rulesActive() / activeCount() / ruleHits(r) / rowHit(r,hits) / ruleText(ru)
     DashPanels.portfolio()  ← {items:[{name,weight}], only}
   ═══════════════════════════════════════════════════════════════════════════ */
"use strict";
(function(){
const LS_RULES  = "pf_rules_v1", LS_RMODE = "pf_rules_mode_v1",
      LS_PRESETS = "pf_user_presets_v1", LS_PF = "pf_portfolio_v1",
      LS_RRULES = "pf_user_rules_v1", LS_RSEED = "pf_rulepresets_seeded_v1";
/* کلید خاموش/روشن جمع‌آوری لحظه‌ای tradersarena در داشبورد پرتفوی — تصمیم
   کاربر: «پروژه جمع‌آوری اطلاعات لحظه‌ای فعلاً متوقف می‌کنم … بانک‌های raw
   فقط توسط raw_collector ساخته شود». با false، به‌جای دکمه‌های 💾/📡/⏪ فقط
   «🔍 چک با Raw_collector» + «🔄 ریستارت Raw_collector» می‌ماند. سرور هم
   هم‌زمان مسیرهای arena را با ARENA_COLLECT_ENABLED=False قفل می‌کند. */
const PF_ARENA_COLLECT = false;
const load = k => { try{ return JSON.parse(localStorage.getItem(k)); }catch(e){ return null; } };
const save = (k, v) => { try{ localStorage.setItem(k, JSON.stringify(v)); }catch(e){ } };

/* ───────── وضعیت مشترک ───────── */
let adapter = null, viewEl = null, curTab = "rules";
let rules = load(LS_RULES) || [];
rules.forEach(r => { if (!r.type) r.type = "col"; });   // قواعد قدیمی = گروه ۱
let rulesMode = load(LS_RMODE) || "all";
let presets = load(LS_PRESETS) || [];
/* مجموعه‌شرط‌های نام‌دار — درخواست کاربر: «شروطی که تعریف می‌کنیم تحت نامی
   ذخیره شود تا در جداول قابل استفاده باشد». ساختار مثل پریست ستون‌ها:
   [{id, title, rules, mode}] — بین همهٔ صفحات مشترک و با سرور همگام. */
let rulePresets = load(LS_RRULES) || [];
let pf = load(LS_PF);
if (!pf || !Array.isArray(pf.items))
  pf = {items: (pf && Array.isArray(pf.items)) ? pf.items : [], only: true};
const listeners = [];
const notify = () => listeners.forEach(f => { try{ f(); }catch(e){ /* صفحه */ } });
const uiTs = () => Number(load("pf_ui_ts_v1")) || 0;
const persistRules = () => { save(LS_RULES, rules); save("pf_ui_ts_v1", Date.now()); scheduleRemoteSave(); };
const persistRulePresets = () => { save(LS_RRULES, rulePresets);
                                   save("pf_ui_ts_v1", Date.now()); scheduleRemoteSave(); };
const persistAll = () => { save(LS_RULES, rules); save(LS_RMODE, rulesMode);
                           save(LS_PRESETS, presets); save(LS_RRULES, rulePresets);
                           save(LS_PF, pf);
                           save("pf_ui_ts_v1", Date.now()); scheduleRemoteSave(); };

/* ───────── همگام‌سازی وضعیت با سرور (درخواست کاربر: پرتفوی قبلی دوباره وارد نشود) ─────────
   سرور وضعیت را در data/ui_state.json نگه می‌دارد (GET/POST /api/ui_state) و
   صفحه هنگام بالا آمدن، نسخهٔ تازه‌ترِ سرور را برمی‌دارد. نتیجه: پرتفوی/شروط/
   پریست‌ها بین مرورگرها و بین file:// و http://localhost یکسان می‌مانند و با
   پاک‌شدن کش مرورگر هم از بین نمی‌روند. */
let apiBase, remoteTimer = null;
/* apiBase: "" یا ""↦function یعنی «همان‌مبدأ» (fetch نسبی)؛ undefined یعنی
   صفحه بدون سرور (فایل خالی) — همگام‌سازی غیرفعال */
const apiBaseNow = () => typeof apiBase === "function" ? apiBase() : apiBase;
const syncOn = () => { const b = apiBaseNow(); return b !== null && b !== undefined; };
/* فراخوانی تاب‌آور API پرتفوی — درخواست کاربر بعد از خطای «سرور در دسترس نیست»
   با سرورِ روشن: اگر صفحه از مبدأ دیگری باز شده باشد (سرور جمع‌آور دیگر یا
   file://)، اول همان‌مبدأ امتحان می‌شود، بعد 8017/127.0.0.1 — مبدأ درست کش
   می‌شود و پیام خطا هم دقیق می‌گوید چه چیزی پاسخ نداد */
let pfBaseOk = null;
async function pfFetch(urlPath, opts){
  const tries = [];
  const b = pfBaseOk !== null ? pfBaseOk : apiBaseNow();
  if (b !== null && b !== undefined) tries.push(b);
  for (const c of ["", "http://localhost:8017", "http://127.0.0.1:8017"])
    if (!tries.includes(c)) tries.push(c);
  let lastErr = "";
  for (const base of tries){
    try{
      const r = await fetch(base + urlPath, Object.assign({cache: "no-store"}, opts || {}));
      let j;
      try{ j = await r.json(); }
      catch(_){
        lastErr = `پاسخ غیرJSON از «${base || "همان‌مبدأ"}» — آن پورت سرور دیگری است یا portfoli_server قدیمی هنوز روشن است؛ فرایند قدیمی را کامل ببندید و دوباره اجرا کنید`;
        continue;
      }
      pfBaseOk = base;
      return j;
    }catch(e){
      lastErr = `اتصال به «${base || "همان‌مبدأ"}» ممکن نشد`;
    }
  }
  throw new Error(lastErr || "هیچ سروری پاسخ نداد");
}
function pushRemote(){
  if (!syncOn()) return;
  try{
    fetch(apiBaseNow() + "/api/ui_state", {method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({pf, rules, rulesMode, presets, rulePresets, ts: Date.now()})}
    ).catch(() => {});
  }catch(e){ /* سرور نیست — فقط localStorage */ }
}
function scheduleRemoteSave(){
  if (!syncOn()) return;
  clearTimeout(remoteTimer);
  remoteTimer = setTimeout(pushRemote, 600);
}
function pullRemote(){
  if (!syncOn()) return;
  try{
    fetch(apiBaseNow() + "/api/ui_state", {cache: "no-store"})
      .then(r => r.ok ? r.json() : null).then(st => {
        if (!st || typeof st !== "object" || !Number(st.ts)) return;
        if (Number(st.ts) <= uiTs()) return;   // محلی تازه‌تر — سرور دست‌نخورده
        if (Array.isArray(st.rules)){ rules = st.rules; rules.forEach(r => { if (!r.type) r.type = "col"; }); }
        if (st.rulesMode) rulesMode = st.rulesMode;
        if (Array.isArray(st.presets)) presets = st.presets;
        if (Array.isArray(st.rulePresets)) rulePresets = st.rulePresets;
        if (st.pf && Array.isArray(st.pf.items))
          pf = {items: st.pf.items, only: st.pf.only !== false};
        persistAll();
        if (viewEl && !viewEl.hidden) showTab(curTab);
        notify();
      }).catch(() => {});
  }catch(e){ }
}

/* ───────── سنجش قواعد ───────── */
const AR_OPS = {none: "بدون عمل", add: "جمع (+)", sub: "تفریق (−)",
                mul: "ضرب (×)", div: "تقسیم (÷)"};
const CMP_OPS = {gt: "بیشتر از", lt: "کمتر از", eq: "مساوی با"};
const faName = en => {
  const f = (adapter.fields || []).find(x => x.en === en);
  if (f) return f.fa;
  const g = REGISTRY.find(x => x.en === en);   // رجیستری واحد — نام فارسی در همهٔ صفحات
  return g ? g.fa : null;
};
const faOrKey = en => faName(en) || ("«" + en + "» — خارج از رجیستری مشترک");
/* ───────── رجیستری واحد فیلدها — یک لیست برای همهٔ داشبوردها ─────────
   درخواست کاربر: «هرجایی پیش‌فرض‌ها و شروط که تعریف می‌شود باید یکی باشد نه
   اینکه در هر داشبورد متفاوت باشد» + «تعداد ستون‌ها در پنجرهٔ انتخاب ستون‌ها
   در داشبوردها یکی نیست» + «در یک داشبورد شرط تعریف می‌شود در دیگری
   Last_price - در این صفحه ناموجود». این لیست union همهٔ فیلدهای همهٔ
   داشبوردهاست: پنجرهٔ ⚡ شروط و 🎛 پیش‌فرض‌ها (اینجا) و پنجرهٔ انتخاب ستون‌ها
   (هر دو صفحه) همه از همین لیست می‌سازند — تعداد و ترتیب یکسان.
   فیلدِ داده‌نداشتهٔ صفحهٔ فعلی: در انتخابگر ستون خاکستری+تیک‌نخوردنی،
   در دراپ‌داون شرط آزاد — شرطش در این صفحه فقط برقرار نمی‌شود (null) و
   در صفحهٔ دارای داده همان شرط کار می‌کند؛ دیگر پیام «ناموجود» وجود ندارد.
   نگهداری: scripts/gen_registry.py این بلوک را از GROUPS/HFIELDS صفحات
   تولید و درج می‌کند — فیلد تازه را در صفحه تعریف کنید و دوباره اجرا کنید. */
const REGISTRY = [
  {en: "date_jalali", fa: "تاریخ شمسی", group: "وضعیت بازار"},
  {en: "fetch_hms", fa: "زمان دقیق", group: "وضعیت بازار"},
  {en: "symbol", fa: "نماد", group: "وضعیت بازار"},
  {en: "market_phase", fa: "فاز بازار", group: "وضعیت بازار"},
  {en: "symbol_status", fa: "وضعیت نماد", group: "وضعیت بازار"},
  {en: "data_status", fa: "وضعیت داده", group: "وضعیت بازار"},
  {en: "fetch_error", fa: "خطای دریافت", group: "وضعیت بازار"},
  {en: "last_price", fa: "آخرین قیمت", group: "قیمت‌ها"},
  {en: "close_price", fa: "قیمت پایانی", group: "قیمت‌ها"},
  {en: "open_price", fa: "اولین قیمت", group: "قیمت‌ها"},
  {en: "yesterday_price", fa: "قیمت دیروز", group: "قیمت‌ها"},
  {en: "daily_high", fa: "بالاترین روز", group: "قیمت‌ها"},
  {en: "daily_low", fa: "پایین‌ترین روز", group: "قیمت‌ها"},
  {en: "min_allowed_price", fa: "کف مجاز", group: "قیمت‌ها"},
  {en: "max_allowed_price", fa: "سقف مجاز", group: "قیمت‌ها"},
  {en: "best_bid", fa: "بهترین خرید", group: "بهترین قیمت و مجموع"},
  {en: "bid_volume", fa: "حجم خرید", group: "بهترین قیمت و مجموع"},
  {en: "best_ask", fa: "بهترین فروش", group: "بهترین قیمت و مجموع"},
  {en: "ask_volume", fa: "حجم فروش", group: "بهترین قیمت و مجموع"},
  {en: "buy_order_count", fa: "تعداد سفارش خرید", group: "بهترین قیمت و مجموع"},
  {en: "sell_order_count", fa: "تعداد سفارش فروش", group: "بهترین قیمت و مجموع"},
  {en: "bid_price_1", fa: "bid_price_1", group: "پنج ردیف خرید"},
  {en: "bid_vol_1", fa: "bid_vol_1", group: "پنج ردیف خرید"},
  {en: "bid_count_1", fa: "bid_count_1", group: "پنج ردیف خرید"},
  {en: "bid_price_2", fa: "bid_price_2", group: "پنج ردیف خرید"},
  {en: "bid_vol_2", fa: "bid_vol_2", group: "پنج ردیف خرید"},
  {en: "bid_count_2", fa: "bid_count_2", group: "پنج ردیف خرید"},
  {en: "bid_price_3", fa: "bid_price_3", group: "پنج ردیف خرید"},
  {en: "bid_vol_3", fa: "bid_vol_3", group: "پنج ردیف خرید"},
  {en: "bid_count_3", fa: "bid_count_3", group: "پنج ردیف خرید"},
  {en: "bid_price_4", fa: "bid_price_4", group: "پنج ردیف خرید"},
  {en: "bid_vol_4", fa: "bid_vol_4", group: "پنج ردیف خرید"},
  {en: "bid_count_4", fa: "bid_count_4", group: "پنج ردیف خرید"},
  {en: "bid_price_5", fa: "bid_price_5", group: "پنج ردیف خرید"},
  {en: "bid_vol_5", fa: "bid_vol_5", group: "پنج ردیف خرید"},
  {en: "bid_count_5", fa: "bid_count_5", group: "پنج ردیف خرید"},
  {en: "ask_price_1", fa: "ask_price_1", group: "پنج ردیف فروش"},
  {en: "ask_vol_1", fa: "ask_vol_1", group: "پنج ردیف فروش"},
  {en: "ask_count_1", fa: "ask_count_1", group: "پنج ردیف فروش"},
  {en: "ask_price_2", fa: "ask_price_2", group: "پنج ردیف فروش"},
  {en: "ask_vol_2", fa: "ask_vol_2", group: "پنج ردیف فروش"},
  {en: "ask_count_2", fa: "ask_count_2", group: "پنج ردیف فروش"},
  {en: "ask_price_3", fa: "ask_price_3", group: "پنج ردیف فروش"},
  {en: "ask_vol_3", fa: "ask_vol_3", group: "پنج ردیف فروش"},
  {en: "ask_count_3", fa: "ask_count_3", group: "پنج ردیف فروش"},
  {en: "ask_price_4", fa: "ask_price_4", group: "پنج ردیف فروش"},
  {en: "ask_vol_4", fa: "ask_vol_4", group: "پنج ردیف فروش"},
  {en: "ask_count_4", fa: "ask_count_4", group: "پنج ردیف فروش"},
  {en: "ask_price_5", fa: "ask_price_5", group: "پنج ردیف فروش"},
  {en: "ask_vol_5", fa: "ask_vol_5", group: "پنج ردیف فروش"},
  {en: "ask_count_5", fa: "ask_count_5", group: "پنج ردیف فروش"},
  {en: "total_volume", fa: "حجم کل", group: "تجمعی"},
  {en: "total_value", fa: "ارزش کل", group: "تجمعی"},
  {en: "total_count", fa: "تعداد معامله کل", group: "تجمعی"},
  {en: "volume_basis", fa: "حجم مبنا", group: "تجمعی"},
  {en: "interval_volume", fa: "حجم بازه", group: "تجمعی"},
  {en: "interval_value", fa: "ارزش بازه", group: "تجمعی"},
  {en: "interval_count", fa: "تعداد بازه", group: "تجمعی"},
  {en: "real_buy_count", fa: "خریداران حقیقی", group: "حقیقی/حقوقی"},
  {en: "real_buy_volume", fa: "حجم خرید حقیقی", group: "حقیقی/حقوقی"},
  {en: "real_buy_value", fa: "ارزش خرید حقیقی", group: "حقیقی/حقوقی"},
  {en: "real_sell_count", fa: "فروشندگان حقیقی", group: "حقیقی/حقوقی"},
  {en: "real_sell_volume", fa: "حجم فروش حقیقی", group: "حقیقی/حقوقی"},
  {en: "real_sell_value", fa: "ارزش فروش حقیقی", group: "حقیقی/حقوقی"},
  {en: "legal_buy_count", fa: "خریداران حقوقی", group: "حقیقی/حقوقی"},
  {en: "legal_buy_volume", fa: "حجم خرید حقوقی", group: "حقیقی/حقوقی"},
  {en: "legal_buy_value", fa: "ارزش خرید حقوقی", group: "حقیقی/حقوقی"},
  {en: "legal_sell_count", fa: "فروشندگان حقوقی", group: "حقیقی/حقوقی"},
  {en: "legal_sell_volume", fa: "حجم فروش حقوقی", group: "حقیقی/حقوقی"},
  {en: "legal_sell_value", fa: "ارزش فروش حقوقی", group: "حقیقی/حقوقی"},
  {en: "interval_real_buy_volume", fa: "حجم خرید حقیقی بازه", group: "حقیقی/حقوقی"},
  {en: "interval_real_sell_volume", fa: "حجم فروش حقیقی بازه", group: "حقیقی/حقوقی"},
  {en: "code_diff", fa: "اختلاف کدهای خرید و فروش حقیقی", group: "تغییرات"},
  {en: "per_capita_diff", fa: "اختلاف سرانه خرید و فروش حقیقی", group: "تغییرات"},
  {en: "real_value_diff", fa: "تفاوت ارزش خرید و فروش حقیقی", group: "تغییرات"},
  {en: "legal_value_diff", fa: "تفاوت ارزش خرید و فروش حقوقی", group: "تغییرات"},
  {en: "buyer_power_count", fa: "قدرت خرید تعداد (حقیقی)", group: "شاخص‌های مشتق"},
  {en: "buyer_power", fa: "قدرت خرید سرانه (حقیقی)", group: "شاخص‌های مشتق"},
  {en: "per_capita_buy_real", fa: "سرانه خرید", group: "شاخص‌های مشتق"},
  {en: "per_capita_sell_real", fa: "سرانه فروش", group: "شاخص‌های مشتق"},
  {en: "real_money_flow", fa: "ورود/خروج پول حقیقی", group: "شاخص‌های مشتق"},
  {en: "real_money_flow_ratio", fa: "نسبت پول حقیقی", group: "شاخص‌های مشتق"},
  {en: "money_flow_ratio_pct", fa: "نسبت ورود پول ٪", group: "شاخص‌های مشتق"},
  {en: "mf_ratio_5d_pct", fa: "نسبت ۵ روزه ورود پول ٪", group: "شاخص‌های مشتق"},
  {en: "mf_ratio_30d_pct", fa: "نسبت ۳۰ روزه ورود پول ٪", group: "شاخص‌های مشتق"},
  {en: "volume_ratio_5d_pct", fa: "نسبت ۵ روزه حجم ٪", group: "شاخص‌های مشتق"},
  {en: "volume_ratio_30d_pct", fa: "نسبت ۳۰ روزه حجم ٪", group: "شاخص‌های مشتق"},
  {en: "buy_sell_amount_side", fa: "از نظر مبلغ خرید یا فروش", group: "شاخص‌های مشتق"},
  {en: "buyer_seller_count_ratio", fa: "نسبت تعداد خریدار به فروشنده", group: "شاخص‌های مشتق"},
  {en: "price_reaction_score", fa: "امتیاز واکنش قیمت", group: "شاخص‌های مشتق"},
  {en: "hist_close_price", fa: "قیمت پایانی", group: "جلسهٔ قبل"},
  {en: "hist_real_money_flow", fa: "ورود/خروج پول حقیقی", group: "جلسهٔ قبل"},
  {en: "hist_real_money_flow_ratio", fa: "نسبت پول حقیقی", group: "جلسهٔ قبل"},
  {en: "hist_total_value", fa: "ارزش کل", group: "جلسهٔ قبل"},
  {en: "hist_total_volume", fa: "حجم کل", group: "جلسهٔ قبل"},
  {en: "hist_per_capita_buy_real", fa: "سرانه خرید", group: "جلسهٔ قبل"},
  {en: "hist_per_capita_sell_real", fa: "سرانه فروش", group: "جلسهٔ قبل"},
  {en: "hist_buyer_power", fa: "قدرت خرید سرانه (حقیقی)", group: "جلسهٔ قبل"},
  {en: "hist_real_buy_count", fa: "تعداد خریدار حقیقی", group: "جلسهٔ قبل"},
  {en: "hist_real_sell_count", fa: "تعداد فروشنده حقیقی", group: "جلسهٔ قبل"},
  {en: "hist_buyer_power_count", fa: "قدرت خرید تعداد (حقیقی)", group: "جلسهٔ قبل"},
  {en: "hist_code_diff", fa: "اختلاف کدهای خرید و فروش حقیقی", group: "جلسهٔ قبل"},
  {en: "hist_per_capita_diff", fa: "اختلاف سرانه خرید و فروش حقیقی", group: "جلسهٔ قبل"},
  {en: "hist_buyer_seller_count_ratio", fa: "نسبت تعداد خریدار به فروشنده", group: "جلسهٔ قبل"},
  {en: "flow_avg5_rial", fa: "میانگین ۵ روزه ورود پول (ریال)", group: "جلسهٔ قبل"},
  {en: "flow_avg10_rial", fa: "میانگین ۱۰ روزه ورود پول (ریال)", group: "جلسهٔ قبل"},
  {en: "flow_avg20_rial", fa: "میانگین ۲۰ روزه ورود پول (ریال)", group: "جلسهٔ قبل"},
  {en: "flow_avg30_rial", fa: "میانگین ۳۰ روزه ورود پول (ریال)", group: "جلسهٔ قبل"},
  {en: "vol_avg5", fa: "میانگین ۵ روزه حجم (سهم)", group: "جلسهٔ قبل"},
  {en: "vol_avg10", fa: "میانگین ۱۰ روزه حجم (سهم)", group: "جلسهٔ قبل"},
  {en: "vol_avg20", fa: "میانگین ۲۰ روزه حجم (سهم)", group: "جلسهٔ قبل"},
  {en: "vol_avg30", fa: "میانگین ۳۰ روزه حجم (سهم)", group: "جلسهٔ قبل"},
  {en: "val_avg5", fa: "میانگین ۵ روزه ارزش معاملات", group: "جلسهٔ قبل"},
  {en: "val_avg10", fa: "میانگین ۱۰ روزه ارزش معاملات", group: "جلسهٔ قبل"},
  {en: "val_avg20", fa: "میانگین ۲۰ روزه ارزش معاملات", group: "جلسهٔ قبل"},
  {en: "val_avg30", fa: "میانگین ۳۰ روزه ارزش معاملات", group: "جلسهٔ قبل"},
  {en: "buy_power_avg5", fa: "میانگین قدرت خرید ۵ روز", group: "جلسهٔ قبل"},
  {en: "buy_power_avg10", fa: "میانگین قدرت خرید ۱۰ روز", group: "جلسهٔ قبل"},
  {en: "buy_power_avg20", fa: "میانگین قدرت خرید ۲۰ روز", group: "جلسهٔ قبل"},
  {en: "buy_power_avg30", fa: "میانگین قدرت خرید ۳۰ روز", group: "جلسهٔ قبل"},
  {en: "flow5_avg_abs", fa: "میانگین قدرت مطلق ورود پول ۵ روز اخیر (ریال)", group: "جلسهٔ قبل"},
  {en: "flow30_avg_abs", fa: "میانگین قدرت مطلق ورود پول ۳۰ روز اخیر (ریال)", group: "جلسهٔ قبل"},
  {en: "flow_ratio_recent_avg", fa: "میانگین نسبت ورود پول (N نمادهٔ اخیر)", group: "روند جلسه"},
  {en: "avg_session_total_value", fa: "میانگین وزنی ارزش معاملات از ابتدای جلسه", group: "روند جلسه"},
  {en: "avg_session_per_capita_buy", fa: "میانگین وزنی سرانه خرید از ابتدای جلسه", group: "روند جلسه"},
  {en: "avg_session_per_capita_sell", fa: "میانگین وزنی سرانه فروش از ابتدای جلسه", group: "روند جلسه"},
  {en: "avg_session_buyer_power", fa: "میانگین وزنی قدرت خرید سرانه (حقیقی) از ابتدای جلسه", group: "روند جلسه"},
  {en: "avg_session_real_buy_count", fa: "میانگین وزنی تعداد خریدار حقیقی از ابتدای جلسه", group: "روند جلسه"},
  {en: "avg_session_real_sell_count", fa: "میانگین وزنی تعداد فروشنده حقیقی از ابتدای جلسه", group: "روند جلسه"},
  {en: "avg_session_legal_buy_count", fa: "میانگین وزنی تعداد خریدار حقوقی از ابتدای جلسه", group: "روند جلسه"},
  {en: "avg_session_legal_sell_count", fa: "میانگین وزنی تعداد فروشنده حقوقی از ابتدای جلسه", group: "روند جلسه"},
  {en: "avg_session_real_buy_value", fa: "میانگین وزنی ارزش خرید حقیقی از ابتدای جلسه", group: "روند جلسه"},
  {en: "avg_session_real_sell_value", fa: "میانگین وزنی ارزش فروش حقیقی از ابتدای جلسه", group: "روند جلسه"},
  {en: "trend_flow_session", fa: "روند ورود پول از ابتدای جلسه", group: "روند جلسه"},
  {en: "trend_flow_recent", fa: "روند ورود پول (N نمادهٔ اخیر)", group: "روند جلسه"},
  {en: "trend_power_session", fa: "روند قدرت خرید سرانه (حقیقی) از ابتدای جلسه", group: "روند جلسه"},
  {en: "trend_power_recent", fa: "روند قدرت خرید سرانه (حقیقی) (N نمادهٔ اخیر)", group: "روند جلسه"},
  {en: "trend_price_volatility", fa: "روند نوسان قیمت پایانی", group: "روند جلسه"},
  {en: "trend_flow_volatility", fa: "روند پول حقیقی", group: "روند جلسه"},
  {en: "trend_divergence", fa: "واژگونی روند", group: "روند جلسه"},
  {en: "completeness", fa: "داده کامل", group: "کیفیت داده"},
  {en: "missing_count", fa: "فیلدهای مفقود", group: "کیفیت داده"},
  {en: "pct_last", fa: "٪ نوسان لحظه‌ای", group: "نوسان"},
  {en: "pct_close", fa: "٪ نوسان پایانی", group: "نوسان"},
  {en: "flow_rial", fa: "ورود پول (ریال)", group: "ورود پول"},
  {en: "trade_volume", fa: "حجم روز", group: "حجم"},
  {en: "buy_power", fa: "قدرت خرید روز", group: "قدرت خرید"},
  {en: "bs_count_ratio", fa: "تعداد خریدار به فروشنده", group: "سایر"},
  {en: "real_buy_pct", fa: "درصد خرید حقیقی از کل", group: "سایر"},
  {en: "reaction_pct", fa: "واکنش قیمت (٪)", group: "سایر"},
  {en: "money_flow_pct", fa: "درصد ورود پول از کل معاملات", group: "ورود پول"},
  {en: "mf5_pct", fa: "ورود پول نسبت به میانگین ۵ روزه (٪)", group: "ورود پول"},
  {en: "mf30_pct", fa: "ورود پول نسبت به میانگین ۳۰ روزه (٪)", group: "ورود پول"},
  {en: "vol5_pct", fa: "حجم نسبت به میانگین ۵ روزه (٪)", group: "حجم"},
  {en: "vol30_pct", fa: "حجم نسبت به میانگین ۳۰ روزه (٪)", group: "حجم"},
];
const unifiedFields = () => REGISTRY.slice();
/* فیلدهای عددی — برای دراپ‌داون شروط؛ از رجیستری واحد (لیست یکسان در همهٔ
   داشبوردها). فیلدهای متنی (وضعیت/روند/تاریخ و…) قیاس عددی بی‌معنا دارند و
   فقط در «پیش‌فرض‌ها» (ستون‌ها) مجازند. فیلدِ داده‌نداشتهٔ این صفحه هم در
   لیست هست — شرطش فقط برقرار نمی‌شود؛ در صفحهٔ دارایِ داده کار می‌کند. */
const numFields = () => unifiedFields()
  .filter(f => !(adapter.isText && adapter.isText(f.en)));
function sideVal(r, s){
  if (!adapter || !adapter.num) return null;
  /* کندل جاری/کندل قبل (درخواست کاربر): هر طرف مقایسهٔ ۲ ستونی می‌تواند به‌جای
     مقدارِ همین ردیف، مقدار «کندل قبل» همان فیلد را مبنا بگیرد — مثال:
     «ورود پول ×1.2 بیشتر از ورود پول ×1 [کندل قبل]». سابقه از adapter.hist؛
     اگر نداشت یا نامعتبر بود، شرط برقرار نمی‌شود (null). */
  let f = null;
  if (s.h === "prev" && adapter.hist){
    const p = adapter.hist(r, s.en);
    if (p !== null && p !== undefined && isFinite(Number(p))) f = Number(p);
  } else {
    f = adapter.num(r, s.en);
  }
  if (f === null || f === undefined || !isFinite(f)) return null;
  const n = Number(s.num);
  switch (s.ar){
    case "add": return isFinite(n) ? f + n : null;
    case "sub": return isFinite(n) ? f - n : null;
    case "mul": return isFinite(n) ? f * n : null;
    case "div": return (isFinite(n) && n !== 0) ? f / n : null;
    default:    return f;
  }
}
function evalRule(r, ru){
  if (ru.type === "cmp2"){
    const lv = sideVal(r, ru.L), rv = sideVal(r, ru.R);
    if (lv === null || rv === null) return null;
    const eps = 1e-9 * Math.max(1, Math.abs(lv), Math.abs(rv));
    const hit = ru.cmp === "gt" ? lv > rv
              : ru.cmp === "lt" ? lv < rv
              : Math.abs(lv - rv) <= eps;      // eq با رواداری
    return {hit, cur: lv, cur2: rv};
  }
  let cur = adapter.num(r, ru.en);
  cur = (cur === null || cur === undefined) ? NaN : Number(cur);
  if (ru.mode === "chg"){   // ٪ تغییر نسبت به جلسهٔ قبل — مقدار مبنا از adapter.hist
    const p = adapter.hist ? adapter.hist(r, ru.en) : NaN;
    if (!isFinite(cur) || !isFinite(Number(p)) || !Number(p)) return null;
    cur = (cur - Number(p)) / Math.abs(Number(p)) * 100;
  }
  const th = Number(ru.value);
  if (!isFinite(cur) || !isFinite(th)) return null;
  return {hit: ru.op === "gt" ? cur > th : cur < th, cur};
}
const activeRules = () => rules.filter(ru => ru.on !== false);
const rulesActive = () => activeRules().length > 0;
const activeCount = () => activeRules().length;
function ruleHits(r){
  const out = [];
  if (!rulesActive()) return out;
  for (const ru of activeRules()){
    const res = evalRule(r, ru);
    if (res && res.hit)
      out.push({rule: ru, en: ru.type === "cmp2" ? ru.L.en : ru.en,
                desc: ruleText(ru), cur: res.cur, cur2: res.cur2});
  }
  return out;
}
function rowHit(r, hits){
  const on = activeRules();
  if (!on.length) return false;
  const hs = hits || ruleHits(r);
  const hitSet = new Set(hs.map(h => h.rule.id));
  return rulesMode === "any" ? on.some(ru => hitSet.has(ru.id))
                             : on.every(ru => hitSet.has(ru.id));
}
function ruleText(ru){
  if (ru.type === "cmp2"){
    const side = s => `${faOrKey(s.en)}` +
      (s.ar && s.ar !== "none" ? ` ${AR_OPS[s.ar].replace(/ \(.+\)/, "")} ${s.num}` : "") +
      (s.h === "prev" ? " [کندل قبل]" : "");
    return `مقایسه ۲ ستونی: ${side(ru.L)} ${CMP_OPS[ru.cmp] || ru.cmp} ${side(ru.R)}`;
  }
  return `${faOrKey(ru.en)} — ${ru.mode === "chg" ? "٪تغییر نسبت به جلسهٔ قبل" : "مقدار"}` +
         ` ${ru.op === "gt" ? "بیشتر از" : "کمتر از"} ${ru.value}`;
}

/* ───────── CSS داشبورد — یک‌بار تزریق می‌شود ───────── */
const CSS = `
.dp-view{position:fixed;inset:0;z-index:60;background:var(--dp-bg,#eef1f6);
         display:flex;flex-direction:column;overflow:auto;padding:12px 16px}
.dp-view[hidden]{display:none}
.dp-head{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px}
.dp-title{background:#4a72c4;color:#fff;border:1px solid #3c5ea8;border-radius:6px;
          padding:6px 18px;font-weight:700;font-size:16px;white-space:nowrap}
.dp-tabbtn{background:#fff;border:1px solid #c9d3e4;border-radius:6px;padding:6px 14px;
           font:inherit;cursor:pointer;white-space:nowrap}
.dp-tabbtn.on{background:#4a72c4;color:#fff;border-color:#4a72c4}
.dp-chip{border:1px solid #c9d3e4;background:#fff;border-radius:6px;padding:4px 12px;
         font-size:12.5px;color:#41506b}
.dp-btn{background:#fff;border:1px solid #c9d3e4;border-radius:6px;padding:6px 14px;
        font:inherit;cursor:pointer;white-space:nowrap}
.dp-btn:hover{background:#dce6f8}
.dp-btn.primary{background:#4a72c4;color:#fff;border-color:#3c5ea8}
.dp-btn.del{border-color:#d93025;color:#d93025}
.dp-row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;background:#fff;
        border:1px solid #c9d3e4;border-radius:10px;padding:8px 10px;margin-bottom:8px}
.dp-row.off{opacity:.55}
.dp-row select,.dp-row input[type=number],.dp-row input[type=text]{font:inherit;
  border:1px solid #c9d3e4;border-radius:8px;padding:5px 8px;background:#fff}
.dp-row input[type=number]{width:110px;direction:ltr;text-align:left}
.dp-row input[type=text]{min-width:120px}
.dp-fld{min-width:190px;max-width:100%}
.dp-hits{flex:1;min-width:170px;font-size:11.5px;color:#8a93a6}
.dp-hits b{color:#1c2b45}
.dp-tag{background:#eef3ff;border:1px solid #b7c6e6;color:#2f5597;border-radius:6px;
        padding:2px 10px;font-size:11px;font-weight:700;white-space:nowrap}
.dp-tag.cmp2{background:#fff6e0;border-color:#e8c96a;color:#7a5b00}
.dp-on{accent-color:#4a72c4;transform:scale(1.3);margin-inline-end:2px}
.dp-note{font-size:12px;color:#41506b;margin:4px 2px 10px;line-height:1.9}
.dp-gblock{background:#fff;border:1px solid #c9d3e4;border-radius:10px;
           padding:8px 12px;margin-bottom:8px}
.dp-ghead{display:flex;gap:10px;align-items:center;font-weight:700;font-size:13px;
          padding-bottom:4px;border-bottom:1px dashed #dfe6f2;margin-bottom:6px}
.dp-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));
         gap:2px 12px}
.dp-ci{display:flex;gap:6px;align-items:center;padding:2px 6px;border-radius:5px;
       font-size:12.5px}
.dp-ci:hover{background:#dce6f8}
.dp-ci input{accent-color:#4a72c4}
tr.dp-hit td{background:#fffbe6}
tr.dp-hit td:first-child{box-shadow:inset 3px 0 0 #f0c419}
.dp-badge{background:#ffe066;color:#6b4e00;font-weight:700;border-radius:3px;
          padding:0 4px;box-shadow:0 0 0 1px #d9b300;cursor:help;font-size:11px}
.dp-pfw{display:inline-block;background:#e8f2e4;border:1px solid #9dc98d;color:#2f6b1e;
        border-radius:5px;padding:0 6px;font-size:10px;font-weight:700}
@media (max-width:640px){
  .dp-view{padding:8px}
  .dp-row input[type=number]{width:88px}
  .dp-fld{min-width:140px}
}`;

function ensureView(){
  if (viewEl) return viewEl;
  const st = document.createElement("style");
  st.id = "dp-style"; st.textContent = CSS;
  document.head.appendChild(st);
  viewEl = document.createElement("div");
  viewEl.className = "dp-view"; viewEl.hidden = true;
  viewEl.innerHTML = `
  <div class="dp-head">
    <div class="dp-title">🧭 داشبورد مدیریت</div>
    <button class="dp-tabbtn" data-tab="rules">⚡ شروط</button>
    <button class="dp-tabbtn" data-tab="presets">🎛 پیش‌فرض‌ها</button>
    <button class="dp-tabbtn" data-tab="pf">💼 پرتفوی</button>
    <span class="dp-chip" id="dp-pageinfo"></span>
    <span style="flex:1"></span>
    <button class="dp-btn primary" id="dp-close">✕ بازگشت به جدول</button>
  </div>
  <div class="dp-pane" data-pane="rules">
    <div class="dp-row" style="background:transparent;border:none;padding:4px 2px">
      <button class="dp-btn" id="dp-add-col">➕ شرط «مقدار ستون»</button>
      <button class="dp-btn" id="dp-add-cmp2">➕ شرط «مقایسه ۲ ستونی»</button>
      <button class="dp-btn" id="dp-demo" hidden>شروط پیشنهادی</button>
      <button class="dp-btn del" id="dp-clear">حذف همه</button>
      <label class="dp-chip" title="ته‌رنگ سطر: همه = سطری که هر شروطش برقرار است (AND)، هرکدام = کافی است یکی برقرار شود (OR)">ترکیب سطر:
        <select id="dp-mode"><option value="all">همهٔ شروط</option><option value="any">هرکدام</option></select>
      </label>
    </div>
    <div class="dp-row">
      <span class="dp-tag">مجموعه‌شرط با نام</span>
      <input type="text" id="dp-rulep-title" placeholder="عنوان مجموعهٔ شرط (مثلاً: ورود پول قوی)" title="شروط فعلیِ این صفحه با این عنوان ذخیره می‌شود؛ تعریف بین همهٔ داشبوردها مشترک است و با سرور همگام می‌ماند">
      <button class="dp-btn primary" id="dp-rulep-save" title="همهٔ شروط فعلی + حالت «ترکیب سطر» با این عنوان ذخیره می‌شود؛ بعداً در هر جدول با دکمهٔ ⚡ (نوار بالا یا همین‌جا) قابل اعمال است">💾 ذخیرهٔ شروط فعلی</button>
      <select id="dp-rulep-sel" title="مجموعه‌شرط‌های ذخیره‌شده"></select>
      <button class="dp-btn" id="dp-rulep-load" title="شروط فعلی این جدول را با همین مجموعه جایگزین می‌کند (شروط قبلی حذف می‌شوند)">📥 جایگزینی</button>
      <button class="dp-btn" id="dp-rulep-add" title="شرط‌های این مجموعه به شروط فعلی اضافه می‌شوند — شروط قبلی می‌مانند">➕ افزودن</button>
      <button class="dp-btn" id="dp-rulep-upd" title="همین مجموعهٔ ذخیره‌شده با شروطِ فعلی به‌روزرسانی می‌شود (بعد از تغییر شروط، تغییر را در مجموعه بنویسید)">✏️ به‌روزرسانی</button>
      <button class="dp-btn del" id="dp-rulep-del" title="حذف کامل این مجموعهٔ ذخیره‌شده">🗑</button>
    </div>
    <div class="dp-note">گروه ۱ «مقدار ستون»: فیلد + (مقدار یا ٪تغییر نسبت به جلسهٔ قبل) + کمتر/بیشتر + عدد آستانه.
      گروه ۲ «مقایسه ۲ ستونی»: هر طرف = فیلد + عمل چهارگانه (+ − × ÷) + عدد؛ قیاس دو طرف با بیشتر/کمتر/مساوی.
      شرطِ برقرار → نشان زرد ⚡ روی سلول فیلد (طرف اول در مقایسه ۲ ستونی) + ته‌رنگ سطر.</div>
    <div id="dp-rules-list"></div>
  </div>
  <div class="dp-pane" data-pane="presets" hidden>
    <div class="dp-note">مجموعه‌ستون پیش‌فرض بسازید: عنوان بگذارید، تیکِ هر «گروه» همهٔ فیلدهای آن گروه
      را انتخاب می‌کند و بعد می‌توانید تک‌تک حذف کنید. «اعمال» همان ستون‌ها را روی صفحهٔ فعلی
      می‌گذارد؛ تعریف‌ها بین همهٔ صفحات مشترک است — ستون‌های هم‌مفهوم بین صفحات خودکار نگاشت
      می‌شوند (مثل «حجم کل» دیده‌بان ↔ «حجم روز» سابقه) و فیلدهای واقعاً ناموجود با پیام رد می‌شوند.</div>
    <div class="dp-row">
      <input type="text" id="dp-preset-title" placeholder="عنوان پیش‌فرض (مثلاً: پورتفوی من)">
      <button class="dp-btn primary" id="dp-preset-save">💾 ذخیره</button>
      <button class="dp-btn" id="dp-preset-cancel" hidden>انصراف از ویرایش</button>
    </div>
    <div id="dp-preset-editor"></div>
    <div id="dp-preset-list"></div>
  </div>
  <div class="dp-pane" data-pane="pf" hidden>
    <div class="dp-note">نمادهای پرتفوی و درصد وزنی هرکدام را تعریف کنید. این فهرست جای «تعداد
      نمادهای ثابت» می‌نشیند: جداول همین نمادها را نشان می‌دهند و ترتیبشان بر اساس وزن،
      از بیشترین به کمترین است. تعریف بین همهٔ صفحات مشترک است.</div>
    <div class="dp-row">
      <label class="dp-chip"><input type="checkbox" id="dp-pf-only"> فقط نمادهای پرتفوی در جداول</label>
      <button class="dp-btn" id="dp-pf-add">➕ افزودن نماد</button>
      <span class="dp-chip" id="dp-pf-sum">جمع وزن: —</span>
    </div>
    <div id="dp-pf-list"></div>
    <div class="dp-row">
      ${PF_ARENA_COLLECT ? `
      <button class="dp-btn primary" id="dp-pf-collect" title="برای همهٔ نمادهای پرتفوی، نمونه‌گیری لحظه‌ای از tradersarena.ir را روشن می‌کند — هر ~۳۰ ثانیه یک نمونهٔ کامل (قیمت‌ها، ۵ ردیف خرید/فروش، خریدار/فروشندهٔ حقیقی و حقوقی) در بانک خام همان نماد ثبت می‌شود؛ از همان لحظه بازپخش و جدولِ نمادهایی که جمع‌آور نداشتند (مثل فکور) هم کار می‌کند">💾 جمع‌آوری لحظه‌ای پرتفوی</button>
      <button class="dp-btn" id="dp-pf-collect-stop" title="توقف همهٔ نمونه‌گیرهای روشن">⏹ توقف جمع‌آوری</button>`
      : `
      <button class="dp-btn primary" id="dp-raw-check" title="مقایسهٔ نمادهای پرتفوی با لیست جمع‌آوری raw_collector (config/symbols.json) — نماد غایب با کد نمادش به لیست اضافه می‌شود؛ raw_collector کانفیگ را هر دوره تازه می‌خواند و در دورهٔ بعدی (~۳۰ ثانیه) جمع‌آوری‌اش را شروع می‌کند — از این ساعت به بعد">🔍 چک با Raw_collector</button>
      <button class="dp-btn" id="dp-raw-restart" title="فرایند raw_collector را با PID می‌بندد و دوباره مستقل اجرا می‌کند — برای وقتی که فرایند خاموش/خراب است؛ جمع‌آوری از همین ساعت و تاریخ به بعد شروع می‌شود (دقیقه‌های قبل بانک ندارند). لاگ فرایند: data/raw_collector.log">🔄 ریستارت Raw_collector</button>`}
    </div>
    ${PF_ARENA_COLLECT ? `
    <div class="dp-row">
      <input type="password" id="dp-pf-cookie" placeholder="کوکی لاگین tradersarena (برای سابقهٔ دقیقه‌ای)" title="چطور؟ F12 ← تب Network ← یک درخواست به tradersarena.ir ← Request Headers ← مقدار کامل Cookie را کپی کنید. سشن عمومی است و نیازی به بازکردن صفحهٔ نماد خاص نیست؛ روی سرور در data/arena_cookie.txt ذخیره می‌شود" style="min-width:200px">
      <label class="dp-chip"><input type="number" id="dp-pf-hdays" value="3" min="1" max="20" style="width:52px"> روز گذشته</label>
      <button class="dp-btn" id="dp-pf-hist" title="برای هر نماد پرتفوی، تاریخچهٔ دقیقه‌ای روزهای گذشته را از tradersarena.ir می‌گیرد و سطرها را در بانک خام همان نماد می‌ریزد — بعد از آن بازپخش/سابقهٔ همان روزها کامل می‌شود">↩ پرکردن سابقهٔ دقیقه‌ای</button>
      <button class="dp-btn" id="dp-pf-today" title="بدون کوکی و بدون لاگین: از APIهای عمومی TSETMC، هر دقیقهٔ معاملهٔ امروز از ~۹ صبح تا الان (باز/بیشینه/کمینه/بسته/حجم تجمعی + دفتر ۵ ردیف خرید/فروش از BestLimits) را در بانک خام همان نماد می‌ریزد — برای نماد تازهٔ پرتفوی که جمع‌آورش دیر روشن شده">⏪ پرکردن از ابتدای روز</button>
    </div>` : ""}
    <div class="dp-note" id="dp-pf-collect-status">${PF_ARENA_COLLECT
      ? "با زدن «💾 جمع‌آوری لحظه‌ای پرتفوی»، برای هر نماد کد نماد (ins_code) از کش/پیکربندی/جستجوی TSETMC پیدا می‌شود؛ اگر پیدا نشد، آن را در فیلد «کد نماد» همان ردیف وارد کنید و دوباره بزنید. تا وقتی بازار بسته است اسنپ‌شات ثابت می‌ماند و فقط یک سطر ثبت می‌شود — در جلسهٔ معاملاتی زنده هر ~۳۰ ثانیه سطر جدید اضافه می‌شود. برای روزهای گذشته از «↩ پرکردن سابقهٔ دقیقه‌ای» با کوکی لاگین استفاده کنید."
      : "بانک‌های raw فقط از raw_collector ساخته می‌شود — چک خودکار: هر نماد پرتفوی که در لیست جمع‌آوری نباشد خودکار به symbols.json اضافه می‌شود و raw_collector در دورهٔ بعدی جمعش می‌کند (بدون ری‌استارت). «🔄 ریستارت» فقط وقتی لازم است که فرایند خاموش/خراب است. نماد تازه فقط از «ساعت و تاریخِ اجرا» به بعد جمع می‌شود؛ سابقهٔ روزهای گذشته‌اش با همگام‌سازی روزانهٔ TSETMC در داشبورد سابقه پر می‌شود."}</div>
  </div>`;
  document.body.appendChild(viewEl);
  // تب‌ها
  viewEl.querySelectorAll("[data-tab]").forEach(b => b.addEventListener("click", () => showTab(b.dataset.tab)));
  viewEl.querySelector("#dp-close").addEventListener("click", close);
  // شروط
  viewEl.querySelector("#dp-add-col").addEventListener("click", () => {
    rules.push({id: Date.now() + Math.random(), type: "col",
                en: firstNumField() || (adapter.fields[0] || {}).en,
                mode: "val", op: "gt", value: 0, on: true});
    persistRules(); renderRules(); notify();
  });
  viewEl.querySelector("#dp-add-cmp2").addEventListener("click", () => {
    const f1 = firstNumField(), f2 = (adapter.fields[1] || {}).en || f1;
    rules.push({id: Date.now() + Math.random(), type: "cmp2", on: true,
                L: {en: f1, ar: "none", num: 0, h: "cur"}, cmp: "gt",
                R: {en: f2, ar: "none", num: 0, h: "cur"}});
    persistRules(); renderRules(); notify();
  });
  viewEl.querySelector("#dp-demo").addEventListener("click", () => {
    (adapter.demo || []).forEach((d, i) =>
      rules.push(Object.assign({id: Date.now() + 1 + i, on: true}, d)));
    persistRules(); renderRules(); notify();
  });
  viewEl.querySelector("#dp-clear").addEventListener("click", () => {
    rules = []; persistRules(); renderRules(); notify();
  });
  const modeSel = viewEl.querySelector("#dp-mode");
  modeSel.value = rulesMode;
  modeSel.addEventListener("change", () => {
    rulesMode = modeSel.value; save(LS_RMODE, rulesMode); renderRules(); notify();
  });
  /* مجموعه‌شرط‌های نام‌دار (درخواست کاربر: «شروطی که تعریف می‌کنیم تحت نامی
     ذخیره شود تا در جداول قابل استفاده باشد») — ذخیره/جایگزینی/افزودن/
     به‌روزرسانی/حذف؛ اعمال از همین‌جا یا دکمهٔ ⚡ نوار بالای هر جدول */
  const rulepSel = viewEl.querySelector("#dp-rulep-sel");
  viewEl.querySelector("#dp-rulep-save").addEventListener("click", () => {
    const title = viewEl.querySelector("#dp-rulep-title").value.trim();
    if (!title){ alert("برای مجموعهٔ شرط عنوان بنویسید"); return; }
    if (!rules.length){ alert("اول شرط تعریف کنید — لیست شروط خالی است"); return; }
    rulePresets.push({id: Date.now() + Math.random(), title,
                      rules: JSON.parse(JSON.stringify(rules)), mode: rulesMode});
    persistRulePresets(); renderRulePresets(); renderBars();
    viewEl.querySelector("#dp-rulep-title").value = "";
  });
  viewEl.querySelector("#dp-rulep-load").addEventListener("click", () => {
    if (!rulepSel.value){ alert("اول یک مجموعهٔ ذخیره‌شده انتخاب کنید"); return; }
    applyRulePreset(rulepSel.value);
  });
  viewEl.querySelector("#dp-rulep-add").addEventListener("click", () => {
    const p = rulePresets.find(x => String(x.id) === String(rulepSel.value));
    if (!p){ alert("اول یک مجموعهٔ ذخیره‌شده انتخاب کنید"); return; }
    rules = rules.concat(JSON.parse(JSON.stringify(p.rules || [])));
    persistRules(); renderRules(); notify();
  });
  viewEl.querySelector("#dp-rulep-upd").addEventListener("click", () => {
    const p = rulePresets.find(x => String(x.id) === String(rulepSel.value));
    if (!p){ alert("اول یک مجموعهٔ ذخیره‌شده انتخاب کنید"); return; }
    if (!rules.length){ alert("شروط فعلی خالی است — چیزی برای به‌روزرسانی نیست"); return; }
    p.rules = JSON.parse(JSON.stringify(rules)); p.mode = rulesMode;
    persistRulePresets(); renderRulePresets(); renderBars();
  });
  viewEl.querySelector("#dp-rulep-del").addEventListener("click", () => {
    const i = rulePresets.findIndex(x => String(x.id) === String(rulepSel.value));
    if (i < 0){ alert("اول یک مجموعهٔ ذخیره‌شده انتخاب کنید"); return; }
    if (!confirm(`مجموعهٔ شرط «${rulePresets[i].title}» حذف شود؟`)) return;
    rulePresets.splice(i, 1);
    persistRulePresets(); renderRulePresets(); renderBars();
  });
  // پیش‌فرض‌ها — ذخیره/انصراف ویرایشگر
  viewEl.querySelector("#dp-preset-save").addEventListener("click", savePreset);
  viewEl.querySelector("#dp-preset-cancel").addEventListener("click", () => {
    editId = null; editSet = new Set(); renderPresets();
  });
  // پرتفوی
  viewEl.querySelector("#dp-pf-only").addEventListener("change", e => {
    pf.only = e.target.checked; save(LS_PF, pf); renderPf(); notifyPf();
  });
  viewEl.querySelector("#dp-pf-add").addEventListener("click", () => {
    const used = new Set(pf.items.map(i => i.name));
    const name = (adapter.symbols ? adapter.symbols() : []).find(n => !used.has(n)) || "";
    pf.items.push({name, weight: 0}); save(LS_PF, pf); renderPf(); notifyPf();
  });
  /* جمع‌آوری لحظه‌ای tradersarena برای همهٔ نمادهای پرتفوی — درخواست کاربر:
     «یک دکمه ذخیره در هنگام ساخت پرتفوی» تا بانک خام از دادهٔ آنلاین پر شود */
  const pfStatus = () => viewEl.querySelector("#dp-pf-collect-status");
  if (PF_ARENA_COLLECT){   /* جمع‌آوری لحظه‌ای tradersarena — با false کل این بلاک رد می‌شود */
  viewEl.querySelector("#dp-pf-collect").addEventListener("click", async () => {
    const st = pfStatus();
    const names = [...new Set(pf.items.map(i => (i.name || "").trim()))].filter(Boolean);
    if (!names.length){ st.textContent = "اول نمادهای پرتفوی را وارد کنید"; return; }
    st.innerHTML = "در حال شروع نمونه‌گیری…";
    const out = [];
    for (const nm of names){
      const it = pf.items.find(i => (i.name || "").trim() === nm) || {};
      try{
        const q = "symbol=" + encodeURIComponent(nm) +
                  (it.ins ? "&ins=" + encodeURIComponent(it.ins) : "");
        const j = await pfFetch("/api/arena_collect?" + q);
        if (j.error) out.push(`✗ ${nm}: ${j.error}`);
        else if (j.already) out.push(`↻ ${nm}: در حال نمونه‌گیری — ${(j.sampler || {}).samples || 0} نمونه، آخرین: ${(j.sampler || {}).last || "—"}`);
        else out.push(`✓ ${nm}: شروع شد (کد ${j.ins_code}) — هر ~۳۰ ثانیه یک نمونهٔ کامل به بانک خامش اضافه می‌شود`);
      }catch(e){ out.push(`✗ ${nm}: ${e.message}`); }
    }
    st.innerHTML = out.join("<br>");
  });
  viewEl.querySelector("#dp-pf-collect-stop").addEventListener("click", async () => {
    const st = pfStatus();
    const names = [...new Set(pf.items.map(i => (i.name || "").trim()))].filter(Boolean);
    const out = [];
    for (const nm of names){
      try{
        await pfFetch("/api/arena_collect?symbol=" + encodeURIComponent(nm) + "&action=stop");
        out.push(`⏹ ${nm}: متوقف شد`);
      }catch(e){ out.push(`✗ ${nm}: ${e.message}`); }
    }
    st.innerHTML = out.join("<br>");
    pfLiveRefresh();
  });
  /* پرکردن بانک خام از ابتدای روز با APIهای عمومی TSETMC (بدون کوکی) —
     خواست کاربر: فقط نمادهایی که دادهٔ امروز ندارند؛ جمع‌آور روشن یا بانکِ
     پرِ امروز رد می‌شود، بقیه پر می‌شوند */
  viewEl.querySelector("#dp-pf-today").addEventListener("click", async () => {
    const st = pfStatus();
    const names = [...new Set(pf.items.map(i => (i.name || "").trim()))].filter(Boolean);
    if (!names.length){ st.textContent = "اول نمادهای پرتفوی را وارد کنید"; return; }
    st.innerHTML = "در حال بررسی نمادهای فاقد دادهٔ امروز…";
    const out = [];
    for (const nm of names){
      const it = pf.items.find(i => (i.name || "").trim() === nm) || {};
      try{
        const q = "symbol=" + encodeURIComponent(nm) +
                  (it.ins ? "&ins=" + encodeURIComponent(it.ins) : "");
        const j = await pfFetch("/api/pf_backfill_today?" + q);
        if (j.error) out.push(`✗ ${nm}: ${j.error}`);
        else if (j.skip) out.push(`↪ ${nm}: از قبل دارد — ${j.reason || "بانک امروزش پر است یا جمع‌آورش روشن است"}`);
        else out.push(`✓ ${nm}: ${j.added} دقیقهٔ جدید (${j.date_jalali}) از ${j.from_hms} ` +
                      `تا ${j.to_hms} — ${j.skipped} تکراری رد شد؛ بانک خام از فریم بعد در بازپخش/لایو`);
      }catch(e){ out.push(`✗ ${nm}: ${e.message}`); }
    }
    st.innerHTML = out.join("<br>");
  });
  /* سابقهٔ دقیقه‌ای روزهای گذشته با کوکی لاگین — درخواست کاربر: «من سشن باز به
     سایت tradersarena دارم … با Inscode و تاریخ روز در همان آدرس» */
  viewEl.querySelector("#dp-pf-hist").addEventListener("click", async () => {
    const st = pfStatus();
    const ck = viewEl.querySelector("#dp-pf-cookie").value.trim();
    const days = Math.min(Math.max(parseInt(viewEl.querySelector("#dp-pf-hdays").value, 10) || 3, 1), 20);
    const items = pf.items.map(i => ({name: (i.name || "").trim(), ins: (i.ins || "").trim()}))
                          .filter(i => i.name);
    if (!items.length){ st.textContent = "اول نمادهای پرتفوی را وارد کنید"; return; }
    st.innerHTML = "در حال دریافت دقیقه‌های گذشته…";
    const lines = [];
    let keysShown = false;
    for (const it of items){
      try{
        const q = "symbol=" + encodeURIComponent(it.name) +
                  (it.ins ? "&ins=" + encodeURIComponent(it.ins) : "") +
                  "&days=" + days +
                  (ck ? "&cookie=" + encodeURIComponent(ck) : "");
        const j = await pfFetch("/api/arena_history?" + q);
        if (j.error){ lines.push(`✗ ${it.name}: ${j.error}`); continue; }
        lines.push(`✓ ${it.name}: ` + (j.days || [])
          .map(d => `${d.date}: +${d.inserted} (${d.status}${d.note ? " — " + d.note : ""})`)
          .join("؛ "));
        // ساختار واقعی پاسخ — برای بازکردن نگاشت کامل ستون‌ها (یک‌بار نشان داده می‌شود)
        if (!keysShown && j.keys_sample && j.keys_sample.length){
          keysShown = true;
          lines.push(`<span style="direction:ltr;display:inline-block;text-align:left;font-size:11px;max-width:100%;overflow-wrap:anywhere">ستون‌های پاسخ tradersarena: ${j.keys_sample.join(", ")}</span>`);
        }
      }catch(e){ lines.push(`✗ ${it.name}: ${e.message}`); }
    }
    lines.push(ck ? "کوکی روی سرور ذخیره شد (data/arena_cookie.txt) — از دفعهٔ بعد لازم نیست دوباره بدهید"
                  : "از کوکی کش‌شدهٔ سرور استفاده شد؛ اگر خطا گرفتید، کوکی تازه را در فیلد بالا بگذارید");
    st.innerHTML = lines.join("<br>");
  });
  } else {
  /* حالت جدید (تصمیم کاربر): بانک‌های raw فقط از raw_collector —
     چک خودکار نمادهای پرتفوی با لیست جمع‌آوری + دکمهٔ ریستارت فرایند */
  viewEl.querySelector("#dp-raw-check").addEventListener("click", pfRawCheck);
  viewEl.querySelector("#dp-raw-restart").addEventListener("click", pfRawRestart);
  setTimeout(pfRawCheck, 600);   // چک خودکار هنگام بازشدن داشبورد
  }
  return viewEl;
}
/* خروجی اکسل «چه چیزی ذخیره شده» برای یک نماد — درخواست کاربر برای تست:
   سطرهای بانک خام + اسنپ‌شات لحظه‌ای + پاسخ خام دقیقه‌ای tradersarena.
   سطح بالا است چون renderPf (بیرون از ensureView) به آن نیاز دارد. */
async function exportPfXlsx(i){
  const it = (typeof pf !== "undefined" && pf.items && pf.items[i]) || {};
  const name = (it.name || "").trim();
  const st = document.getElementById("dp-pf-collect-status");
  if (!st) return;
  if (!name){ st.textContent = "اول نام نماد را در همان ردیف بنویسید و 📊 را بزنید"; return; }
  const base = apiBaseNow();
  if (base === null || base === undefined){
    st.textContent = "این صفحه بدون سرور باز شده — سرور را با portfoli_server.py بالا بیاورید";
    return;
  }
  st.textContent = `در حال ساخت اکسل «${name}»…`;
  try{
    const q = "symbol=" + encodeURIComponent(name) +
              (it.ins ? "&ins=" + encodeURIComponent(it.ins) : "");
    const r = await fetch(base + "/api/arena_export?" + q, {cache: "no-store"});
    if (!r.ok){
      const j = await r.json().catch(() => null);
      st.textContent = `✗ ${name}: ` + ((j && j.error) || ("HTTP " + r.status));
      return;
    }
    const b = await r.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(b);
    a.download = `بانک_${name}.xlsx`;
    document.body.appendChild(a); a.click(); a.remove();
    st.textContent = `✓ اکسل «${name}» دانلود شد — شیت‌ها: «بانک خام» سطرهای ذخیره‌شده، ` +
      `«اسنپ‌شات لحظه‌ای فعلی»، «پاسخ خام {تاریخ}» عیناً آنچه آدرس histo-momentums می‌دهد، و «گزارش». ` +
      `همین فایل را برای سازنده بفرستید تا نگاشت کامل شود`;
  }catch(e){ st.textContent = `✗ ${name}: سرور در دسترس نیست`; }
}
const firstNumField = () => {
  const fs = numFields();
  return fs.length ? fs[0].en : null;
};

/* ───────── تب شروط ───────── */
function fldOptions(sel){
  const groups = {};
  numFields().forEach(f =>
    (groups[f.group || "سایر"] = groups[f.group || "سایر"] || []).push(f));
  let html = "";
  for (const [g, fs] of Object.entries(groups))
    html += `<optgroup label="${g}">` + fs.map(f =>
      `<option value="${f.en}"${f.en === sel ? " selected" : ""}>${f.fa}</option>`).join("") + "</optgroup>";
  if (sel && !faName(sel))   // فیلد خارج از رجیستری — حفظ شود
    html += `<option value="${sel}" selected>${sel} — خارج از رجیستری</option>`;
  return html;
}
const arOpts = sel => Object.entries(AR_OPS).map(([v, t]) =>
  `<option value="${v}"${v === sel ? " selected" : ""}>${t}</option>`).join("");
const cmpOpts = sel => Object.entries(CMP_OPS).map(([v, t]) =>
  `<option value="${v}"${v === sel ? " selected" : ""}>${t}</option>`).join("");
/* کندل جاری/کندل قبل — مبنا هر طرف مقایسهٔ ۲ ستونی (درخواست کاربر) */
const candleOpts = sel =>
  `<option value="cur"${(sel || "cur") === "cur" ? " selected" : ""}>کندل جاری</option>` +
  `<option value="prev"${sel === "prev" ? " selected" : ""}>کندل قبل</option>`;
function hitsPreview(ru){
  const rows = (adapter.rows ? adapter.rows() : [])
    .map(r => ({r, res: evalRule(r, ru)})).filter(x => x.res && x.res.hit);
  if (!rows.length) return '<span style="color:#8a93a6">هیچ نمادی الان برقرار نیست</span>';
  const names = rows.slice(0, 12).map(x => x.r.symbol).join("، ");
  return `<b>${rows.length} نماد:</b> ${names}${rows.length > 12 ? " …" : ""}`;
}
function renderRulePresets(){
  const sel = viewEl.querySelector("#dp-rulep-sel");
  if (!sel) return;
  sel.innerHTML = rulePresets.length
    ? rulePresets.map(p =>
        `<option value="${p.id}">${p.title} (${(p.rules || []).length} شرط)</option>`).join("")
    : '<option value="">— مجموعهٔ ذخیره‌شده‌ای نیست —</option>';
}
function renderRules(){
  renderRulePresets();
  const list = viewEl.querySelector("#dp-rules-list");
  const demoBtn = viewEl.querySelector("#dp-demo");
  demoBtn.hidden = !adapter.demo;
  if (!rules.length){
    list.innerHTML = '<div class="dp-note" style="padding:18px;text-align:center">شرطی تعریف نشده — یکی از دکمه‌های «➕» یا «شروط پیشنهادی» را بزنید.</div>';
    return;
  }
  list.innerHTML = rules.map((ru, i) => {
    if (ru.type === "cmp2"){
      return `<div class="dp-row${ru.on === false ? " off" : ""}">
        <input type="checkbox" class="dp-on" data-act="on" data-i="${i}"${ru.on === false ? "" : " checked"} title="فعال/غیرفعال">
        <span class="dp-chip">${i + 1}</span>
        <span class="dp-tag cmp2">مقایسه ۲ ستونی</span>
        <span>(</span>
        <select class="dp-fld" data-act="L.en" data-i="${i}">${fldOptions(ru.L.en)}</select>
        <select data-act="L.ar" data-i="${i}" title="عمل محاسباتی">${arOpts(ru.L.ar)}</select>
        <input type="number" step="any" data-act="L.num" data-i="${i}" value="${ru.L.num ?? ""}" title="مقدار عددی طرف اول">
        <select data-act="L.h" data-i="${i}" title="مبنای طرف اول — کندل جاری یا کندل قبل">${candleOpts(ru.L.h)}</select>
        <span>)</span>
        <select data-act="cmp" data-i="${i}" title="شرط قیاس">${cmpOpts(ru.cmp)}</select>
        <span>(</span>
        <select class="dp-fld" data-act="R.en" data-i="${i}">${fldOptions(ru.R.en)}</select>
        <select data-act="R.ar" data-i="${i}" title="عمل محاسباتی">${arOpts(ru.R.ar)}</select>
        <input type="number" step="any" data-act="R.num" data-i="${i}" value="${ru.R.num ?? ""}" title="مقدار عددی طرف دوم">
        <select data-act="R.h" data-i="${i}" title="مبنای طرف دوم — کندل جاری یا کندل قبل">${candleOpts(ru.R.h)}</select>
        <span>)</span>
        <span class="dp-hits">${hitsPreview(ru)}</span>
        <button class="dp-btn del" data-act="del" data-i="${i}" title="حذف شرط">🗑</button>
      </div>`;
    }
    return `<div class="dp-row${ru.on === false ? " off" : ""}">
      <input type="checkbox" class="dp-on" data-act="on" data-i="${i}"${ru.on === false ? "" : " checked"} title="فعال/غیرفعال">
      <span class="dp-chip">${i + 1}</span>
      <span class="dp-tag">مقدار ستون</span>
      <select class="dp-fld" data-act="en" data-i="${i}" title="نام فیلد">${fldOptions(ru.en)}</select>
      <select data-act="mode" data-i="${i}" title="حالت قیاس">
        <option value="val"${ru.mode === "val" ? " selected" : ""}>مقدار</option>
        <option value="chg"${ru.mode === "chg" ? " selected" : ""}>٪ تغییر نسبت به جلسهٔ قبل</option>
      </select>
      <select data-act="op" data-i="${i}" title="قیاس">
        <option value="gt"${ru.op === "gt" ? " selected" : ""}>بیشتر از</option>
        <option value="lt"${ru.op === "lt" ? " selected" : ""}>کمتر از</option>
      </select>
      <input type="number" step="any" data-act="value" data-i="${i}" value="${ru.value ?? ""}" placeholder="مقدار" title="عدد آستانه">
      <span class="dp-hits">${hitsPreview(ru)}</span>
      <button class="dp-btn del" data-act="del" data-i="${i}" title="حذف شرط">🗑</button>
    </div>`;
  }).join("");
  list.querySelectorAll("[data-act]").forEach(el => {
    const i = Number(el.dataset.i), act = el.dataset.act;
    const apply = () => { persistRules(); renderRules(); notify(); };
    if (act === "del") el.addEventListener("click", () => { rules.splice(i, 1); apply(); });
    else if (act === "on") el.addEventListener("change", () => { rules[i].on = el.checked; apply(); });
    else if (act === "L.en" || act === "R.en"){
      el.addEventListener("change", () => { rules[i][act[0]].en = el.value; apply(); });
    } else if (act === "L.ar" || act === "R.ar"){
      el.addEventListener("change", () => { rules[i][act[0]].ar = el.value; apply(); });
    } else if (act === "L.num" || act === "R.num"){
      el.addEventListener("change", () => { rules[i][act[0]].num = Number(el.value); apply(); });
    } else if (act === "L.h" || act === "R.h"){   // کندل جاری / کندل قبل
      el.addEventListener("change", () => { rules[i][act[0]].h = el.value; apply(); });
    } else el.addEventListener("change", () => {
      rules[i][act] = act === "value" ? Number(el.value) : el.value; apply();
    });
  });
}

/* ───────── تب پیش‌فرض‌ها ───────── */
let editId = null, editSet = new Set();
const pageHas = en => (adapter.fields || []).some(f => f.en === en);   // فیلدِ داده‌دار صفحهٔ فعلی
function groupState(gens){   // وضعیت تیک گروه: همه/هیچ/بخشی
  const inC = gens.filter(en => editSet.has(en)).length;
  return inC === 0 ? 0 : inC === gens.length ? 2 : 1;
}
function renderPresets(){
  const ed = viewEl.querySelector("#dp-preset-editor");
  const title = viewEl.querySelector("#dp-preset-title");
  const cancel = viewEl.querySelector("#dp-preset-cancel");
  cancel.hidden = editId === null;
  title.value = editId === null ? title.value
    : (presets.find(p => p.id === editId) || {}).title || "";
  const groups = {};
  unifiedFields().forEach(f =>   // رجیستری واحد — لیست یکسان در همهٔ داشبوردها
    (groups[f.group || "سایر"] = groups[f.group || "سایر"] || []).push(f));
  ed.innerHTML = Object.entries(groups).map(([g, fs]) => {
    const avail = fs.filter(f => pageHas(f.en));
    const gens = avail.map(f => f.en), st = groupState(gens);
    return `<div class="dp-gblock">
      <div class="dp-ghead">
        <label style="display:flex;gap:6px;align-items:center;cursor:pointer">
          <input type="checkbox" data-g="${g}" ${st === 2 ? "checked" : ""}> ${g}
        </label>
        <span class="dp-chip">${fs.length} فیلد — ${avail.length} فعال در این صفحه؛ تیکِ گروه: همهٔ فعال‌ها، دوباره: هیچ</span>
      </div>
      <div class="dp-grid">${fs.map(f =>
        pageHas(f.en)
          ? `<label class="dp-ci"><input type="checkbox" data-en="${f.en}"${editSet.has(f.en) ? " checked" : ""}> ${f.fa}</label>`
          : `<label class="dp-ci" style="opacity:.45" title="در این داشبورد داده ندارد — در صفحهٔ دارایِ داده همان فیلد اعمال/سنجیده می‌شود"><input type="checkbox" disabled${editSet.has(f.en) ? " checked" : ""}> ${f.fa}</label>`).join("")}
      </div></div>`;
  }).join("");
  ed.querySelectorAll("[data-g]").forEach(cb => cb.addEventListener("change", () => {
    const gens = unifiedFields().filter(f => (f.group || "سایر") === cb.dataset.g &&
                                             pageHas(f.en)).map(f => f.en);
    if (cb.checked) gens.forEach(en => editSet.add(en));
    else gens.forEach(en => editSet.delete(en));
    renderPresets();
  }));
  ed.querySelectorAll("[data-en]").forEach(cb => cb.addEventListener("change", () => {
    if (cb.checked) editSet.add(cb.dataset.en); else editSet.delete(cb.dataset.en);
    const block = cb.closest(".dp-gblock"), gcb = block.querySelector("[data-g]");
    const gens = unifiedFields().filter(f => (f.group || "سایر") === gcb.dataset.g &&
                                             pageHas(f.en)).map(f => f.en);
    const st = groupState(gens);
    gcb.checked = st === 2; gcb.indeterminate = st === 1;   // تیک بخشی = مربع
  }));
  const lst = viewEl.querySelector("#dp-preset-list");
  lst.innerHTML = presets.length ? presets.map((p, i) => {
    const n = (p.cols || []).filter(en => pageHas(en)).length;   // داده‌دارِ این صفحه
    return `<div class="dp-row">
      <span class="dp-chip">${i + 1}</span>
      <b>${p.title || "بی‌عنوان"}</b>
      <span class="dp-chip">${n} فیلدِ این صفحه از ${(p.cols || []).length}</span>
      <button class="dp-btn primary" data-pact="apply" data-i="${i}">اعمال روی این صفحه</button>
      <button class="dp-btn" data-pact="edit" data-i="${i}" title="بازکردن همین پریست در ویرایشگر بالا — تیک‌ها را کم/زیاد کنید و «💾 ذخیره» بزنید">✏️ ویرایش ستون‌ها</button>
      <button class="dp-btn" data-pact="snap" data-i="${i}" title="به‌جای تیک‌زدن، ستون‌های نمایانِ همین جدول را عیناً داخل این پریست می‌ریزد — بعد تغییرش دهید و «💾 ذخیره» بزنید">📥 ستون‌های فعلیِ جدول</button>
      <button class="dp-btn del" data-pact="del" data-i="${i}" title="حذف کامل این پریست">🗑 حذف</button>
    </div>`;
  }).join("") : '<div class="dp-note" style="text-align:center;padding:14px">پیش‌فرضی ذخیره نشده — فیلدها را تیک بزنید، عنوان بنویسید و «💾 ذخیره» کنید.</div>';
  lst.querySelectorAll("[data-pact]").forEach(b => b.addEventListener("click", () => {
    const i = Number(b.dataset.i), p = presets[i];
    if (b.dataset.pact === "del"){
      if (!confirm(`پریست «${p.title || "بی‌عنوان"}» حذف شود؟`)) return;
      presets.splice(i, 1);
      persistAll(); renderPresets(); notify();
    }
    else if (b.dataset.pact === "edit"){ editId = p.id; editSet = new Set(p.cols || []); renderPresets(); }
    else if (b.dataset.pact === "snap"){
      editId = p.id;
      editSet = new Set(adapter.cols ? adapter.cols() : (p.cols || []));
      renderPresets();
    }
    else {   // اعمال — با نگاشت هم‌مفهوم‌ها بین صفحات (مثل total_volume→trade_volume)
      applyColPreset(p.id);
    }
  }));
}
function savePreset(){
  const title = viewEl.querySelector("#dp-preset-title").value.trim() || "پیش‌فرض بی‌عنوان";
  const cols = [...editSet];
  if (!cols.length){ alert("حداقل یک فیلد انتخاب کنید"); return; }
  if (editId !== null){
    const p = presets.find(x => x.id === editId);
    if (p){ p.title = title; p.cols = cols; }
  } else {
    presets.push({id: Date.now() + Math.random(), title, cols});
  }
  editId = null; editSet = new Set();
  persistAll(); renderPresets(); notify();
  // پس از ذخیره همان ستون‌ها روی جدول اعمال شوند تا نتیجه بلافاصله دیده شود
  const rc = resolveCols(cols);
  if (rc.cols.length && adapter.applyCols) adapter.applyCols(rc.cols);
}

/* ───────── اعمال پریست‌ها — ساختار واحد برای همهٔ داشبوردها ─────────
   درخواست کاربر: «یک ساختاری تعریف کن که کلیه دکمه‌های تعریفی پیش‌فرض و
   شروط پیش‌فرض برای همه داشبوردها کار کند چون همه اینها جدول دارد نیاز به
   انتخاب ستون و اجرای شرط دارد». هر صفحه فقط:
   ۱) <span id="pf-preset-btns"></span> در نوار ابزارش،
   ۲) یک خط بعد از DashPanels.init:  DashPanels.mountPresetBar("#pf-preset-btns")
   نوار خودش دکمه‌های 🎛 مجموعه‌ستون و ⚡ مجموعه‌شرط را می‌سازد و با هر
   تغییر/همگام‌سازی خودش را تازه می‌کند — بدون توابع per-page مثل
   renderPresetButtons که در برخی صفحات فراموش می‌شد (عامل خرابی history).

   نگاشت بین‌صفحه‌ای (درخواست کاربر: «همچنان در history پیش‌فرض‌ها کار نمی‌کند»):
   دو جدول برای یک مفهوم شناسهٔ متفاوت دارند (دیده‌بان: buyer_power/total_volume/
   money_flow_ratio_pct… — سابقه: buy_power/trade_volume/money_flow_pct…)؛
   پریستِ ذخیره‌شده از صفحهٔ دیگر فقط ۰ تا ۳ فیلد تطبیق می‌گرفت و بقیه بی‌صدا
   رد می‌شد — یعنی «کار نمی‌کرد». جدول خانواده‌ها مفاهیم مشترک را نگاشت می‌کند
   و ستون‌های واقعاً ناموجود با پیام روشن رد می‌شوند. */
const COL_FAMILIES = [   // هر ردیف = یک مفهوم مشترک با شناسهٔ متفاوت در هر صفحه
  ["buy_power", "buyer_power"],                   // قدرت خرید سرانهٔ حقیقی روز
  ["trade_volume", "total_volume"],               // حجم روز
  ["money_flow_pct", "money_flow_ratio_pct"],     // نسبت ورود پول ٪
  ["mf5_pct", "mf_ratio_5d_pct"],                 // نسبت ۵ روزهٔ ورود پول
  ["mf30_pct", "mf_ratio_30d_pct"],               // نسبت ۳۰ روزهٔ ورود پول
  ["vol5_pct", "volume_ratio_5d_pct"],            // حجم نسبت به میانگین ۵ روزه
  ["vol30_pct", "volume_ratio_30d_pct"],          // حجم نسبت به میانگین ۳۰ روزه
  ["bs_count_ratio", "buyer_seller_count_ratio"], // نسبت تعداد خریدار به فروشنده
  ["flow_rial", "real_money_flow"],               // ورود/خروج پول حقیقی (ریال)
];
const aliasOf = en => {   // شناسه‌های هم‌مفهومِ یک شناسه، در همهٔ صفحات
  const fam = COL_FAMILIES.find(f => f.includes(en));
  return fam ? fam.filter(x => x !== en) : [];
};
function resolveCols(cols){
  const have = new Set((adapter.fields || []).map(f => f.en));
  const out = [], skipped = [];
  (cols || []).forEach(c => {
    let id = null;
    if (have.has(c)) id = c;
    else {
      const alt = aliasOf(c).find(a => have.has(a));
      if (alt) id = alt;
    }
    if (id && !out.includes(id)) out.push(id);
    else if (!id) skipped.push(c);
  });
  return {cols: out, skipped};
}
/* نگاشت فیلد یک شرط به معادلِ همین صفحه — «شروط ذخیره‌شده در جداول قابل
   استفاده». معیارِ نگاشت «داده‌دار بودن در صفحهٔ فعلی» است نه داشتنِ نام فارسی
   (faName با fallback رجیستری برای همهٔ فیلدهای شناخته‌شده مقدار دارد). */
const mapFieldEn = en => (!en || pageHas(en)) ? en
  : (aliasOf(en).find(a => pageHas(a)) || en);
const mapRule = ru => {
  const m = JSON.parse(JSON.stringify(ru));
  if (m.type === "cmp2"){ m.L.en = mapFieldEn(m.L.en); m.R.en = mapFieldEn(m.R.en); }
  else m.en = mapFieldEn(m.en);
  return m;
};
function applyColPreset(id){
  const p = presets.find(x => String(x.id) === String(id));
  if (!p || !adapter.applyCols) return;
  const rc = resolveCols(p.cols);
  if (!rc.cols.length){
    alert(`هیچ فیلدی از مجموعهٔ «${p.title || "بی‌عنوان"}» در این صفحه قابل اعمال نیست — ` +
          `${(p.cols || []).length} فیلد ذخیره‌شده مربوط به جدول دیگری است ` +
          `(مثل ستون‌های لحظه‌ای دیده‌بان: ${rc.skipped.slice(0, 3).join("، ")})`);
    return;
  }
  adapter.applyCols(rc.cols);
  if (rc.skipped.length)
    alert(`مجموعهٔ «${p.title || "بی‌عنوان"}» اعمال شد — ${rc.skipped.length} فیلد ` +
          `در این صفحه موجود نبود و رد شد: ${rc.skipped.slice(0, 4).join("، ")}` +
          `${rc.skipped.length > 4 ? " …" : ""}`);
}
function applyRulePreset(id){
  const p = rulePresets.find(x => String(x.id) === String(id));
  if (!p) return;
  rules = (p.rules || []).map(mapRule);   // فیلدها به معادل همین صفحه نگاشت شود
  rules.forEach(r => { if (!r.type) r.type = "col"; });   // قواعد قدیمی = گروه ۱
  if (p.mode){ rulesMode = p.mode; save(LS_RMODE, rulesMode); }
  persistRules(); renderRules(); notify();
}
const bars = [];
function renderBars(){
  bars.forEach(wrap => {
    if (!wrap.isConnected) return;
    const colBtns = presets.map(p =>
      `<button class="btn" data-pbar="col" data-id="${p.id}" title="اعمال مجموعه‌ستون «${p.title}» روی جدول همین صفحه — ${(p.cols || []).length} فیلد ذخیره‌شده؛ ستون‌های هم‌مفهوم بین صفحات خودکار نگاشت می‌شوند">🎛 ${p.title}</button>`);
    const ruleBtns = rulePresets.map(p =>
      `<button class="btn" data-pbar="rule" data-id="${p.id}" title="اعمال مجموعهٔ شرط «${p.title}» روی جدول همین صفحه — ${(p.rules || []).length} شرط، جایگزین شروط فعلی می‌شود؛ ویرایش در تب ⚡ شروط داشبورد مدیریت">⚡ ${p.title}</button>`);
    wrap.innerHTML = colBtns.join("") + ruleBtns.join("");
    wrap.querySelectorAll("[data-pbar]").forEach(b =>
      b.addEventListener("click", () =>
        b.dataset.pbar === "col" ? applyColPreset(b.dataset.id)
                                 : applyRulePreset(b.dataset.id)));
  });
}
function mountPresetBar(sel){
  const w = typeof sel === "string" ? document.querySelector(sel) : sel;
  if (!w || bars.includes(w)) return;
  bars.push(w);
  listeners.push(renderBars);   // با هر تغییر شروط/پریست/همگام‌سازی از سرور تازه شود
  renderBars();
}
/* شروط پیش‌فرض آغازین (اختیاری) — صفحه می‌تواند در init بدهد:
   seedRules: [{title, rules:[…], mode}] — مثل seed پریست ستون‌ها، فقط بار اول */
function seedRulePresets(){
  if (load(LS_RSEED) || rulePresets.length) return;
  (adapter.seedRules || DEFAULT_RULE_PRESETS).forEach((s, i) =>
    rulePresets.push({id: Date.now() + i, title: s.title,
                      rules: JSON.parse(JSON.stringify(s.rules || [])),
                      mode: s.mode || "all"}));
  persistRulePresets(); save(LS_RSEED, true);
}

/* ───────── جمع‌آوری و پرکردن تکی هر ردیف پرتفوی ─────────
   خواست کاربر: «دکمه جمع آوری اطلاعات لحظه ایی جلوی نماد هم باشد
   درصورتیکه دستی نیاز بود» — 📡 شروع/توقف تکی، ⏪ پرکردن از ابتدای روز */
let pfLiveTimer = null;
const pfLiveState = {};
async function pfLiveRefresh(){
  if (!PF_ARENA_COLLECT) return;   // در حالت خاموش دکمه‌های 📡 در ردیف‌ها نیستند
  const list = (typeof viewEl !== "undefined" && viewEl)
    ? viewEl.querySelector("#dp-pf-list") : null;
  if (!list || !pf.items.length) return;
  const names = [...new Set(pf.items.map(i => (i.name || "").trim()))].filter(Boolean);
  for (const nm of names){
    try{
      const j = await pfFetch("/api/arena_collect?symbol=" + encodeURIComponent(nm) + "&action=status");
      pfLiveState[nm] = !!((j.sampler || {}).running);
    }catch(e){ /* بی‌سرور — دکمه‌ها پیش‌فرض می‌مانند */ }
  }
  list.querySelectorAll('[data-pf="live"]').forEach(el => {
    const it = pf.items[Number(el.dataset.i)] || {};
    const run = !!pfLiveState[(it.name || "").trim()];
    el.textContent = run ? "⏹" : "📡";
    el.title = run
      ? `جمع‌آوری لحظه‌ای «${it.name}» روشن است — کلیک: توقف`
      : `شروع جمع‌آوری لحظه‌ای «${it.name}» — هر ~۳۰ ثانیه یک نمونهٔ کامل در بانک خامش`;
  });
}
async function pfLiveToggle(i){
  const st = viewEl.querySelector("#dp-pf-collect-status");
  const it = pf.items[i] || {};
  const nm = (it.name || "").trim();
  if (!nm){ st.textContent = "اول نام نماد را در ردیف بنویسید"; return; }
  try{
    if (pfLiveState[nm]){
      const j = await pfFetch("/api/arena_collect?symbol=" + encodeURIComponent(nm) + "&action=stop");
      st.textContent = j.ok ? `⏹ ${nm}: متوقف شد` : `✗ ${nm}: ${j.error || "توقف ناموفق"}`;
    }else{
      const q = "symbol=" + encodeURIComponent(nm) +
                (it.ins ? "&ins=" + encodeURIComponent(it.ins) : "");
      const j = await pfFetch("/api/arena_collect?" + q);
      if (j.error) st.textContent = `✗ ${nm}: ${j.error}`;
      else if (j.already) st.textContent = `↻ ${nm}: از قبل روشن بود — ${(j.sampler || {}).samples || 0} نمونه`;
      else st.textContent = `✓ ${nm}: جمع‌آوری لحظه‌ای شروع شد (کد ${j.ins_code}) — هر ~۳۰ ثانیه یک نمونهٔ کامل`;
    }
  }catch(e){ st.textContent = `✗ ${nm}: ${e.message}`; }
  pfLiveRefresh();
}
async function pfTodayOne(i){
  const st = viewEl.querySelector("#dp-pf-collect-status");
  const it = pf.items[i] || {};
  const nm = (it.name || "").trim();
  if (!nm){ st.textContent = "اول نام نماد را در ردیف بنویسید"; return; }
  st.textContent = `⏪ ${nm}: در حال پرکردن بانک خام از ابتدای روز…`;
  try{
    const q = "symbol=" + encodeURIComponent(nm) +
              (it.ins ? "&ins=" + encodeURIComponent(it.ins) : "") + "&force=1";
    const j = await pfFetch("/api/pf_backfill_today?" + q);
    st.textContent = (j.error)
      ? `✗ ${nm}: ${j.error}`
      : `✓ ${nm}: ${j.added} دقیقهٔ جدید (${j.date_jalali}) از ${j.from_hms} تا ${j.to_hms} — ${j.skipped} تکراری رد شد؛ از فریم بعد در بازپخش/لایو`;
  }catch(e){ st.textContent = `✗ ${nm}: ${e.message}`; }
}

/* چک/ریستارت raw_collector — حالت جدید داشبورد پرتفوی (تصمیم کاربر):
   «اگر اسم نمادها در پرتفوی در لیست نمادهای در حال جمع‌آوری نیست به لیست
   اضافه کن و دکمهٔ ریستارت Raw_collector فعال شود» */
async function pfRawCheck(){
  const st = viewEl.querySelector("#dp-pf-collect-status");
  st.textContent = "در حال مقایسهٔ نمادهای پرتفوی با لیست جمع‌آوری raw_collector…";
  try{
    const j = await pfFetch("/api/raw_check");
    if (j.error){ st.textContent = `✗ ${j.error}`; return; }
    const out = [];
    if (j.added && j.added.length)
      out.push(`➕ به لیست جمع‌آوری اضافه شد: <b>${j.added.join("، ")}</b>`);
    if (j.need_ins && j.need_ins.length)
      out.push(`⚠ بدون کد نماد — در فیلد «کد نماد» همان ردیف بنویسید و دوباره «🔍 چک» را بزنید: <b>${j.need_ins.join("، ")}</b>`);
    if (!j.added || !j.added.length)
      out.push("✓ همهٔ نمادهای پرتفوی از قبل در لیست جمع‌آوری raw_collector هستند");
    out.push(`لیست جمع‌آوری (${(j.raw_names || []).length} نماد): ${(j.raw_names || []).join("، ") || "خالی"}`);
    out.push(j.raw_running
      ? "▶ فرایند raw_collector روشن است — نمادهای تازه در دورهٔ بعدی (~۳۰ ثانیه) از همین ساعت جمع می‌شوند؛ ری‌استارت لازم نیست"
      : "⏸ فرایند raw_collector روشن نیست — «🔄 ریستارت Raw_collector» را بزنید تا از همین ساعت جمع‌آوری شروع شود");
    st.innerHTML = out.join("<br>");
  }catch(e){ st.textContent = `✗ ${e.message}`; }
}
async function pfRawRestart(){
  const st = viewEl.querySelector("#dp-pf-collect-status");
  st.textContent = "در حال ری‌استارت raw_collector…";
  try{
    const j = await pfFetch("/api/raw_restart");
    if (j.error){ st.textContent = `✗ ${j.error}`; return; }
    st.innerHTML = `🔄 ری‌استارت شد — PID جدید: ${j.new_pid}، وضعیت: ${j.alive ? "روشن ✓" : "روشن نشد — لاگ را ببینید"}` +
      `<br>${j.note || ""}<br>لاگ فرایند: ${j.log}`;
    setTimeout(pfRawCheck, 1200);   // وضعیت تازه بعد از استارت
  }catch(e){ st.textContent = `✗ ${e.message}`; }
}

/* ───────── تب پرتفوی ───────── */
function renderPf(){
  const dl = (adapter.symbols ? adapter.symbols() : [])
    .map(n => `<option value="${n}">`).join("");
  const list = viewEl.querySelector("#dp-pf-list");
  viewEl.querySelector("#dp-pf-only").checked = pf.only !== false;
  viewEl.querySelector("#dp-pf-add").style.display =
    adapter.symbols ? "" : "none";
  list.innerHTML = (dl ? `<datalist id="dp-syms">${dl}</datalist>` : "") +
    (pf.items.length ? pf.items.map((it, i) => `
    <div class="dp-row">
      <span class="dp-chip">${i + 1}</span>
      <input type="text" data-pf="name" data-i="${i}" value="${it.name || ""}"
             list="dp-syms" placeholder="نام نماد" style="min-width:120px">
      <input type="text" data-pf="ins" data-i="${i}" value="${it.ins || ""}"
             placeholder="کد نماد (اختیاری)" title="ins_code ۱۸ رقمی — فقط وقتی جستجوی خودکار پیدا نکرد لازم است؛ از نشانی صفحهٔ نماد در tradersarena.ir/tsetmc.com بردارید" style="min-width:110px;direction:ltr;font-size:11px">
      <input type="number" data-pf="weight" data-i="${i}" value="${it.weight ?? 0}"
             step="any" min="0" max="100" title="درصد وزنی سهم در پرتفوی">
      <span class="dp-chip">٪ وزن</span>
      ${PF_ARENA_COLLECT ? `
      <button class="dp-btn" data-pf="live" data-i="${i}" title="جمع‌آوری لحظه‌ای">📡</button>
      <button class="dp-btn" data-pf="today" data-i="${i}" title="پرکردن از ابتدای روز">⏪</button>` : ""}
      <button class="dp-btn" data-pf="xlsx" data-i="${i}" title="خروجی اکسل این نماد: سطرهای ذخیره‌شدهٔ بانک خام + اسنپ‌شات لحظه‌ای فعلی + پاسخ خام دقیقه‌ای tradersarena (histo-momentums) — برای دیدن اینکه چه چیزی ذخیره می‌شود؛ همین فایل را برای سازنده بفرستید تا نگاشت کامل شود">📊</button>
      <button class="dp-btn del" data-pf="del" data-i="${i}" title="حذف نماد">🗑</button>
    </div>`).join("")
    : '<div class="dp-note" style="text-align:center;padding:14px">نمادی تعریف نشده — «➕ افزودن نماد» را بزنید. تا وقتی خالی است، جداول همان فهرست ثابت قبلی را نشان می‌دهند.</div>');
  const sum = pf.items.reduce((a, it) => a + (+it.weight || 0), 0);
  viewEl.querySelector("#dp-pf-sum").textContent =
    `جمع وزن: ${Math.round(sum * 100) / 100}٪` + (sum && Math.abs(sum - 100) > 0.01 ? " — جمعش ۱۰۰ نمی‌شود" : "");
  list.querySelectorAll("[data-pf]").forEach(el => {
    const i = Number(el.dataset.i);
    if (el.dataset.pf === "del") el.addEventListener("click", () => {
      pf.items.splice(i, 1); save(LS_PF, pf); renderPf(); notifyPf();
    });
    else if (el.dataset.pf === "live") el.addEventListener("click", () => pfLiveToggle(i));
    else if (el.dataset.pf === "today") el.addEventListener("click", () => pfTodayOne(i));
    else if (el.dataset.pf === "xlsx") el.addEventListener("click", () => exportPfXlsx(i));
    else el.addEventListener("change", () => {
      const k = el.dataset.pf;
      pf.items[i][k] = (k === "weight") ? Number(el.value) : el.value.trim();
      save(LS_PF, pf); renderPf(); notifyPf();
    });
  });
  // وضعیت نمونه‌گیرها برای دکمه‌های 📡 — فقط در حالت جمع‌آوری لحظه‌ای روشن
  if (PF_ARENA_COLLECT){
    clearTimeout(pfLiveTimer);
    pfLiveTimer = setTimeout(pfLiveRefresh, 800);
  }
}
const notifyPf = () => { save(LS_PF, pf); save("pf_ui_ts_v1", Date.now());
                         scheduleRemoteSave(); notify(); };

/* ───────── باز/بسته و تب‌ها ───────── */
function showTab(t){
  curTab = t;
  viewEl.querySelectorAll("[data-tab]").forEach(b =>
    b.classList.toggle("on", b.dataset.tab === t));
  viewEl.querySelectorAll(".dp-pane").forEach(p =>
    p.hidden = p.dataset.pane !== t);
  if (t === "rules") renderRules();
  else if (t === "presets") renderPresets();
  else renderPf();
}
function open(tab){
  ensureView();
  const info = viewEl.querySelector("#dp-pageinfo");
  if (info) info.textContent = adapter && adapter.page ? "صفحه: " + adapter.page : "";
  viewEl.hidden = false;
  showTab(tab || curTab || "rules");
}
function close(){ if (viewEl) viewEl.hidden = true; }
function toggle(tab){ ensureView(); if (viewEl.hidden) open(tab); else close(); }

/* ───────── API عمومی ───────── */
/* پریست‌های آغازین (فقط بار اول) — پریست‌های ثابتِ حذف‌شدهٔ نوار («پیش‌فرض ۱»،
   «روند جلسه») به‌صورت پریست کاربر ساخته می‌شوند تا چیزی از دست نرود */
const LS_SEED = "pf_presets_seeded_v1";
/* پیش‌فرض‌های آغازین واحد — هر داشبوردی اولین بار اجرا شود همین‌ها را می‌سازد
   (درخواست کاربر: «هرچه داشبور هست بصورت دیفالت پیش‌فرض‌ها ستون‌ها /
   مجموعه شرط‌ها اضافه شود»). چون تعریف‌ها بین صفحات مشترک است، فقط بار اول
   هر نصب ساخته می‌شوند و همهٔ داشبوردها همان‌ها را می‌بینند؛ ستون‌های
   هم‌مفهوم بین صفحات با resolveCols خودکار نگاشت می‌شوند. */
const DEFAULT_PRESETS = [
  {title: "پیش‌فرض ۱", cols: ["buyer_power", "buy_power_avg5",
    "per_capita_buy_real", "per_capita_sell_real", "real_money_flow",
    "flow_avg5_rial", "money_flow_ratio_pct", "real_buy_count", "real_sell_count",
    "total_volume", "vol_avg5",
    "hist_buyer_power", "hist_per_capita_buy_real", "hist_per_capita_sell_real",
    "hist_real_money_flow", "hist_real_buy_count", "hist_real_sell_count",
    "hist_total_volume"]},
  {title: "روند جلسه", cols: ["last_price", "close_price", "total_volume",
    "max_allowed_price", "min_allowed_price", "real_money_flow",
    "trend_flow_session", "trend_flow_recent", "trend_power_session",
    "trend_power_recent", "trend_price_volatility", "trend_flow_volatility",
    "trend_divergence"]},
];
const DEFAULT_RULE_PRESETS = [
  {title: "ورود پول مثبت", mode: "all", rules: [
    {type: "col", en: "real_money_flow", mode: "val", op: "gt", value: 0}]},
  {title: "قدرت خرید بالای ۱", mode: "all", rules: [
    {type: "col", en: "buyer_power", mode: "val", op: "gt", value: 1}]},
  {title: "ورود پول امروز > جلسهٔ قبل", mode: "all", rules: [
    {type: "cmp2", L: {en: "real_money_flow", ar: "none", num: 0}, cmp: "gt",
     R: {en: "hist_real_money_flow", ar: "none", num: 0}}]},
];
function seedPresets(){
  if (load(LS_SEED) || presets.length) return;
  (adapter.seed || DEFAULT_PRESETS).forEach((s, i) =>
    presets.push({id: Date.now() + i, title: s.title, cols: (s.cols || []).slice()}));
  save(LS_PRESETS, presets); save(LS_SEED, true);
}

window.DashPanels = {
  init(a){
    adapter = a || {};
    if (a && a.onChange) listeners.push(a.onChange);   // هر تغییر قاعده/پریست/پرتفوی
    apiBase = (a && a.apiBase) || "";
    seedPresets();
    seedRulePresets();
    // بعد از پایان کامل اسکریپت صفحه — apiBase ممکن است به متغیرهای
    // دیرتعریف صفحه (IS_FILE/API_BASE) ارجاع بدهد
    setTimeout(pullRemote, 0);
  },
  open, close, toggle,
  rulesActive, activeCount, ruleHits, rowHit, ruleText,
  evalRule,
  portfolio: () => ({items: pf.items.slice(), only: pf.only !== false}),
  portfolioCount: () => pf.items.filter(i => i.name).length,
  /* پریست‌ها — برای دکمه‌های نوار ابزار در همهٔ صفحات (درخواست کاربر) */
  presetsList: () => presets.map(p => ({id: p.id, title: p.title,
                                        cols: (p.cols || []).slice()})),
  rulePresetsList: () => rulePresets.map(p => ({id: p.id, title: p.title,
                                                rules: (p.rules || []).length,
                                                mode: p.mode || "all"})),
  applyPreset: applyColPreset,        // مجموعه‌ستون — همهٔ صفحات، با نگاشت هم‌مفهوم‌ها
  applyRulePreset,                    // مجموعه‌شرط — همهٔ صفحات، با نگاشت فیلدها
  mountPresetBar,                     // ساختار واحد نوار دکمه‌ها (ستون‌ها + شروط)
  resolveCols,                        // نگاشت شناسه‌های ستون به معادل همین صفحه
  unifiedFields,                      // رجیستری واحد فیلدها — لیست یکسان همه‌جا
  pageHas,                            // آیا این فیلد در صفحهٔ فعلی داده دارد؟
};
})();
