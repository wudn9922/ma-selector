"""core/line_rule.py（SMA 短中期 15–45／長期 46–110 的選線規則）的測試；合成股價，不連 Yahoo。
用法：python tests/test_line_rule.py"""
import sys, tempfile
from contextlib import contextmanager
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
from regression_synth import synth
from core import data, market, metrics, score, select as sel, line_rule as lr, events as ev
from core.data import wilder_atr
from core.ma import moving_average

def check(cond, msg): print(('PASS ' if cond else 'FAIL ') + msg); assert cond, msg

REF_V2 = pd.read_parquet(ROOT / 'data' / 'reference_v2.parquet'); EDGE = pd.read_parquet(ROOT / 'data' / 'reference_edge.parquet')
REF = lr.full_ref(REF_V2, EDGE)
_CACHE = {}
def load(seed, n=1300):
    if (seed, n) not in _CACHE:
        df = data.normalize(synth(seed, n=n)); _CACHE[seed, n] = df, lr.select(df, REF)
    return _CACHE[seed, n]

@contextmanager
def patched(obj, name, value):
    old = getattr(obj, name); setattr(obj, name, value)
    try: yield
    finally: setattr(obj, name, old)

def same(a, b): return a == b or (a != a and b != b)

def arrays(df): return [df[k].to_numpy(float) for k in ('open', 'high', 'low', 'close')]

def test_constants():
    check(lr.RANGES == (('短中期', 15, 45, 252), ('長期', 46, 110, 756)) and lr.SPLIT == {'短中期': 33, '長期': 70}, '兩段區間與前後半分界')
    check(lr.WS == {'突破': .25, '二日': 0., '回測': .15, '雜訊': .25, '穿插': .35} and (lr.KEEP_POINTS, lr.MONTHS, lr.MIN_TESTS, lr.SECOND_GAP) == (10.0, 12, 6, 10), '權重與門檻')
    check(sorted(EDGE.period.unique().tolist()) == [11, 12, 13, 14, 111, 112, 113, 114] and sorted(REF.period.unique().tolist()) == list(range(11, 115)), 'full_ref＝SMA11–114')

# ── (a) Line.at／Line.sar ＝ 截斷資料後重算 ──
def test_line_equals_truncated_recompute():
    for seed, n, cost in ((42, 1300, ev.COST), (3, 700, market.COSTS['TW'])):
        df = data.normalize(synth(seed, n=n)); O, H, L, C = arrays(df); atr = wilder_atr(df); N = len(df)
        ns = [e for e in lr.month_ends(df.date, 24) if e >= lr.MIN_BARS][::4] + [N - 1, N]
        for p in (11, 15, 33, 46, 110, 114):
            ma = np.asarray(moving_average(df.close, p), float); line = lr.Line(O, H, L, C, atr, ma, cost); bad = []
            for m in ns:
                M = metrics.compute_metrics(df.iloc[:m].reset_index(drop=True), periods=[p]).iloc[0]
                for W, w, y in ((252, '252', '1y'), (756, '756', '3y')):
                    got = line.at(m, W)
                    want = dict(突破n=M[f'A_raw_n@{w}'], 突破p=M[f'A_raw@{w}'], 二日n=M[f'A_d2_n@{w}'], 二日p=M[f'A_d2@{w}'], 回測n=M[f'A_rt_n@{w}'], 回測p=M[f'A_rt@{w}'],
                                假=M[f'A_wick@{w}'], tg=M[f'tg4_{y}'], qd=M[f'qday_{y}'])
                    bad += [(m, W, k, got[k], want[k]) for k in want if not same(got[k], want[k])]
                    a = line.sar(m, W); b = sel.sar_stats(O[:m], H[:m], L[:m], C[:m], atr[:m], ma[:m], max(m - W, 0), cost=cost)
                    bad += [(m, W, 'sar ' + k, a[k], b[k]) for k in b if not same(a[k], b[k])]
                    if set(got) != set(want) or set(a) != set(b): bad.append((m, W, '欄位'))
            check(not bad, f'seed {seed}／{n} 根／SMA{p}：{len(ns)} 個時點×兩個視窗，at() 與 sar() 逐項完全相等' + (f'：{bad[:3]}' if bad else ''))

