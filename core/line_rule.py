"""SMA 建議均線的選線規則（網頁與批次 Atlas JSON 共用）：短中期 SMA15–45、長期 SMA46–110，兩段用同一套算分。
1) 算分：突破 25、回測 15、雜訊 25、穿插 35（二日不計分），對 reference_v2＋reference_edge 的同週期百分位；短中期看近 1 年、長期看近 3 年。
2) 高峰：平滑分（前後各一條平均，邊界用區間外真正的鄰居）要 ≥ 左右各 3 條才能當候選，否則分數一路往區間外升時，會停在邊界那條。
3) 每段再分前後兩半（15–33／34–45、46–70／71–110），各取一條：候選＝與該半最高的高峰差 ≤ gap 分、最多 5 條；反手報酬距最佳 ≤ 5 個百分點者取分數最高（外加原有的 rescue）。
   短的優先：後半那條要高出 KEEP_POINTS 分以上、反手報酬不差超過 5 個百分點，才取代前半那條。
4) 長期另要「碰得到」：近 3 年回測次數 ≥ MIN_TESTS 才算數。太長的線很少碰到 K 線，「沒被騙」不等於擋得住。
5) 沿用：最近 12 個月底加最新一天各重選一次，新線沒高出 KEEP_POINTS 分以上就沿用舊線；每次從頭重播，同一份資料一定得到同一條線。
6) 短中期的第二條（second）：主線在前半時，後半那條差 ≥ SECOND_GAP 天而且分數不低於主線，就多顯示；只供參考。
EMA 沒有對應的基準，仍用 select.py＋short_rule.py。select.py、score.py 的預設沒有改，凍結證據不受影響。"""
import numpy as np, pandas as pd
from . import backtest as bt, events as ev, metrics, score, score_v2, select as sel, tangle
from .data import wilder_atr
from .ma import moving_average
RULE_ID = 'lines2+peak3+noise25+cross35+keep10x12m'
WS = {'突破': .25, '二日': 0., '回測': .15, '雜訊': .25, '穿插': .35}
RANGES = (('短中期', 15, 45, 252), ('長期', 46, 110, 756))   # 名稱、最短、最長、視窗（同 select.RANGES 的格式）
SPLIT = {'短中期': 33, '長期': 70}                           # 前半的最後一條
PEAK, EDGE = 3, 4                                            # 高峰看左右各 3 條；平滑再多 1 條 → 每段要多算左右各 4 條
KEEP_POINTS, MONTHS, MIN_BARS = 10.0, 12, 250 + 126
MIN_TESTS, SECOND_GAP = 6, 10
COLS = ('突破', '二日', '回測', '雜訊')

def month_ends(dates, months=MONTHS):
    """最近 months 個「已結束月份」的根數；最新一天所在的月份不算"""
    d = pd.DatetimeIndex(pd.to_datetime(dates)); m = np.asarray(d.year * 12 + d.month); return (np.flatnonzero(np.diff(m)) + 1).tolist()[-months:]

