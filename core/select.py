"""選均線流程（final_select）：讀分數表，不讀 pkl
1) 每個區間分數前後各一條平均（平滑；smooth_mode='range'＝三個區間各自平滑、兩端補自己，不跨 33/34、45/46 的公式邊界）  2) 候選＝與最高分差 ≤ gap（預設 15，網頁可調）、彼此差 ≥3、最多 5 條
3) 候選跑回測（短期近1年、中期近2年、長期近3年）
4) 最後選擇（production：method='sar'）：反手報酬距最佳 ≤5 個百分點者為 finalists → 取「未四捨五入的結構分數」最高者；
   結構分數完全相同才取較短的均線。（舊規則 final_rule='min_period'：finalists 直接取最小均線，只供舊診斷與 LEGACY 使用）
5) 只有短期（SMA15–33）另有低頻 safeguard STRUCTURAL_RESCUE_10PT_10PP（門檻凍結，不是使用者參數）：
   結構分第一名（未四捨五入；完全同分取較短）若 C1 不在 5pp finalists、C2 結構分 ≥ 規則 B final + 10.0、
   C3 反手報酬 ≥ 最佳反手報酬 − 10 個百分點，三者全成立 → final 改為結構分第一名；否則維持規則 B。中期／長期、LEGACY、min_period 不受影響。
最後選擇的回測預設用「多空反手」（method='sar'）＝ events_v22 的模擬：一直有持倉，碰到反向邊界就出場並反手，
影線假突破當天收盤出清；扣成本 0.1%。只有這一種策略，「回測平均」＝該報酬（只用來決定 finalists，最後仍看結構分數）。這樣長期下跌的股票也不會因只做多而失真。
候選表另附只做多的簡單／複雜報酬當參考（網頁回測分頁也仍是只做多）。
kind（SMA／EMA）只換均線序列，規則 B、rescue 與其餘流程完全相同。
舊版（研究版 v22）＝ LEGACY（gap=15、method='bt'：回測引擎只做多、簡單＋複雜取平均、整條平滑），regression 用它與 frozen 研究版比對。
舊版分數＝score_table(..., pct_mode='pooled')＋smooth_mode='whole'（15–110 整條一起平滑，會跨公式邊界）；只供 regression／凍結證據重現。
"""
import numpy as np, pandas as pd
from . import backtest as bt, events as ev
from .data import wilder_atr
from .ma import moving_average
RANGES = (('短期', 15, 33, 252), ('中期', 34, 45, 504), ('長期', 46, 110, 756))
GAP = 15                                   # 候選：與最高分差距上限（網頁可調 3–30）
SMOOTH_MODES = ('range', 'whole')
SMOOTH_MODE = 'range'                      # production 預設：區間內平滑；舊版＝'whole'
WINDOW_MODE = bt.WINDOW_MODE
WINDOW_MODES = bt.WINDOW_MODES
LEGACY = dict(gap=15, method='bt', longonly=True, smooth_mode='whole', window_mode='legacy_exit')   # 研究版 v22 的設定（只供 regression 使用；分數表要搭配 pct_mode='pooled'）
SAR_PP = 0.05                              # 規則 B：反手報酬距最佳 ≤ 5 個百分點者為 finalists
RESCUE_POINTS, RESCUE_SAR_PP = 10.0, 0.10        # STRUCTURAL_RESCUE_10PT_10PP：結構分優勢 10.0 分、反手報酬差距 10 個百分點（凍結；只用於短期）

def smooth(s): return np.convolve(np.r_[s[0], s, s[-1]], np.ones(3) / 3, 'valid')

def smoothed_scores(S, smooth_mode=SMOOTH_MODE, ranges=RANGES):
    """→ (periods, 平滑後分數)。'range'：短／中／長各自平滑（分數是分段公式，不跨區間混合）；'whole'：15–110 整條（舊版）"""
    S = S.sort_values('period'); P = S['period'].to_numpy(); s = S['分數'].to_numpy()
    if smooth_mode == 'whole': return P, smooth(s)
    if smooth_mode not in SMOOTH_MODES: raise ValueError(f'smooth_mode 必須是 {SMOOTH_MODES}，得到 {smooth_mode!r}')
    out = np.full(len(s), np.nan)
    for _nm, lo, hi, _W in ranges:
        m = (P >= lo) & (P <= hi)
        if m.any(): out[m] = smooth(s[m])
    return P, out