# ── (b) peaks ──
def test_peaks():
    rising = {p: float(p) for p in range(12, 49)}
    check(lr.peaks(rising, 15, 45) == [], '分數一路往區間外升 → 邊界 45 不是高峰')
    check(lr.peaks({p: -float(p) for p in range(12, 49)}, 15, 45) == [], '往下邊界外升 → 15 不是高峰')
    check(lr.peaks({p: -abs(p - 45.) for p in range(12, 49)}, 15, 45) == [45], '真正在邊界的高峰 45（外側較低）算數')
    check(lr.peaks({p: -abs(p - 15.) for p in range(12, 49)}, 15, 45) == [15], '真正在邊界的高峰 15 算數')
    y = {p: -abs(p - 30.) for p in range(12, 49)}; y[33] = 5.
    check(lr.peaks(y, 15, 45) == [33], '左右各 3 條內有更高者（30 對 33）就不是高峰')

# ── (c) pick ──
def flat(lo, hi, **spikes):
    y = {p: 0. for p in range(lo - 3, hi + 4)}; y.update({int(k[1:]): v for k, v in spikes.items()}); return y

def _pick(nm, y, sars=None, tests=None, need=0):
    lo, hi = next((a, b) for n, a, b, _W in lr.RANGES if n == nm)
    return lr.pick(nm, lo, hi, y, tests or {p: 10 for p in range(lo, hi + 1)}, lambda p: dict(報酬=(sars or {}).get(p, .5)), need)

def test_pick():
    r = _pick('短中期', flat(15, 45, p20=60., p40=69.99))
    check((r['final'], r['far'], r['peak']) == (20, 40, True) and r['cands'] == [20, 40], f'後半只高 9.99 分 → 取短的 {r}')
    check(_pick('短中期', flat(15, 45, p20=60., p40=70.))['final'] == 40, '後半高 10.0 分 → 取後半')
    check(_pick('短中期', flat(15, 45, p20=60., p40=75.), {40: .449})['final'] == 20, '後半分數高，但反手報酬差超過 5pp → 仍取短的')
    check(_pick('短中期', flat(15, 45, p20=60., p40=75.), {40: .451})['final'] == 40, '反手報酬差在 5pp 內 → 取後半')
    up = {p: 0. for p in range(12, 49)}; up.update({p: float(p) for p in range(20, 41)})
    check(_pick('短中期', {**up, **{p: 0. for p in range(15, 34)}})['final'] == 40, '前半的高峰分數低很多 → 取後半')
    y = flat(46, 110, p55=80., p90=60.); tests = {p: 10 for p in range(46, 111)}
    r = _pick('長期', y, tests={**tests, 55: 5, 90: 6}, need=6)
    check(r['final'] == 90 and 55 not in r['cands'], f'長期：回測次數少於 need 的 SMA55 不列入 {r}')
    r = _pick('長期', y, tests={p: 0 for p in tests}, need=6)
    check(r['final'] == 55 and r['peak'] is True, f'全部高峰都不到 need → 退回用高峰 {r}')
    r = _pick('短中期', {p: float(p) for p in range(12, 49)})
    check(r['peak'] is False and 15 <= r['final'] <= 45, f'沒有高峰 → peak False，仍在區間內給一條 {r}')
    r = _pick('短中期', flat(15, 45, p20=60., p22=60., p28=58., p40=55.))
    check(r['cands'] == [20, 28, 40] and r['final'] == 20, f'同分的高峰 20、22 只留一條（候選彼此至少差 3），其他高峰照列 {r}')

