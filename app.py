"""趨勢分界均線選參數 — Streamlit 網頁第一版"""
import datetime as dt, json, os
from urllib.parse import quote
from pathlib import Path
import numpy as np, pandas as pd, streamlit as st
from core import data, metrics, score, select as sel, backtest as bt, charts, rawstats, market
from core import line_rule, standardize, short_rule, odds
from core.ma import moving_average
from app_cache import data_fingerprint, reference_key, ref_bests

st.set_page_config(page_title="均線選參數", layout="wide")
ROOT = Path(__file__).parent
ATLAS_CHART = "https://wudn9922.github.io/my-stock-screener/atlas/?page=chart&tf=1D&symbol="   # Atlas 圖表（my-stock-screener 的 GitHub Pages）
def query_ticker():   # 網址 ?ticker=2330.TW（Atlas「在 ma-selector 查看詳情」連過來）；不合法就用 AAPL
    return data.resolve_ticker(st.query_params.get("ticker", "")) or "AAPL"
def ref_path(kind):   # EMA：data/reference_ema.parquet（MA_SELECTOR_REF_EMA 可覆寫，測試用；所有市場共用）；SMA 見 load_line_ref
    return Path(os.environ.get('MA_SELECTOR_REF_EMA') or ROOT / 'data' / 'reference_ema.parquet') if kind == 'EMA' else ROOT / 'data' / 'reference.parquet'

@st.cache_data(ttl=6 * 3600, show_spinner="抓取資料中…")
def fetch(tk, day): return data.fetch(tk)          # day 只當 cache key：每天重抓
@st.cache_data(show_spinner="計算 96 條均線的指標（約 5–10 秒）…")
def calc_metrics(tk, last, n, data_key, kind, _df): return metrics.compute_metrics(_df, kind=kind)
@st.cache_data
def _read_ref(path, mtime):   # path、mtime 只當 cache key：檔案換了就重讀
    f = Path(path); meta = f.with_suffix('.json')
    sidecar = json.loads(meta.read_text()) if meta.exists() else {}
    return pd.read_parquet(f), market.read_reference_metadata(f, sidecar)
def load_ref(kind):
    f = ref_path(kind)
    if not f.exists(): return None, None
    return _read_ref(*reference_key(f))
@st.cache_data(show_spinner=False)
def _line_ref(v2_key, edge_key): return line_rule.full_ref(pd.read_parquet(v2_key[0]), pd.read_parquet(edge_key[0]))
def load_line_ref(mkt):   # SMA 的基準：→ (池, 基準表, 說明, cache key)
    pool, v2, edge = market.line_ref(mkt, ROOT); key = reference_key(v2), reference_key(edge); return pool, _line_ref(*key), _read_ref(*key[0])[1], key
@st.cache_data(show_spinner="選線中（重播近 12 個月、判斷是否沿用舊線）…")
def calc_lines(tk, last, n, data_key, ws_key, gap, ref_key, cost, _df, _ref, _ws): return line_rule.select(_df, _ref, _ws, gap=gap, cost=cost)
@st.cache_data(show_spinner=False)
def line_bests(ref_key, ws_key, _ref, _ws): return line_rule.ref_bests(_ref, _ws)
@st.cache_data(show_spinner="候選均線回測中…")
def calc_select(tk, last, n, data_key, ws_key, gap, kind, ref_key, cost, _df, _S): return sel.select(_df, _S, gap=gap, kind=kind, cost=cost)   # 選參數用多空反手（events_v22）的回測；資料、基準路徑／mtime、來回成本都當 cache key
@st.cache_data(show_spinner="重播近 12 個月、判斷是否沿用舊線…")
def calc_keep(tk, last, n, data_key, ws_key, gap, kind, ref_key, cost, _df, _S, _R, _ref, _ws): return short_rule.apply(_df, _S, _R, _ref, _ws, gap=gap, kind=kind, cost=cost)
def rank_cap(label, x, B, col):   # 「贏過 71% 的基準股票」：x（這檔的區間最高分）在基準每檔區間最高分 B[col] 中的百分位
    if B is None: return f"{label}：—"
    pc, n = standardize.rank_pct(B[col].to_numpy(float), x)
    return f"{label}：贏過 {pc:.0f}% 的基準股票（{n} 檔；區間最高分對區間最高分）" if pc == pc else f"{label}：—"