class Line:
    """一條均線從頭算一次；at(n, W) 是「只看前 n 根」時近 W 根的統計，與截斷資料後重跑 metrics.period_metrics 相同（tests/test_line_rule.py）"""
    def __init__(s, O, H, L, C, atr, ma, cost):
        s.C = C; mp = np.r_[np.nan, ma[:-1]]; s.brk, s.wick, s.rts, s.plog, s.trades = ev.events(O, H, L, C, ma, atr, cost=cost); s.cost = cost
        s.q = tangle.qualify(O, H, L, C, ma, mp, atr); s.touch = (L <= ma) & (ma <= H)
        s.ok = ~np.isnan(mp) & ~np.isnan(atr); s.ok[:1] = False
        k = np.convolve(s.q, np.ones(4, int))[:len(C)]; s.hot = [t for t in np.flatnonzero(k >= 3) if t >= 3]
    def spans(s, n):
        """tangle.detect 的片段結尾（只看前 n 根）"""
        q, out = s.q, []
        for t in s.hot:
            if t >= n: break
            w = np.flatnonzero(q[t - 3:t + 1]); a, e = t - 3 + w[0], t - 3 + w[-1]
            if out and a - out[-1][1] <= 3: out[-1] = (out[-1][0], max(out[-1][1], e))
            else: out.append((a, e))
        ext = []
        for a, k in out:
            warned = False
            while True:
                nxt = None
                for j in range(k + 1, min(k + 4, n)):
                    if q[j]: nxt = j; break
                    if s.touch[j]:
                        if warned: break
                        warned = True
                if nxt is None: break
                k = nxt
            if ext and a - ext[-1][1] <= 3: ext[-1] = (ext[-1][0], max(ext[-1][1], k))
            else: ext.append((a, k))
        return [k for _a, k in ext]
    def at(s, n, W):
        lo = n - W; done = lambda v: v['res'] if v['exit'] is not None and v['exit'] < n else -1
        b = [(done(v), v['d2'] and v['t'] + 1 < n) for v in s.brk if lo <= v['t'] < n]; b = [x for x in b if x[0] >= 0]; h = [r for r, d2 in b if d2]
        q = [0 if v['state'] == '失敗' else done(v) for v in s.rts if v['t'] >= lo and (v['state'] == '失敗' and v['at'] < n or v['state'] == '進場' and v['entry'] < n)]; q = [r for r in q if r >= 0]
        wick = sum(lo <= v['t'] < n for v in s.wick); mean = lambda x: float(np.mean(x)) if len(x) else np.nan; lo = max(lo, 0); eff = max(int(s.ok[lo:n].sum()), 1)
        return dict(突破n=len(b), 突破p=mean([r for r, _ in b]), 二日n=len(h), 二日p=mean(h), 回測n=len(q), 回測p=mean(q), 假=wick,
                    tg=sum(e >= lo for e in s.spans(n)) * 252 / eff, qd=int(s.q[lo:n].sum()) * 252 / eff)
    def sar(s, n, W):
        """select.sar_stats(…前 n 根…, max(n − W, 0))"""
        lo = max(n - W, 0); ep, tr = {}, [t for t in s.trades if t[1] < n and t[4] == 'F']
        for a, b, sg, e, x, k in s.plog:
            if a >= n: continue
            if b >= n: b, x = n - 1, s.C[n - 1]
            ep[a, b, sg] = e; tr.append((a, b, sg, (x / e - 1) * sg - s.cost, k))
        return sel._marked_sar(s.C[:n], lo, ep, sorted([t for t in tr if t[1] >= lo], key=lambda t: (t[0], t[1])))

def _features(rows):
    X = pd.DataFrame(rows); F = X[['n', 'period']].copy()
    for k in ('突破', '二日', '回測'): F[k] = score.wlb(X[k + 'p'], X[k + 'n'])
    F['雜訊'] = -(X['假'] / (X['假'] + X['突破n']).clip(lower=1)); F['tg'] = -X['tg']; F['qd'] = -X['qd']; F['tests'] = X['回測n']; return F

def _year(W): return {252: '1y', 756: '3y'}[W]

def score_features(F, ref, W, ws=None):
    """F：period＋突破、二日、回測、雜訊、tg、qd（越大越好）→ 各項百分位與分數（未平滑）"""
    w = ws or WS; w = {k: v / sum(w.values()) for k, v in w.items()}; y = _year(W); cols = [*COLS, 'tg', 'qd']
    pr = score.pct_table(ref[['period', *(f'{c}_{y}' for c in cols)]].rename(columns={f'{c}_{y}': c for c in cols}), F, cols); T = F[[c for c in ('n', 'period', 'tests') if c in F]].copy()
    for k in COLS: T['p' + k] = pr[k]
    T['p穿插'] = (pr['tg'] + pr['qd']) / 2; T['分數'] = sum(v * T['p' + k] for k, v in w.items()); return T

def _smooth(T):
    """一段的分數表（含兩側 EDGE 條）→ {週期: 平滑分}；最外側沒有鄰居的兩條不算"""
    T = T.sort_values('period'); p = T['period'].to_numpy(); s = T['分數'].to_numpy(); return dict(zip(p[1:-1].tolist(), np.convolve(s, np.ones(3) / 3, 'valid').tolist()))

def peaks(y, lo, hi): return [p for p in range(lo, hi + 1) if all(y[p] >= y.get(q, -np.inf) for q in range(p - PEAK, p + PEAK + 1))]

def _half(y, ok, sar, gap):
    """一半區間 → (選中的線或 None, 候選)"""
    c = []; o = sorted(ok, key=lambda p: (-y[p], p))
    for p in o:
        if y[p] < y[o[0]] - gap or len(c) == 5: break
        if all(abs(p - q) > 2 for q in c): c.append(p)
    if not c: return None, []
    C = [{'均線': p, '結構分': y[p], '反手報酬': sar(p)['報酬']} for p in c]; best = max(x['反手報酬'] for x in C); fin = [x for x in C if x['反手報酬'] >= best - sel.SAR_PP]
    return sel.structural_rescue(C, fin, min(fin, key=lambda x: (-x['結構分'], x['均線']))), c