# ── (d) keep ──
def test_keep():
    old = (20, {20: 50.})
    check(lr.keep([old, (25, {20: 50., 25: 60.})]) == 25, '剛好高 10.0 分 → 換')
    check(lr.keep([old, (25, {20: 50., 25: 59.99})]) == 20, '高 9.99 分 → 沿用')
    check(lr.keep([old, (25, {20: 50., 25: 59.}), (30, {20: 30., 25: 90., 30: 40.})]) == 30, '比較對象是沿用中的線、分數用當步的')
    check(lr.keep([old]) == 20, '只有一步')

# ── (e) second ──
NOSAR = lambda self, n, W: dict(報酬=0., 回撤=0., 勝率=np.nan, 筆數=0)
def fake_smooth(spikes):
    return lambda T: {p: spikes.get(p, 0.) for p in sorted(T.period)[1:-1]}

def run_spikes(spikes):
    df = load(42)[0]
    with patched(lr, '_smooth', fake_smooth(spikes)), patched(lr.Line, 'sar', NOSAR): return lr.select(df, REF)

def test_second():
    for spikes, final, second, msg in (({20: 60., 40: 65.}, 20, 40, '後半分數不低、差 ≥10 → 顯示第二條'),
                                       ({20: 60., 40: 60.}, 20, 40, '分數相同也顯示'),
                                       ({20: 60., 40: 59.9}, 20, None, '後半分數較低 → 不顯示'),
                                       ({30: 60., 39: 65.}, 30, None, '只差 9 → 不顯示'),
                                       ({30: 60., 40: 65.}, 30, 40, '剛好差 10 → 顯示'),
                                       ({20: 60., 40: 70.}, 40, None, '主線在後半 → 沒有第二條')):
        R = run_spikes({**spikes, 55: 60., 90: 65.}); r = R['短中期']
        check((r['final'], r['second']) == (final, second), f"{msg}：final {r['final']}、second {r['second']}")
        check(R['長期']['second'] is None and R['長期']['final'] == 55, '長期不給第二條')
        if second: check(second in [c['均線'] for c in r['cands']], '第二條在候選裡')

# ── (f) select ──
def picks_of(df, ws=None):
    """→ (select 結果, 兩段各自傳給 keep() 的逐月 picks)"""
    got = []; o = lr.keep
    def spy(picks): got.append(list(picks)); return o(picks)
    with patched(lr, 'keep', spy): R = lr.select(df, REF, ws)
    return R, got

def independent_table(df, nm, lo, hi, W, ws=None):
    """不經過 Line／select：compute_metrics → Wilson → 同週期百分位 → 加權 → 前後各一條平均"""
    M = metrics.compute_metrics(df, periods=range(lo - 4, hi + 5)); F = score.make_features(M)
    w_, y = ('252', '1y') if W == 252 else ('756', '3y')
    G = pd.DataFrame(dict(period=M.period, 突破=score.wlb(M[f'A_raw@{w_}'], M[f'A_raw_n@{w_}']), 二日=score.wlb(M[f'A_d2@{w_}'], M[f'A_d2_n@{w_}']),
                          回測=score.wlb(M[f'A_rt@{w_}'], M[f'A_rt_n@{w_}']), 雜訊=-(M[f'A_wick@{w_}'] / (M[f'A_wick@{w_}'] + M[f'A_raw_n@{w_}']).clip(lower=1)), tg=F[f'tg_{y}'], qd=F[f'qd_{y}']))
    cols = ['突破', '二日', '回測', '雜訊', 'tg', 'qd']
    pr = score.pct_table(REF[['period', *(f'{c}_{y}' for c in cols)]].rename(columns={f'{c}_{y}': c for c in cols}), G, cols)
    w = ws or lr.WS; tot = sum(w.values()); s = sum(w[k] / tot * pr[k] for k in ('突破', '二日', '回測', '雜訊')) + w['穿插'] / tot * (pr['tg'] + pr['qd']) / 2
    raw = dict(zip(G.period.tolist(), s.tolist()))
    return raw, {p: (raw[p - 1] + raw[p] + raw[p + 1]) / 3 for p in range(lo, hi + 1)}