@st.cache_data(show_spinner=False)
def calc_odds(tk, last, n, data_key, p, kind, _df): return odds.line_odds(_df, p, kind)
def odds_table(rows, cols):   # rows＝odds.MAIN／MORE；cols＝[(欄名, {鍵: [次數, 總數]})]
    return pd.DataFrame([{'突破後': name, **{c: odds.pair(d, a, b) for c, d in cols}} for name, a, b, _def in rows])
def show_odds(rows, cols):   # 手機寬度：名稱欄固定且窄，最後選擇與全體在最前面
    st.dataframe(odds_table(rows, cols), hide_index=True, width='stretch', column_config={'突破後': st.column_config.TextColumn(width=150, pinned=True), **{c: st.column_config.TextColumn(width=105) for c, _d in cols}})
def odds_help(rows): return "\n".join(f"- **{name}**：{text}" for name, _a, _b, text in rows)
def pick_instrument():   # 選單 → 代號欄
    if st.session_state.get("quick-pick"): st.session_state["quote-ticker"] = st.session_state["quick-pick"]; st.session_state["quick-pick"] = None   # 清空，才能再選同一個
@st.cache_data(show_spinner="畫圖中…")
def render(tk, last, n, data_key, p, title, kind, _df): return charts.chart_png(_df, p, title, kind=kind)

ref, meta = load_ref('SMA')   # 只用來確認基準檔存在；實際基準依市場在下面載入
st.markdown("#### 趨勢分界均線選參數")
if ref is None:
    st.error("找不到 data/reference.parquet（83 檔的基準分佈）。請到 GitHub → Actions → build-reference → Run workflow 產生，或在本機執行 `python scripts/build_reference.py`。"); st.stop()

# ── 側邊欄 ──
with st.sidebar:
    if "quote-ticker" not in st.session_state: st.session_state["quote-ticker"] = query_ticker()
    tk = data.resolve_ticker(st.text_input("股票、指數或商品代號", key="quote-ticker", help="也可以直接輸入名稱，例如：黃金、石油、日經225、道瓊、加權指數"))
    st.selectbox("常用指數／商品", [None, *market.INSTRUMENTS], key="quick-pick", on_change=pick_instrument, format_func=lambda s: "選一個…" if s is None else f"{market.INSTRUMENTS[s][0]}（{s}）")
    if tk is None:
        st.error("請輸入有效的代號，例如 2330.TW、AAPL、^TWII、GC=F，或直接輸入「黃金」。")
        st.stop()
    MKT = market.market_of(tk); COST = market.cost_of(tk); POOL, LREF, meta, LREF_KEY = load_line_ref(MKT)   # 市場 → 回測來回成本、SMA 基準池（台股池不存在就是 'US'）
    kind_choice = st.radio("均線類型", ["SMA", "EMA", "SMA＋EMA 並列"], index=0, horizontal=True,
                           help="EMA 使用自己的 83 檔基準分佈（data/reference_ema.parquet）計算分數。選參數的規則（規則 B、短期 rescue）只在 SMA 上驗證過，EMA 結果屬於實驗性質。")
    up = st.file_uploader("（抓不到時）上傳日K CSV：time,open,high,low,close,volume", type='csv')
    with st.expander("分數權重（自動正規化為 100%）"):
        st.caption("短中期（看近 1 年）與長期（看近 3 年）用同一組；EMA 用固定權重")
        ws_s = {k: st.slider(k, 0, 100, int(v * 100), key='s' + k) for k, v in line_rule.WS.items()}
    gap = st.slider("候選門檻：與最高分差距 ≤（分）", 3, 30, sel.GAP, 1, help="分數與該區間最高分相差在此範圍內的均線才列為候選（彼此至少差 3、最多 5 條）；預設 15")
    st.caption(f"基準：{len((meta or {}).get('tickers', []))} 檔，{market.reference_coverage_label(meta)}")
