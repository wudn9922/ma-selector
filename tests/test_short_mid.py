"""短中期合併（core/short_mid.py）、實戰指標（core/usability.py）與 JSON shortMedium 區塊
用法：python tests/test_short_mid.py"""
import sys, json
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
from regression_synth import synth
from core import data, metrics, score, select as sel, short_mid as sm, standardize, usability as us, recommend as rec
from core.ma import moving_average
def check(cond, msg): print(('PASS ' if cond else 'FAIL ') + msg); assert cond, msg
REF = pd.read_parquet(ROOT / 'data' / 'reference.parquet'); DF = data.normalize(synth(42)); M = metrics.compute_metrics(DF)
S0, S = score.score_table(M, REF), sm.score_table(M, REF)

def test_weights_and_scores():
    old = {k: (score.WS['短'].get(k, 0) + score.WS['長'].get(k, 0)) / 2 for k in sm.WS['短中']}
    check(all(abs(sm.WS['短中'][k] - old[k]) < 1e-12 for k in old) and abs(sum(sm.WS['短中'].values()) - 1) < 1e-12, '短中期權重＝原本中期權重（短、長平均），合計 1')
    check(score.WS['短'] == {'突破': .25, '二日': .20, '回測': .15, '雜訊': .15, '穿插': .25} and [r[:3] for r in sel.RANGES] == [('短期', 15, 33), ('中期', 34, 45), ('長期', 46, 110)], '原本的權重與三段沒有被改動')
    want = .125 * S0['p突破'] + .10 * S0['p二日'] + .075 * S0['p回測'] + .075 * S0['p雜訊'] + .375 * S0['p穿插_1y'] + .25 * S0['p快敗_1y']; m = S.period <= 45
    check(np.allclose(S['分數'][m], want[m]) and np.array_equal(S['分數'][~m], S0['分數'][~m]), 'SMA15–45 全部用近 1 年手算相同；46–110 與原本逐位元組相同')

def test_select():
    R0, R = sel.select(DF, S0), sm.select(DF, S); check(list(R) == ['短中期', '長期'] and R['長期'] == R0['長期'], '只有短中期、長期兩段；長期結果與原本相同')
    P, s = sel.smoothed_scores(S, ranges=sm.RANGES); raw = S.sort_values('period')['分數'].to_numpy(); i = 33 - 15
    check(np.isclose(s[i], raw[i - 1:i + 2].mean()) and np.isclose(s[45 - 15], (raw[29] + 2 * raw[30]) / 3), '33／34 之間連續平滑；45／46 不跨段')
    # 獨立重算：兩組各自套規則 B（15–33 另有 rescue），再套「34–45 要明顯較好」
    def rule_b(c, rescue):
        top = max(x['反手報酬'] for x in c); fin = [x for x in c if x['反手報酬'] >= top - .05]; f = min(fin, key=lambda x: (-x['結構分'], x['均線'])); return sel.structural_rescue(c, fin, f) if rescue else f
    n = 0
    for seed in (42, 7, 1, 2, 3, 5):
        d = data.normalize(synth(seed)); Sd = sm.score_table(metrics.compute_metrics(d), REF); r = sm.select(d, Sd)['短中期']; g = {}
        for nm, lo, hi in (('短期', 15, 33), ('中期', 34, 45)): g[nm] = sel.select(d, Sd, ranges=((nm, lo, hi, 252),), smooth_ranges=sm.RANGES)[nm]['cands']
        a, b = rule_b(g['短期'], True), rule_b(g['中期'], False); want = b if b['結構分'] >= a['結構分'] + 10 and b['反手報酬'] >= a['反手報酬'] - .05 else a; n += want is b
        ps = [c['均線'] for c in r['cands']]; assert r['final'] == want['均線'] and r['final'] in ps and all(abs(x - y) > 2 for i, x in enumerate(ps) for y in ps[:i]), (seed, r['final'], want, ps)
    check(True, f'6 檔合成股：最後選擇＝獨立重算、候選彼此差 >2（其中 {n} 檔選 34–45）')

def test_prefer_short():
    c = lambda p, s, r: {'均線': p, '結構分': s, '反手報酬': r}; a = c(20, 60., .10)
    for b, w in ((c(40, 70., .10), 40), (c(40, 69.99, .50), 20), (c(40, 70., .05), 40), (c(40, 90., .04), 20)): check(sm.prefer_short(a, b)['均線'] == w, f"20（60 分、10%）對 40（{b['結構分']} 分、{b['反手報酬']:.0%}）→ SMA{w}")
    never = lambda p: (_ for _ in ()).throw(AssertionError('不該重算')); H = lambda f, p0, s0, cs: rec._hold_sm(f, p0, cs, {**{p: 0. for p in range(15, 46)}, **{x['均線']: x['結構分'] for x in cs}, p0: s0}, never)[0]
    check(H(20, 40, 65., [a, c(40, 65., .06)]) and not H(20, 40, 64.9, [a, c(40, 64.9, .5)]) and not H(20, 40, 80., [a, c(40, 80., .04)]), '遲滯：上次 40 → 仍高 5 分以上且報酬不差才沿用')
    check(not H(40, 20, 60., [a, c(40, 70., .1)]), '遲滯：上次 20、這次 40 明顯較好 → 直接換')
    check(H(20, 25, 58., [a, c(25, 58., .08), c(40, 69., .9)]) and not H(20, 25, 54.9, [a, c(25, 54.9, .1)]), '遲滯：同在 15–33 只和同組比（40 的報酬高不影響）')
    B = sm.ref_stock_bests(REF).set_index('ticker'); B0 = standardize.ref_stock_bests(REF).set_index('ticker'); check(list(B.columns) == ['短中期', '長期'] and len(B) == 83 and B['長期'].equals(B0['長期']), '基準排名：83 檔；長期與原本相同')