def test_select_basic():
    held = 0
    for seed in (3, 7, 11, 42):
        df, R = load(seed)
        check(list(R) == ['短中期', '長期'], f'seed {seed}：兩段')
        for nm, lo, hi, W in lr.RANGES:
            r = R[nm]; ps = [c['均線'] for c in r['cands']]; held += r['held']
            check(r['final'] in ps and len(ps) == len(set(ps)) and all(lo <= p <= hi for p in ps) and r['held'] == (r['final'] != r['computed']), f"seed {seed} {nm}：final {r['final']} 在候選 {ps} 裡、都在區間內")
        R2 = lr.select(df.copy(), REF)
        check(all({k: v for k, v in R[n].items() if k != 'table'} .__repr__() == {k: v for k, v in R2[n].items() if k != 'table'}.__repr__() and R[n]['table'].equals(R2[n]['table']) for n in R), f'seed {seed}：同一份輸入 → 同一結果')
    print(f'# 沿用舊線的區間數：{held}')

def test_table_matches_independent_computation():
    df, R = load(42); O, H, L, C = arrays(df); N = len(df); atr = wilder_atr(df)
    for nm, lo, hi, W in lr.RANGES:
        raw, sm = independent_table(df, nm, lo, hi, W); T = R[nm]['table']
        check(T.period.tolist() == list(range(lo, hi + 1)) and np.allclose(T['分數'], [raw[p] for p in T.period], 0, 1e-9) and np.allclose(T['平滑分'], [sm[p] for p in T.period], 0, 1e-9), f'{nm}：分數與平滑分＝獨立計算')
        check(abs(R[nm]['best'] - max(sm.values())) < 1e-9, f'{nm}：best＝區間最高平滑分')
        for c in R[nm]['cands']:
            a = sel.sar_stats(O, H, L, C, atr, np.asarray(moving_average(df.close, c['均線']), float), max(N - W, 0))
            assert abs(c['結構分'] - sm[c['均線']]) < 1e-9 and (c['反手報酬'], c['反手回撤'], c['反手筆數']) == (a['報酬'], a['回撤'], a['筆數']), (nm, c)
        check(True, f'{nm}：候選的結構分與反手統計＝直接計算')

def _bent(df, start):
    d = df.copy(); f = np.where(np.arange(len(df) - start) % 2, 1.12, 0.88)
    for c in ('open', 'high', 'low', 'close'): d.loc[d.index[start:], c] = d[c].to_numpy()[start:] * f
    return d