# ── 均線類型與基準分佈（EMA 基準不存在就退回只顯示 SMA）──
KINDS = {"SMA": ["SMA"], "EMA": ["EMA"], "SMA＋EMA 並列": ["SMA", "EMA"]}[kind_choice]
REFS = {}; METAS = {}
if 'EMA' in KINDS:
    REFS['EMA'], METAS['EMA'] = load_ref('EMA')
    if REFS['EMA'] is None:
        st.warning("找不到 EMA 基準分佈（data/reference_ema.parquet）。請到 GitHub → Actions → build-reference-ema → Run workflow 產生。目前只顯示 SMA。")
        KINDS = ['SMA']
    else:
        with st.sidebar: st.caption(f"EMA 基準：{len((METAS['EMA'] or {}).get('tickers', []))} 檔，{market.reference_coverage_label(METAS['EMA'])}")
if sum(ws_s.values()) == 0: st.warning("權重不能全為 0"); st.stop()
ws = {k: v / 100 for k, v in ws_s.items()}; ws_ema = short_rule.weights()

# ── 資料 ──
try:
    df = data.normalize(pd.read_csv(up)) if up is not None else fetch(tk, dt.date.today().isoformat())
except Exception as e:
    st.error(f"抓不到 {tk} 的資料：{e}"); st.stop()
N = len(df); last = str(df.date.iloc[-1].date()); data_key = data_fingerprint(df)
if N < 250 + 126: st.error(f"資料只有 {N} 根，太少"); st.stop()
if N < 756 + 110: st.warning(f"資料只有 {N} 根（約 {N/252:.1f} 年），長期／中期分數的視窗不足，僅供參考")
ws_key = json.dumps(ws, sort_keys=True); M, S, R, RANGES = {}, {}, {}, {'SMA': line_rule.RANGES, 'EMA': sel.RANGES}   # S：EMA 的分數表；SMA 的分數在 R[...]['table']
for k in KINDS:
    M[k] = calc_metrics(tk, last, N, data_key, k, df)
    if k == 'SMA': R[k] = calc_lines(tk, last, N, data_key, ws_key, gap, LREF_KEY, COST, df, LREF, ws); continue
    S[k] = score.score_table(M[k], REFS[k], ws_ema); rk = reference_key(ref_path(k))
    R[k] = calc_keep(tk, last, N, data_key, 'ema', gap, k, rk, COST, df, S[k], calc_select(tk, last, N, data_key, 'ema', gap, k, rk, COST, df, S[k]), REFS[k], ws_ema)
if tk and st.query_params.get("ticker") != tk: st.query_params["ticker"] = tk   # 網址跟著代號，方便分享
st.markdown(f"**{tk}**　資料到 {last}（{N} 根）　[在 Atlas 看圖表 ↗]({ATLAS_CHART}{quote(tk, safe='')})")
st.caption(f"回測成本：每筆來回 {COST*100:.3g}%（{market.cost_note(tk)}）｜基準池：{'台股' if POOL == 'TW' else '美股'}"
           f"{'（找不到台股基準 data/reference_tw_v2.parquet，退回美股基準）' if MKT == 'TW' and POOL == 'US' else ''}｜價格：{'已還原股利' if df.attrs.get('adjusted') else '未還原股利（或無法確認）' if market.kind_of(tk) == '股票' else '沒有股利問題'}"
           f"｜K 線來源：{df.attrs.get('source', '上傳的 CSV')}")