def test_usability():
    n = 60; C = np.r_[np.linspace(100, 130, 30), np.linspace(129, 100, 30)]; atr = np.ones(n); ma = np.full(n, 115.)
    p = us.swings(C, C, atr); check(p == [(0, 1), (29, -1)], f'先漲後跌：轉折在起點與高點 {p}')
    r = us.line_stats(C, C, C, C, atr, ma, n); lag = [int(np.flatnonzero(C > 115.1)[0]), int(np.flatnonzero(C[29:] < 114.9)[0])]
    check(np.isclose(r['慢'], np.mean(lag)) and np.isclose(r['黏'], (abs(C - 115) <= .5).mean()), f"慢＝手算 {np.mean(lag)}、黏線＝手算")
    C2 = np.r_[np.full(20, 110.), [101, 99] * 5, np.full(20, 110.)]; k = len(C2); xs = metrics.clear_crossings(C2, np.full(k, 100.), np.ones(k)); q = metrics.quickfail_counts(xs, 0, k)[1]
    from core import events as ev
    w = len(ev.events(C2, C2, C2, C2, np.full(k, 100.), np.ones(k))[1]); r2 = us.line_stats(C2, C2, C2, C2, np.ones(k), np.full(k, 100.), k)
    check(q >= 8 and np.isclose(r2['騙'], (q + w) * 252 / k), f'反覆穿越：騙＝（快敗 {q}＋影線 {w}）年化')
    flat = us.line_stats(*[np.full(50, 5.)] * 4, np.ones(50), np.full(50, 5.), 50); check(flat['慢'] != flat['慢'] and flat['騙'] == 0 and flat['黏'] == 1, '完全不動：慢＝nan、騙 0、黏線 100%')

def test_json():
    B = sm.ref_stock_bests(REF); r = rec.recommend(DF, REF, 'TEST', ref_bests_sm=B); g = r['shortMedium']; json.dumps(r, allow_nan=False); R = sm.select(DF, S)['短中期']
    check([x['key'] for x in r['ranges']] == ['short', 'medium', 'long'] and [x['final'] for x in r['ranges']] == [x['final'] for x in sel.select(DF, S0).values()], '既有 short／medium／long 與數值不變')
    check((g['key'], g['min'], g['max'], g['windowYears'], g['final']) == ('shortMedium', 15, 45, 1, R['final']) and [c['period'] for c in g['candidates']] == [c['均線'] for c in R['cands']] and g['rank']['n'] == 83, f"shortMedium＝網頁同一套選線（SMA{g['final']}）")
    O, H, L, C = (DF[k].to_numpy(float) for k in ('open', 'high', 'low', 'close')); u = us.line_stats(O, H, L, C, data.wilder_atr(DF), moving_average(DF.close, g['final']), 252); c = next(c for c in g['candidates'] if c['period'] == g['final'])
    check((c['slowDays'], c['fakeoutsPerYear'], c['stuckPct']) == (round(u['慢'], 1), round(u['騙'], 1), round(u['黏'] * 100, 1)), '候選附慢／騙／黏')
    prev = json.loads(json.dumps(r))
    a = rec.recommend(DF, REF, 'TEST', prev=prev)['shortMedium']; check(a['previousFinal'] == g['final'] and not a['held'] and a['final'] == g['final'], '上次相同：不需要沿用')
    P, s = sel.smoothed_scores(S, ranges=sm.RANGES); sc = dict(zip(P.tolist(), s.tolist()))
    for c0 in R['cands']:
        if c0['均線'] == R['final']: continue
        prev['shortMedium']['final'] = c0['均線']; b = rec.recommend(DF, REF, 'TEST', prev=prev)['shortMedium']; want = rec._hold_sm(R['final'], c0['均線'], R['cands'], sc, None)[0]
        check(b['held'] == want and b['final'] == (c0['均線'] if want else R['final']) and b['computedFinal'] == R['final'], f"遲滯：上次 SMA{c0['均線']} → held={want}")
    prev['scoring'] = 'x'; check(rec.recommend(DF, REF, 'TEST', prev=prev)['shortMedium']['previousFinal'] is None, '設定簽章不同：不沿用')
    v3 = {k: v for k, v in r.items() if k != 'shortMedium'}; check(rec.recommend(DF, REF, 'TEST', prev=v3)['shortMedium']['held'] is False, '上次是 VERSION 3 的檔案：正常計算')

if __name__ == '__main__':
    for k, v in list(globals().items()):
        if k.startswith('test_') and callable(v): print('#', k); v()
    print('ALL PASS')