def pick(nm, lo, hi, y, tests, sar, need, gap=sel.GAP):
    """某一天的選擇 → dict(final, cands, far＝後半那條或 None, peak＝有沒有真正的高峰)"""
    pk = peaks(y, lo, hi); ok = [p for p in pk if tests[p] >= need] or pk; has = bool(ok); ok = ok or list(range(lo, hi + 1)); cut = SPLIT[nm]
    a, ca = _half(y, [p for p in ok if p <= cut], sar, gap); b, cb = _half(y, [p for p in ok if p > cut], sar, gap)
    f = b if a is None else a if b is None else b if b['結構分'] >= a['結構分'] + KEEP_POINTS and b['反手報酬'] >= a['反手報酬'] - sel.SAR_PP else a
    return dict(final=f['均線'], cands=ca + cb, far=b and b['均線'], peak=has)

def keep(picks):
    """picks：由舊到新的 [(新選的線, {週期: 平滑分})] → 最後使用的線"""
    cur = None
    for f, y in picks:
        if cur is None or y[f] - y[cur] >= KEEP_POINTS: cur = f
    return cur

def full_ref(ref_v2, edge):
    """reference_v2（SMA15–110）接上區間外的 reference_edge（11–14、111–114）"""
    return pd.concat([ref_v2, edge], ignore_index=True)

def select(df, ref, ws=None, gap=sel.GAP, cost=ev.COST):
    """ref＝full_ref(...) → {區間: dict(final, computed, held, second, peak, best, cands, table)}；cands 欄位同 select.select，另有 回測次數"""
    O, H, L, C, V = (df[k].to_numpy(float) for k in ('open', 'high', 'low', 'close', 'volume')); atr = wilder_atr(df); N = len(df)
    ns = [n for n in month_ends(df.date) if MIN_BARS <= n < N] + [N]; lines = {}; out = {}
    def line(p):
        if p not in lines: lines[p] = Line(O, H, L, C, atr, np.asarray(moving_average(df.close, p), float), cost)
        return lines[p]
    for nm, lo, hi, W in RANGES:
        F = _features([dict(n=n, period=p, **line(p).at(n, W)) for p in range(lo - EDGE, hi + EDGE + 1) for n in ns]); T = score_features(F, ref, W, ws); picks = []
        for n in ns:
            t = T[T.n == n]; y = _smooth(t); tests = dict(zip(t.period.tolist(), t.tests.tolist()))
            need = max(3, round(MIN_TESTS * min(n, W) / W)) if nm == '長期' else 0
            r = pick(nm, lo, hi, y, tests, lambda p: line(p).sar(n, W), need, gap); picks.append((r['final'], {p: y[p] for p in range(lo, hi + 1)}))
        f = keep(picks); far = r['far']; second = far if nm == '短中期' and far and f <= SPLIT[nm] and far - f >= SECOND_GAP and y[far] >= y[f] else None
        cs = []
        for p in sorted({*r['cands'], f}, key=lambda p: (-y[p], p)):
            ma = np.asarray(moving_average(df.close, p), float); lo_ = max(N - W, 0); a = line(p).sar(N, W)
            s1, s2 = (bt.run(O, H, L, C, V, ma, atr, lo=lo_, mode=m, longonly=True, cost=cost)[0] for m in ('simple', 'complex'))
            cs.append({'均線': p, '分數': round(y[p], 1), '結構分': y[p], '簡單報酬': s1['總報酬'], '簡單回撤': s1['最大回撤'], '複雜報酬': s2['總報酬'], '複雜回撤': s2['最大回撤'],
                       '反手報酬': a['報酬'], '反手回撤': a['回撤'], '反手勝率': a['勝率'], '反手筆數': a['筆數'], '回測次數': int(tests[p])})
        tb = t[(t.period >= lo) & (t.period <= hi)].drop(columns='n').reset_index(drop=True); tb['平滑分'] = [y[p] for p in tb.period]
        out[nm] = dict(final=f, computed=r['final'], held=f != r['final'], second=second, peak=r['peak'], best=max(picks[-1][1].values()), cands=cs, table=tb)
    return out

def ref_bests(ref, ws=None):
    """基準每檔股票的區間最高分 → DataFrame(ticker, 短中期, 長期)，算法同 select()"""
    out = None
    for nm, lo, hi, W in RANGES:
        R = ref[(ref.period >= lo - 1) & (ref.period <= hi + 1)]; y = _year(W); F = R[['ticker', 'period', *(f'{c}_{y}' for c in (*COLS, 'tg', 'qd'))]].rename(columns=lambda c: c.removesuffix('_' + y)).reset_index(drop=True)
        T = score_features(F, ref, W, ws); T['ticker'] = F.ticker; b = pd.DataFrame([{'ticker': t, nm: max(_smooth(g).values())} for t, g in T.groupby('ticker', sort=False) if len(g) == hi - lo + 3])
        out = b if out is None else out.merge(b, how='outer', on='ticker')
    return out