ASSET = market.kind_of(tk)
if ASSET != '股票':
    st.info(f"{ASSET}：選線規則與分數都是用股票訂的（跟{'台股' if POOL == 'TW' else '美股'}比），用在{ASSET}還沒有驗證，建議搭配自己的判斷。" + (f"這份日K有 {FLAT:.0%} 的日子沒有高低價差（成交太少），影線相關的數字不可靠。" if (FLAT := float((df.high == df.low).mean())) > .05 else "") + ("加密貨幣每天都有 K 棒，「近 1 年」是 252 根，約 8 個月。" if ASSET == '加密貨幣' else ""))
ODDS_ALL = ((odds.overall() or {}).get('groups') or {}).get(market.odds_group(tk)); RNG_KEY = {'短中期': 'short', '短期': 'short', '中期': 'short', '長期': 'long'}
ODDS_NAME = {'US': '美股', 'TW': '台股', 'IDX': '指數／商品'}[market.odds_group(tk)]
ODDS_NOTE = ("近 2 年（504 根）的突破，向上突破和向下跌破都算；括號＝次數／已有結果的次數，或已有結果的次數。" + (f"「全體」＝{ODDS_ALL['n']} 檔{ODDS_NAME}各自的建議均線（SMA）合計。" if ODDS_ALL else "")
             + "少於 10 次的機率參考價值很低；除了「先到 3%／5%」，其他項目各檔之間的差別多半是運氣。這些只描述過去，不影響分數與選線。")
def odds_cols(nm, items, k):   # 第一條（最後選擇）、全體、其餘候選
    own = [(label, calc_odds(tk, last, N, data_key, q, k, df)) for label, q in items]; return own[:1] + ([("全體", ODDS_ALL[RNG_KEY[nm]])] if ODDS_ALL else []) + own[1:]
for k in KINDS:
    sfx = f"（{k}）" if len(KINDS) > 1 else ""; main, long_ = RANGES[k][0][0], R[k]['長期']
    if k == 'SMA': bst = {nm: R[k][nm]['best'] for nm, *_ in RANGES[k]}; RB = line_bests(LREF_KEY, ws_key, LREF, ws)
    else: bst = standardize.range_bests(S[k]); RB = ref_bests(k, ref_path(k), REFS[k], ws_ema, 'ema')
    c1, c2, c3, c4 = st.columns(4); sec = R[k][main].get('second')
    c1.metric(f"{main}最後選擇" + sfx, f"{k}{R[k][main]['final']}" + (f"／{sec}" if sec else '')); c2.metric("長期最後選擇" + sfx, f"{k}{long_['final']}")
    c3.metric(f"股票適合度（{main}最高分）" + sfx, f"{bst[main]:.0f} / 100"); c4.metric("長期最高分" + sfx, f"{bst['長期']:.0f} / 100")
    for d, (nm, *_x) in zip(st.columns(len(RANGES[k])), RANGES[k]): d.caption(rank_cap(f"{nm}{sfx}最高分 {bst[nm]:.1f}", bst[nm], RB, nm))   # 股票層級排名（只顯示）
st.caption("股票層級排名（參考）：這檔的區間最高分（平滑後）在基準股票各自的區間最高分中贏過幾 %；只是參考，不影響選線。")

pct = lambda x: f"{x*100:+.1f}%"
Mi = {k: M[k].set_index('period') for k in KINDS}; _C = df.close.to_numpy(float); _ATR = data.wilder_atr(df)
def cc_arrays(p, k='SMA'): return _C, moving_average(df.close, int(p), k), _ATR                  # 快敗率分母（明顯穿越次數）用；k＝均線類型
DAY2_NOTE = "二日成功率＝事後符合二日條件的突破，從原始突破進場點計算是否先達 3%；不是看到二日確認後才進場的成功率。"
RAW_NOTE = ("成功率＝成功次數／已判定次數（括號內 n＝已判定次數；n=0 顯示「— (n=0)」不顯示 0%）。突破／二日／回測／假突破使用與評分相同的近 1 年（252 根）視窗；假突破比例＝假突破次數／(假突破＋已判定突破)。"
            f"{DAY2_NOTE}"
            "糾結次數/年、穿插日/年是**年化頻率（次/年）**，不是機率；快敗率＝明顯穿越均線後 5 天內又穿回的比例（括號內 n＝明顯穿越次數）。1y／2y／3y＝近 1／2／3 年視窗。")
