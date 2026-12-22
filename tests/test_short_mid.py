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
    # 規則 B 與 rescue 獨立重算
    c = R['短中期']['cands']; top = max(x['反手報酬'] for x in c); f = min((x for x in c if x['反手報酬'] >= top - .05), key=lambda x: (-x['結構分'], x['均線']))
    check(R['短中期']['final'] == sel.structural_rescue(c, [x for x in c if x['反手報酬'] >= top - .05], f)['均線'], '短中期套用規則 B＋rescue')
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
    f = next(c for c in R['cands'] if c['均線'] == R['final']); top = max(c['反手報酬'] for c in R['cands'])
    for c0 in R['cands']:
        if c0 is f: continue
        prev['shortMedium']['final'] = c0['均線']; b = rec.recommend(DF, REF, 'TEST', prev=prev)['shortMedium']; want = f['結構分'] - c0['結構分'] < rec.HYST_POINTS and c0['反手報酬'] >= top - sel.SAR_PP
        check(b['held'] == want and b['final'] == (c0['均線'] if want else R['final']) and b['computedFinal'] == R['final'], f"遲滯：上次 SMA{c0['均線']} → held={want}")
    prev['scoring'] = 'x'; check(rec.recommend(DF, REF, 'TEST', prev=prev)['shortMedium']['previousFinal'] is None, '設定簽章不同：不沿用')
    v3 = {k: v for k, v in r.items() if k != 'shortMedium'}; check(rec.recommend(DF, REF, 'TEST', prev=v3)['shortMedium']['held'] is False, '上次是 VERSION 3 的檔案：正常計算')

if __name__ == '__main__':
    for k, v in list(globals().items()):
        if k.startswith('test_') and callable(v): print('#', k); v()
    print('ALL PASS')