def sar_stats(O, H, L, C, atr, ma, lo, cost=ev.COST, window_mode=WINDOW_MODE):
    """多空反手（events_v22）：回傳 dict(報酬, 回撤, 勝率, 筆數)。
    mark_to_market（預設）：跨視窗持倉以 C[lo-1] 的帳戶淨值為起點，只計視窗內損益；保留原持倉單位（空單不重設槓桿）。
    legacy_exit：出場日 ≥ lo 的整筆報酬，精確保留舊版。成本在出場扣除；回撤與報酬使用同一淨值基準。"""
    bt.validate_window(window_mode, lo, len(C))
    N = len(C); _b, _w, _r, plog, trades = ev.events(O, H, L, C, ma, atr, cost=cost)
    ep = {(a, b, sg): e for a, b, sg, e, _x, _k in plog}; tr = sorted([t for t in trades if t[1] >= lo], key=lambda t: (t[0], t[1]))
    if window_mode != 'legacy_exit':
        return _marked_sar(C, lo, ep, tr)
    eq = np.ones(N); cap = 1.; last = lo
    for tin, tout, sg, r, _k in tr:
        e = ep.get((tin, tout, sg))
        if e is not None:
            for t in range(max(tin, lo), tout): eq[t] = cap * (1 + sg * (C[t] / e - 1))
        cap *= (1 + r); eq[max(tout, lo):] = cap
    seg = np.r_[1., eq[lo:]]; mdd = float((seg / np.maximum.accumulate(seg) - 1).min()); rr = np.array([t[3] for t in tr])
    return dict(報酬=float(cap - 1), 回撤=mdd, 勝率=float((rr > 0).mean()) if len(rr) else np.nan, 筆數=len(rr))

def _marked_sar(C, lo, entries, trades):
    """Replay unchanged events, mark carried equity at the preceding close.

    Short positions retain their original units (no re-leveraging at lo). Cost
    is charged on exit, as in events. Zero equity is absorbing: no negative
    capital may multiply later losses into artificial positive returns.
    """
    eq = np.ones(len(C)); cap = 1.; returns = []
    for tin, tout, sg, raw_return, _kind in trades:
        e = entries.get((tin, tout, sg))
        basis = 1 + sg * (C[lo - 1] / e - 1) if tin < lo and e is not None else 1.
        if basis <= 0:
            eq[lo:] = 0.; cap = 0.; break
        if e is not None:
            for t in range(max(tin, lo), tout):
                eq[t] = cap * (1 + sg * (C[t] / e - 1)) / basis
                if eq[t] <= 0:
                    eq[t:] = 0.; cap = 0.; returns.append(-1.); break
            if cap == 0: break
        r = max(-1., (1 + raw_return) / basis - 1)
        returns.append(r); cap *= 1 + r; eq[tout:] = cap
        if cap <= 0: break
    seg = np.r_[1., eq[lo:]]
    rr = np.asarray(returns)
    return dict(報酬=float(cap - 1), 回撤=float((seg / np.maximum.accumulate(seg) - 1).min()),
                勝率=float((rr > 0).mean()) if len(rr) else np.nan, 筆數=len(rr))

def structural_rescue(cands, finalists, final):
    """STRUCTURAL_RESCUE_10PT_10PP（只給短期、method='sar'、規則 B 用）。cands／finalists／final 是 select() 的候選 dict；
    用未四捨五入的「結構分」與真實浮點「反手報酬」。C1、C2、C3 全成立 → 回傳結構分第一名；否則回傳原本的規則 B final。"""
    sb = min(cands, key=lambda c: (-c['結構分'], c['均線']))                        # 結構分第一名；完全同分取較短
    best_sar = max(c['反手報酬'] for c in cands)
    c1 = sb['均線'] not in {c['均線'] for c in finalists}                            # 原本被 5pp gate 排除
    c2 = sb['結構分'] >= final['結構分'] + RESCUE_POINTS                             # 結構分 ≥ 規則 B final + 10.0
    c3 = sb['反手報酬'] >= best_sar - RESCUE_SAR_PP                                  # 反手報酬 ≥ 最佳 − 10pp
    return sb if (c1 and c2 and c3) else final