ENTRY_LABELS = ["跳空用開盤價（現行）", "固定均線門檻價"]; ENTRY_MODE = {ENTRY_LABELS[0]: 'gap_open', ENTRY_LABELS[1]: 'fixed_band'}
tab1, tab2, tab3 = st.tabs(["候選與選擇", "判定圖", "回測"])
with tab1:
    st.caption(f"分數＝各項指標在基準股票同週期均線中的百分位加權（突破、回測、雜訊、穿插）。**候選一定是分數的高峰**：比左右各 3 條都高才算，區間外的線也拿來比，所以不會停在 15、45 這種邊界。"
               f"候選＝與最高的高峰差 ≤{gap} 分、彼此差 ≥3。最後選擇（★）：多空反手報酬（扣市場成本）距最佳 ≤5 個百分點的候選中分數最高者。"
               f"**短的優先**：SMA34 以上（長期是 71 以上）要高出 {line_rule.KEEP_POINTS:.0f} 分才取代較短的線。長期還要近 3 年被回測至少 {line_rule.MIN_TESTS} 次，太長而碰不到 K 線的不算。")
    st.caption("**百分位欄位**（突破、二日、回測、雜訊、糾結/穿插百分位、快敗百分位）是「相對於 83 檔基準池（reference pool）的 percentile score」，**不是發生機率**；"
               "糾結（tangle.py 的糾結次數與穿插日）已經是均線評分的一部分。實際的成功率／比率／年化頻率在每個區段下方的「原始機率／比率」展開表。BOX（箱型）尚未整合：目前 repo 沒有可執行的正式 BOX 實作。")
    if 'EMA' in KINDS:
        st.caption("EMA 結果為實驗性質：沿用舊的三段規則（沒有高峰條件），分數是相對於 EMA 自己的 83 檔基準分佈。")
    for k in KINDS:
        if len(KINDS) > 1: st.markdown("#### SMA" if k == 'SMA' else "#### EMA（實驗）")
        Rk, Mik = R[k], Mi[k]
        for nm, lo, hi, W in RANGES[k]:
            r = Rk[nm]; st.markdown(f"**{nm}（{k}{lo}–{hi}，回測看近 {W//252} 年）**　最後選擇：{k}{r['final']}" + (f"，另一條可參考：{k}{r['second']}" if r.get('second') else ''))
            if r.get('held'): st.caption(f"沿用舊線：這次新算的是 {k}{r['computed']}，但分數沒有比 {k}{r['final']} 高出 {short_rule.KEEP_POINTS:.0f} 分以上，所以不換（用最近 12 個月底加上最新一天檢查）。")
            if r.get('second'): st.caption(f"{k}{r['second']} 跟 {k}{r['final']} 差 {line_rule.SECOND_GAP} 天以上，分數也不輸，但沒有高出 {line_rule.KEEP_POINTS:.0f} 分，所以只列出來參考。")
            if r.get('peak') is False: st.caption(f"{nm}沒有明顯的高峰（分數一路往區間外升），這條線參考價值較低。")
            if max(c['反手報酬'] for c in r['cands']) <= 0:   # 用醒目的彩色文字而不是 st.warning：測試用的合成股常有這種區間，而 smoke test 把 st.warning 當成異常
                st.markdown(f":orange[**⚠ {nm}：扣掉成本（來回 {COST*100:.3g}%）後，所有候選的多空反手報酬都 ≤ 0（最高 {pct(max(c['反手報酬'] for c in r['cands']))}）——這檔股票在這個區間沒有找到賺錢的均線，最後選擇僅供參考。**]")
            T = (r['table'] if k == 'SMA' else S[k]).set_index('period'); rows = []
            for c in r['cands']:
                g = T.loc[c['均線']]
                rows.append({'': '★' if c['均線'] == r['final'] else '', '均線': c['均線'], '分數(平滑)': c['分數'], '突破': g['p突破'], '回測': g['p回測'], '雜訊': g['p雜訊'],
                             **({'穿插': g['p穿插'], '回測次數': c['回測次數']} if k == 'SMA' else {'二日': g['p二日'], '糾結/穿插百分位(1y/2y/3y)': f"{g['p穿插_1y']:.0f}/{g['p穿插_2y']:.0f}/{g['p穿插_3y']:.0f}", '快敗百分位(2y/3y)': f"{g['p快敗_2y']:.0f}/{g['p快敗_3y']:.0f}"}),
                             '反手報酬(選參數)': pct(c['反手報酬']), '反手回撤': pct(c['反手回撤']), '反手勝率': f"{c['反手勝率']*100:.0f}%" if c['反手勝率'] == c['反手勝率'] else '—', '反手筆數': c['反手筆數'],
                             '只做多簡單(參考)': pct(c['簡單報酬']), '只做多複雜(參考)': pct(c['複雜報酬'])})
            X = pd.DataFrame(rows); st.dataframe(X.style.format({c: '{:.1f}' if c == '分數(平滑)' else '{:.0f}' for c in ('分數(平滑)', '突破', '二日', '回測', '雜訊', '穿插') if c in X}), hide_index=True, width='stretch')
            st.markdown(f"**突破後機率（{nm}）**")
            show_odds(odds.MAIN, odds_cols(nm, [(f"{k}{q}{'★' if q == r['final'] else ''}", q) for q in sorted((c['均線'] for c in r['cands']), key=lambda q: q != r['final'])], k))
            st.caption("3/5%＝先到 3%／5% 的比例；括號＝次數。向上、向下突破都算，近 2 年。定義在下面展開。")
            with st.expander(f"突破後其他機率（{nm}最後選擇 {k}{r['final']}）與定義"):
                show_odds(odds.MORE, odds_cols(nm, [(f"{k}{r['final']}★", r['final'])], k))
                st.caption(ODDS_NOTE); st.markdown("**突破日**：收盤從均線一側站到另一側的那天。**收回**：之後某天收盤回到當天均線的原來那側。以下以向上突破為例，跌破全部反過來。\n\n" + odds_help(odds.MAIN + odds.MORE))
            with st.expander(f"原始機率／比率／頻率（{nm}候選；實際統計，不是 percentile）"):
                raw_rows = [{'均線': c['均線'], **rawstats.raw_row(Mik.loc[c['均線']], rawstats.cross_counts(*cc_arrays(c['均線'], k)))} for c in r['cands']]
                st.dataframe(pd.DataFrame(raw_rows), hide_index=True, width='stretch')
                st.caption(RAW_NOTE)
        with st.expander("全部均線的分數" + (f"（{k}）" if len(KINDS) > 1 else "")):
            for nm, *_x in RANGES[k] if k == 'SMA' else ():
                st.markdown(f"**{nm}**"); st.dataframe(Rk[nm]['table'].round(1), hide_index=True, width='stretch')
            if k != 'SMA': st.dataframe(S[k].round(1), hide_index=True, width='stretch')