def test_no_look_ahead():
    full = load(42)[0]; ends = lr.month_ends(full.date); e = ends[-1]
    a, b = full.iloc[:e + 2].reset_index(drop=True), full.iloc[:e + 12].reset_index(drop=True)
    check(lr.month_ends(a.date) == ends == lr.month_ends(b.date), '同一個月內加 K 棒：檢查點不變')
    (Ra, pa), (_Rb, pb) = picks_of(a), picks_of(b)
    check(len(pa) == 2 and all(x[:-1] == y[:-1] and len(x) == len(ends) + 1 for x, y in zip(pa, pb)), '同一個月內加 K 棒：所有月底的選擇與分數完全不變')
    _Rc, pc = picks_of(_bent(b, e))
    check(all(x[:-1] == y[:-1] for x, y in zip(pb, pc)) and any(x[-1] != y[-1] for x, y in zip(pb, pc)), '改掉最近月底之後的 K 棒：月底不變，只有當天那一步改變')
    for i in (0, len(ends) // 2, len(ends) - 1):   # pa 最後一項是當天，所以這裡用正的索引
        T = lr.select(a.iloc[:ends[i]].reset_index(drop=True), REF)
        check([T[nm]['computed'] for nm, *_ in lr.RANGES] == [pa[0][i][0], pa[1][i][0]], f'第 {ends[i]} 根的月底選擇＝只給那麼多資料時的 computed')
    check([Ra[nm]['final'] for nm, *_ in lr.RANGES] == [lr.keep(x) for x in pa], 'final＝keep(逐月結果)')

def test_weights_override():
    df, R = load(42); ws = {'突破': 1., '二日': 0., '回測': 0., '雜訊': 0., '穿插': 0.}; W_ = lr.select(df, REF, ws)
    for nm, lo, hi, W in lr.RANGES:
        T = W_[nm]['table']; check(np.allclose(T['分數'], T['p突破']) and not np.allclose(R[nm]['table']['分數'], T['分數']), f'{nm}：權重覆寫生效')
        _raw, sm = independent_table(df, nm, lo, hi, W, ws); check(np.allclose(T['平滑分'], [sm[p] for p in T.period], 0, 1e-9), f'{nm}：覆寫權重後的分數＝獨立計算')
    X = lr.select(df, REF, {k: v * 2 for k, v in lr.WS.items()})
    check(all(np.allclose(X[n]['table']['分數'], R[n]['table']['分數']) for n in R), '權重自動正規化')
    check(lr.WS['突破'] == .25, '預設權重沒有被改')

# ── (g) ref_bests ──
def test_ref_bests():
    B = lr.ref_bests(REF)
    check(list(B.columns) == ['ticker', '短中期', '長期'] and len(B) == REF_V2.ticker.nunique() and sorted(B.ticker) == sorted(REF_V2.ticker.unique()) and B.notna().all().all(), f'ref_bests：欄位與 {len(B)} 列')
    cols = ['突破', '二日', '回測', '雜訊', 'tg', 'qd']
    for t in sorted(REF_V2.ticker.unique())[:3]:
        for nm, lo, hi, W in lr.RANGES:
            y = '1y' if W == 252 else '3y'; g = REF[(REF.ticker == t) & REF.period.between(lo - 1, hi + 1)].sort_values('period')
            F = g[['period', *(f'{c}_{y}' for c in cols)]].rename(columns={f'{c}_{y}': c for c in cols})
            pr = score.pct_table(REF[['period', *(f'{c}_{y}' for c in cols)]].rename(columns={f'{c}_{y}': c for c in cols}), F, cols)
            s = sum(lr.WS[k] * pr[k] for k in ('突破', '二日', '回測', '雜訊')) + lr.WS['穿插'] * (pr['tg'] + pr['qd']) / 2
            want = max((s[i - 1] + s[i] + s[i + 1]) / 3 for i in range(1, len(s) - 1))
            assert abs(float(B.loc[B.ticker == t, nm].iloc[0]) - want) < 1e-9, (t, nm)
    check(True, 'ref_bests 的值＝獨立計算（抽 3 檔美股）')

# ── (h) market.line_ref ──
def test_line_ref_fallback():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / 'data'; d.mkdir(); us = ('US', d / 'reference_v2.parquet', d / 'reference_edge.parquet')
        check(market.line_ref('US', tmp) == us and market.line_ref('TW', tmp) == us, '沒有台股檔 → 台股退回美股')
        (d / 'reference_tw_v2.parquet').touch(); check(market.line_ref('TW', tmp) == us, '只有台股 v2 → 退回美股')
        (d / 'reference_tw_v2.parquet').unlink(); (d / 'reference_edge_tw.parquet').touch(); check(market.line_ref('TW', tmp) == us, '只有台股 edge → 退回美股')
        (d / 'reference_tw_v2.parquet').touch()
        check(market.line_ref('TW', tmp) == ('TW', d / 'reference_tw_v2.parquet', d / 'reference_edge_tw.parquet') and market.line_ref('US', tmp) == us, '兩個台股檔都在 → TW；美股不受影響')

if __name__ == '__main__':
    test_constants(); test_line_equals_truncated_recompute(); test_peaks(); test_pick(); test_keep(); test_second(); test_select_basic()
    test_table_matches_independent_computation(); test_no_look_ahead(); test_weights_override(); test_ref_bests(); test_line_ref_fallback(); print('ALL PASS')