def select(df, S, gap=GAP, method='sar', longonly=True, final_rule='structural', kind='SMA', smooth_mode=SMOOTH_MODE, cost=ev.COST, window_mode=WINDOW_MODE, ranges=RANGES, smooth_ranges=None):
    # ranges：分段（預設＝原本三段）；短中期合併見 core/short_mid.py；smooth_ranges：平滑用的分段（預設＝ranges）
    # kind 只換均線序列（SMA／EMA），規則 B 與短期 rescue 兩種都一樣；smooth_mode 見 smoothed_scores
    # cost＝每筆來回成本（比例），同時用在只做多回測與反手回測；預設 0.1%＝舊行為（各市場的成本見 core/market.py）。成本只改報酬，不改分數、候選
    if window_mode not in WINDOW_MODES: raise ValueError(f'window_mode must be one of {WINDOW_MODES}')
    skw = {} if cost == ev.COST else dict(cost=cost)   # 預設成本不傳給 sar_stats（與既有呼叫／monkeypatch 完全相容）
    if window_mode != WINDOW_MODE: skw['window_mode'] = window_mode
    O, H, L, C, V = (df[k].to_numpy(float) for k in ('open', 'high', 'low', 'close', 'volume')); atr = wilder_atr(df); N = len(C)
    sr = smooth_ranges or ranges; P, Ss = smoothed_scores(S, smooth_mode) if sr is RANGES else smoothed_scores(S, smooth_mode, sr); out = {}
    for nm, lo, hi, W in ranges:
        m = (P >= lo) & (P <= hi); pm, sm = P[m], Ss[m]
        order = np.argsort(-sm); best = sm[order[0]]; cands = []
        for i in order:
            if sm[i] < best - gap: break
            if all(abs(pm[i] - c['均線']) > 2 for c in cands):
                ma = moving_average(df.close, int(pm[i]), kind); lo_ = max(N - W, 0)
                s1, _ = bt.run(O, H, L, C, V, ma, atr, lo=lo_, mode='simple', longonly=longonly, cost=cost, window_mode=window_mode)
                s2, _ = bt.run(O, H, L, C, V, ma, atr, lo=lo_, mode='complex', longonly=longonly, cost=cost, window_mode=window_mode)
                c = {'均線': int(pm[i]), '分數': round(float(sm[i]), 1), '結構分': float(sm[i]), '簡單報酬': s1['總報酬'], '簡單回撤': s1['最大回撤'], '複雜報酬': s2['總報酬'], '複雜回撤': s2['最大回撤']}
                if method == 'sar':
                    a = sar_stats(O, H, L, C, atr, ma, lo_, **skw); c.update({'反手報酬': a['報酬'], '反手回撤': a['回撤'], '反手勝率': a['勝率'], '反手筆數': a['筆數']})
                cands.append(c)
            if len(cands) == 5: break
        for c in cands: c['回測平均'] = c['反手報酬'] if method == 'sar' else (c['簡單報酬'] + c['複雜報酬']) / 2   # 選參數依據
        bestbt = max(c['回測平均'] for c in cands)
        finalists = [c for c in cands if c['回測平均'] >= bestbt - SAR_PP]
        if method == 'sar' and final_rule == 'structural': final = min(finalists, key=lambda c: (-c['結構分'], c['均線']))   # 規則 B：結構分數最高；完全相同才取較短
        else: final = min(finalists, key=lambda c: c['均線'])                                                            # 舊規則：取最小均線
        if method == 'sar' and final_rule == 'structural' and nm in ('短期', '短中期'): final = structural_rescue(cands, finalists, final)   # 只有短期（含合併後的短中期）：STRUCTURAL_RESCUE_10PT_10PP
        out[nm] = dict(final=final['均線'], cands=cands, best=round(float(best), 1))
    return out

def suitability(S, smooth_mode=SMOOTH_MODE):
    """股票適合度＝短期最高分（平滑後）；另列長期最高分"""
    P, Ss = smoothed_scores(S, smooth_mode)
    return float(Ss[(P >= 15) & (P <= 33)].max()), float(Ss[P >= 46].max())