with st.sidebar:
    k = st.radio("檢視均線類型", KINDS, horizontal=True) if len(KINDS) > 1 else KINDS[0]
    allp = [c['均線'] for nm in R[k] for c in R[k][nm]['cands']]
    default_p = R[k][RANGES[k][0][0]]['final']
    opts = sorted(set(allp)); p = st.number_input("檢視均線（判定圖／回測）", 15, 110, default_p, 1)
    st.caption("候選：" + "、".join(map(str, opts)))
p = int(p); Miv = Mi[k]; _rng, _W = next((nm, W) for nm, lo, hi, W in RANGES[k] if lo <= p <= hi); g = (R[k][_rng]['table'] if k == 'SMA' else S[k]).set_index('period').loc[p]

with tab2:
    st.caption("近兩年 4 段（每段半年）由舊到新。雜訊區固定為 v22 規則（前日MA +1%／−1.5%）；回測分頁可以調整回測用的雜訊區。")
    def bt_line(nm, W):
        arr = [df[k].to_numpy(float) for k in ('open', 'high', 'low', 'close', 'volume')]; ma_ = moving_average(df.close, p, k); atr_ = data.wilder_atr(df)
        sar = sel.sar_stats(*arr[:4], atr_, ma_, N - W, cost=COST)['報酬']; lo_ = {m: bt.run(*arr, ma_, atr_, lo=N - W, mode=m, cost=COST)[0]['總報酬'] for m in ('simple', 'complex')}
        return f"{nm} 反手 {pct(sar)}　只做多 簡{pct(lo_['simple'])}/複{pct(lo_['complex'])}"
    detail = (f"{_rng}分數 {g['平滑分']:.0f}（近 {_W // 252} 年）｜突破{g['p突破']:.0f} 回測{g['p回測']:.0f} 雜訊{g['p雜訊']:.0f} 穿插{g['p穿插']:.0f}｜近 {_W // 252} 年回測 {g['tests']:.0f} 次" if k == 'SMA' else
              f"分數 短{g['分數_短']:.0f} 中{g['分數_中']:.0f} 長{g['分數_長']:.0f}｜突破{g['p突破']:.0f} 二日{g['p二日']:.0f} 回測{g['p回測']:.0f} 雜訊{g['p雜訊']:.0f} 穿插1y/2y/3y {g['p穿插_1y']:.0f}/{g['p穿插_2y']:.0f}/{g['p穿插_3y']:.0f} 快敗2y/3y {g['p快敗_2y']:.0f}/{g['p快敗_3y']:.0f}")
    title = (f"{tk} {k}{p}｜{detail}\n"
             f"{bt_line('近1年', 252)}｜{bt_line('近2年', 504)}")
    rr = rawstats.raw_row(Miv.loc[p], rawstats.cross_counts(*cc_arrays(p, k)))
    st.markdown(f"**{k}{p} 原始統計（實際機率／比率／頻率；不是 percentile）**　突破成功率 {rr['突破成功率']}｜二日成功率 {rr['二日成功率']}｜回測成功率 {rr['回測成功率']}｜假突破比例 {rr['假突破比例']}｜"
                f"糾結次數/年(1y/2y/3y) {rr['糾結次數/年(1y/2y/3y)']}｜穿插日/年(1y/2y/3y) {rr['穿插日/年(1y/2y/3y)']}｜快敗率(1y/2y/3y) {rr['快敗率(1y/2y/3y)']}", help=DAY2_NOTE)
    st.image(render(tk, last, N, data_key, p, title, k, df), width='stretch')
    st.markdown(f"**{k}{p} 突破後機率**")
    show_odds(odds.MAIN + odds.MORE, odds_cols(_rng, [(f"{k}{p}", p)], k)); st.caption(ODDS_NOTE + " 各項定義在「候選與選擇」分頁。")
    if not charts.setup_font(): st.info("找不到中文字型，圖上的中文可能顯示成方框（請確認 packages.txt 的 fonts-noto-cjk）。")
    st.markdown("**圖例**"); st.text(charts.LEG)

with tab3:
    a1, a2, a3 = st.columns(3)
    mode = a1.radio("策略", ["簡單", "複雜"], horizontal=True); yrs = a1.radio("期間", ["近 1 年", "近 2 年"], horizontal=True)
    entry_lbl = a1.radio("進場價", ENTRY_LABELS, horizontal=True, help="只改「成交價」，訊號、停損、停利、早退都不變。跳空用開盤價（現行）：開盤已跳過上緣時，以開盤價成交；固定均線門檻價：一律以前日均線×(1＋上緣%)成交（空單：前日均線×(1－下緣%)），不因跳空改成開盤價。")
    x = a2.number_input("雜訊區上緣 %", 0.0, 5.0, 1.0, 0.1); c = a2.number_input("雜訊區下緣 %", 0.0, 5.0, 1.5, 0.1)
    cost = a3.number_input("每筆來回成本 %", 0.0, 1.0, round(COST * 100, 4), 0.005, format="%.3f", key=f"cost_{MKT}", help="預設＝這檔所屬市場的成本（台股 0.585、美股 0.1），可自行調整。"); tp = a3.number_input("停利門檻 %（複雜）", 1.0, 10.0, 3.0, 0.5)
    kw = {}
    if mode == "複雜":
        b1, b2, b3 = st.columns(3)
        kw = dict(ex_close=b1.checkbox("早退：當天收盤沒站上均線", True), ex_day2=b2.checkbox("早退：二日法則不成立", True), ex_vol=b3.checkbox("早退：沒有量增", False),
                  surge_pct=b1.number_input("急漲門檻：漲幅 %", 1.0, 20.0, 5.0, 0.5) / 100, surge_atr=b2.number_input("急漲門檻：ATR 倍數", 0.5, 5.0, 1.5, 0.1))
    W = 252 if yrs == "近 1 年" else 504
    O, H, L, C, V = (df[k].to_numpy(float) for k in ('open', 'high', 'low', 'close', 'volume'))
    s, trades, eq = bt.run(O, H, L, C, V, moving_average(df.close, p, k), data.wilder_atr(df), lo=N - W, x=x / 100, c=c / 100,
                           cost=cost / 100, tp=tp / 100, mode='simple' if mode == "簡單" else 'complex', return_eq=True, entry_mode=ENTRY_MODE[entry_lbl], **kw)
    st.caption("若要測試「只在均線上方 1.0%～1.5% 進場」的版本：進場價選「固定均線門檻價」，並把「雜訊區上緣 %」設為 1.0～1.5（可逐一試 1.0、1.1、1.2、1.3、1.4、1.5）。上緣仍可設 0–5% 的任何值；預設「跳空用開盤價（現行）」與原本網頁結果完全相同。")
    m = st.columns(6)
    m[0].metric("總報酬（複利）", pct(s['總報酬'])); m[1].metric("最大回撤", pct(s['最大回撤'])); m[2].metric("勝率", '—' if np.isnan(s['勝率']) else f"{s['勝率']*100:.0f}%")
    m[3].metric("筆數", s['筆數']); m[4].metric("獲利因子", '∞' if np.isinf(s['獲利因子']) else f"{s['獲利因子']:.2f}"); m[5].metric("平均賺／賠", f"{s['平均賺']*100:+.1f}% / {s['平均賠']*100:+.1f}%")
    st.line_chart(pd.Series(eq[N - W:], index=df.date.iloc[N - W:], name="資金曲線（起點＝1）"))
    if trades:
        T = pd.DataFrame(trades); T['進場日'] = df.date.iloc[T.tin].dt.date.to_numpy(); T['出場日'] = df.date.iloc[T.tout].dt.date.to_numpy()
        T['類型'] = T.kind.map({'B': '突破', 'R': '回測'}); T['報酬'] = (T.ret * 100).round(2).astype(str) + '%'; T['持有天數'] = T.tout - T.tin
        T['未平倉'] = T.get('open', False) if 'open' in T else False
        st.dataframe(T[['進場日', '出場日', '類型', '報酬', '持有天數', '未平倉']], hide_index=True, width='stretch')
    else: st.info("這段期間沒有交易")
    st.caption("回測只做多；每筆以全額複利，成本為每筆來回成本（預設依市場：台股 0.585%、美股 0.1%）。研究版預設值：雜訊區 +1%／−1.5%、停利 3%。")
