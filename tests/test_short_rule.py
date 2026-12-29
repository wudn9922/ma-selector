"""core/short_rule.py（短期雜訊／穿插加重＋沿用舊線）的測試；合成股價，不連 Yahoo。
用法：python tests/test_short_rule.py"""
import sys
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
from regression_synth import synth
from core import data, metrics, score, select as sel, short_rule as sr, standardize, odds
from core.recommend import recommend

def check(cond, msg): print(('PASS ' if cond else 'FAIL ') + msg); assert cond, msg

REF = pd.read_parquet(ROOT / 'data' / 'reference.parquet'); WS = sr.weights()
_CACHE = {}
def load(seed, n=1300):
    """→ (df, M, 短期新權重的分數表, select() 結果)"""
    if (seed, n) not in _CACHE:
        df = data.normalize(synth(seed, n=n)); M = metrics.compute_metrics(df); S = score.score_table(M, REF, WS)
        _CACHE[seed, n] = df, M, S, sel.select(df, S)
    return _CACHE[seed, n]

class patched:
    def __init__(self, obj, name, value): self.a = (obj, name, value)
    def __enter__(self): obj, name, value = self.a; self.old = getattr(obj, name); setattr(obj, name, value)
    def __exit__(self, *e): setattr(self.a[0], self.a[1], self.old)

def replay_picks(df, S, final):
    """replay 傳給 keep() 的 picks（由舊到新，最後一個是目前這一步）與重播時 select() 看到的根數"""
    got, lens = [], []; o_keep, o_select = sr.keep, sel.select
    def spy_keep(picks): got.extend(picks); return o_keep(picks)
    def spy_select(d, *a, **k): lens.append(len(d)); return o_select(d, *a, **k)
    with patched(sr, 'keep', spy_keep), patched(sel, 'select', spy_select): p = sr.replay(df, S, final, REF, WS)
    return p, got, lens

def test_weights():
    check(sr.WS_SHORT == {'突破': .25, '二日': 0., '回測': .15, '雜訊': .25, '穿插': .35} and abs(sum(sr.WS_SHORT.values()) - 1) < 1e-12, f'短期新權重 {sr.WS_SHORT}')
    check(WS == {'短': sr.WS_SHORT, '中短': score.WS['短'], '長': score.WS['長']}, 'weights()：短＝新權重、中短＝原短期權重、長＝原長期權重')
    a, b = {'突破': 1.0}, {'快敗': 1.0}; w = sr.weights(a, b)
    check(w['短'] == a and w['長'] == b and w['中短'] == score.WS['短'] and w['短'] is not a, '網頁滑桿覆寫短／長，中短不受影響')
    check(score.WS == {'短': {'突破': .25, '二日': .20, '回測': .15, '雜訊': .15, '穿插': .25}, '長': {'快敗': .50, '穿插': .50}}, 'score.WS 預設沒有改')
    check((sr.KEEP_POINTS, sr.MONTHS, sr.MIN_BARS) == (10.0, 12, 376), '沿用門檻 10 分、12 個月底、至少 376 根')

def test_mid_and_long_scores_unchanged():
    _df, M, S, _R = load(42); S0 = score.score_table(M, REF)
    check(np.array_equal(S['分數_中'].to_numpy(), S0['分數_中'].to_numpy()), "'中短'：中期分數與原本的 分數_中 完全相同")
    check(np.array_equal(S['分數_長'].to_numpy(), S0['分數_長'].to_numpy()), '長期分數完全相同')
    check(not np.array_equal(S['分數_短'].to_numpy(), S0['分數_短'].to_numpy()), '短期分數確實改變')
    F = score.make_features(M); F0 = standardize.scores_from_features(F, REF); F1 = standardize.scores_from_features(F, REF, WS)
    check(np.array_equal(F1['分數_中'].to_numpy(), F0['分數_中'].to_numpy()) and np.array_equal(F1['分數'].to_numpy(), S['分數'].to_numpy()), 'standardize（股票層級排名）同樣支援 中短，且等於 score_table')

def test_keep():
    old = (20, {20: 50.0})
    check(sr.keep([old, (25, {20: 50.0, 25: 60.0})]) == 25, '剛好高 10.0 分 → 換')
    check(sr.keep([old, (25, {20: 50.0, 25: 59.99})]) == 20, '高 9.99 分 → 沿用')
    check(sr.keep([old, (25, {20: 50.0, 25: 40.0})]) == 20, '新線分數較低 → 沿用')
    check(sr.keep([old]) == 20, '只有一步 → 就是那條')
    check(sr.keep([old, (25, {20: 50.0, 25: 59.0}), (30, {20: 30.0, 25: 90.0, 30: 40.0})]) == 30, '比較對象是沿用中的線（不是上一步新選的線），分數用當步的')
    check(sr.keep([old, (25, {20: 50.0, 25: 70.0}), (30, {25: 70.0, 30: 79.0})]) == 25, '換線後，下一步跟新的沿用線比')

def ends_of(df):
    """獨立算法：每個月最後一根（最新一天所在的月份除外）為止的根數，取最近 12 個"""
    last = {}
    for i, d in enumerate(df.date): last[(d.year, d.month)] = i + 1
    return [last[k] for k in sorted(last)][:-1][-12:]

def test_month_ends_are_fixed():
    df = load(3, 1300)[0]; e = sr.month_ends(df.date); check(e == ends_of(df) and len(e) == 12, f'檢查點＝最近 12 個月底：{e}')
    n0 = ends_of(df)[-1]      # 最新一天所在的月份裡，每天的檢查點都相同；跨到下個月才往前移一格
    check(all(sr.month_ends(df.date.iloc[:n]) == e for n in range(n0 + 1, len(df) + 1)), '同一個月內每天的檢查點完全相同')
    check(sr.month_ends(df.date.iloc[:n0])[-1] == e[-2] and sr.month_ends(df.date.iloc[:n0])[1:] == e[:-1], '月底當天：前一個月底是最後一個檢查點，整組差一格')
    check(sr.month_ends(df.date.iloc[:1]) == [], '只有一根 → 沒有檢查點')

def test_replay_skips_short_months():
    for n in (376, 377, 397, 439, 1300):
        df, _M, S, R = load(3, n); want = [e for e in ends_of(df) if e >= 376]; final = int(R['短期']['final']); p, picks, lens = replay_picks(df, S, final)
        check(lens == want and len(picks) == len(want) + 1 and picks[-1][0] == final, f'{n} 根：重播根數 {lens}（<376 根的月份略過），最後一步用目前結果')
        if not want: check(p == final, f'{n} 根：沒有可重播的月份 → 就是目前的線')

def test_replay_matches_independent_computation():
    df, _M, S, R = load(42); final = int(R['短期']['final']); p, picks, _ = replay_picks(df, S, final)
    want = []
    for n in ends_of(df):     # 每個月底用「整條流程」獨立重算（全部週期、整個基準、三個區間）
        d = df.iloc[:n].reset_index(drop=True); s = score.score_table(metrics.compute_metrics(d), REF, WS)
        P, Ss = sel.smoothed_scores(s); want.append((int(sel.select(d, s)['短期']['final']), {int(a): float(b) for a, b in zip(P, Ss) if 15 <= a <= 33}))
    check([f for f, _s in picks[:-1]] == [f for f, _s in want], f'每月重選的線與整條流程相同：{[f for f, _s in want]}')
    check(all(abs(s[a] - b) < 1e-9 for (_f, s), (_g, w) in zip(picks[:-1], want) for a, b in w.items()), '每月的平滑結構分相同')
    P, Ss = sel.smoothed_scores(S); want.append((final, dict(zip(P.tolist(), Ss.tolist()))))
    check(p == sr.keep(want), f'replay＝keep(逐月結果)：{p}')

def _bent(df, last):
    """最後 last 根的價格改掉（一根漲一根跌）"""
    d = df.copy(); f = np.where(np.arange(last) % 2, 1.12, 0.88)
    for c in ('open', 'high', 'low', 'close'): d.loc[d.index[-last:], c] = d[c].to_numpy()[-last:] * f
    return d

def test_no_look_ahead():
    df, _M, S, R = load(42); _p, picks, _ = replay_picks(df, S, int(R['短期']['final']))
    E = ends_of(df); d2 = _bent(df, len(df) - E[-1]); S2 = score.score_table(metrics.compute_metrics(d2), REF, WS); _p2, picks2, _ = replay_picks(d2, S2, int(sel.select(d2, S2)['短期']['final']))
    check(picks2[:-1] == picks[:-1], '改掉最近月底之後的 K 棒：所有月底的選擇與分數完全不變')
    check(picks2[-1][1] != picks[-1][1], '（對照）目前這一步的分數確實變了')
    d3 = _bent(df, len(df) - E[-3]); S3 = score.score_table(metrics.compute_metrics(d3), REF, WS); _p3, picks3, _ = replay_picks(d3, S3, int(sel.select(d3, S3)['短期']['final']))
    check(picks3[:-3] == picks[:-3] and picks3[-2][1] != picks[-2][1], '改掉倒數第三個月底之後的 K 棒：只有看得到那些 K 棒的月份改變')

def test_apply():
    held_seen = 0
    for seed in (3, 7, 11, 42):
        df, _M, S, R = load(seed); before = {nm: dict(r, cands=list(r['cands'])) for nm, r in R.items()}; A = sr.apply(df, S, R, REF, WS)
        a, r = A['短期'], R['短期']
        check(list(A) == list(R) and A['中期'] is R['中期'] and A['長期'] is R['長期'], f'seed {seed}：中期、長期原物件不動（同 select()）')
        check(R['短期']['final'] == before['短期']['final'] and R['短期']['cands'] == before['短期']['cands'] and 'held' not in R['短期'], f'seed {seed}：不修改傳入的 R')
        check(a['computed'] == r['final'] and a['held'] == (a['final'] != r['final']) and 15 <= a['final'] <= 33, f"seed {seed}：computed＝select() 的 final（{a['computed']}），final {a['final']}，held {a['held']}")
        check(any(c['均線'] == a['final'] for c in a['cands']) and a['cands'][:len(r['cands'])] == r['cands'] and len(a['cands']) <= len(r['cands']) + 1, f'seed {seed}：final 一定在候選裡，原候選順序不變')
        check({k: v for k, v in a.items() if k not in ('final', 'computed', 'held', 'cands')} == {k: v for k, v in r.items() if k not in ('final', 'cands')}, f'seed {seed}：短期其他欄位不變')
        held_seen += a['held']
    print(f'# {held_seen} 個 seed 沿用了舊線')

def test_apply_appends_missing_line():
    df, _M, S, R = load(42); r = R['短期']; have = {c['均線'] for c in r['cands']}; p = next(x for x in range(15, 34) if x not in have)
    with patched(sr, 'replay', lambda *a, **k: p): a = sr.apply(df, S, R, REF, WS)['短期']
    P, Ss = sel.smoothed_scores(S); c = a['cands'][-1]
    check(a['final'] == p and a['held'] and len(a['cands']) == len(r['cands']) + 1 and c['均線'] == p and c['結構分'] == float(Ss[P == p][0]), f'沿用的 SMA{p} 不在候選 → 補在最後')
    check(set(c) == set(r['cands'][0]), f'補上的候選欄位與 select() 相同：{sorted(c)}')
    for c0 in r['cands']:   # 對已在候選裡的線重算，數值要和 select() 一樣
        c1 = sr._candidate(df, c0['均線'], c0['結構分'], 'SMA', sr.ev.COST, sel.WINDOW_MODE)
        check(c1 == c0, f"_candidate(SMA{c0['均線']}) 與 select() 的候選逐項相同")
    with patched(sr, 'replay', lambda *a, **k: int(r['final'])): a = sr.apply(df, S, R, REF, WS)['短期']
    check(not a['held'] and a['cands'] == r['cands'] and a['final'] == r['final'], '沿用結果＝新選的線 → held False、候選不變')

def test_keep_threshold_reaches_apply():
    for seed in (3, 7, 11, 42):
        df, _M, S, R = load(seed); _p, picks, _ = replay_picks(df, S, int(R['短期']['final']))
        with patched(sr, 'KEEP_POINTS', 1e9): old = sr.apply(df, S, R, REF, WS)['短期']
        with patched(sr, 'KEEP_POINTS', -1e9): new = sr.apply(df, S, R, REF, WS)['短期']
        check(old['final'] == picks[0][0] and new['final'] == R['短期']['final'] and not new['held'], f'seed {seed}：門檻極大＝一直用最早的線（{picks[0][0]}），極小＝每次都換')

def _strip_short(r): return {k: v for k, v in r.items() if k not in ('version', 'shortRule', 'ranges', 'suitability')}

def _no_odds(r):
    """拿掉 VERSION 5 新增的突破後機率（short_rule=True 才有）"""
    return {**r, 'ranges': [{**{k: v for k, v in g.items() if k != 'oddsAll'}, 'candidates': [{k: v for k, v in c.items() if k != 'odds'} for c in g['candidates']]} for g in r['ranges']]}

def test_recommend():
    for seed in (7, 42):
        df, M, S, R = load(seed); base = recommend(df, REF, 'TEST')
        check(repr(recommend(df, REF, 'TEST', short_rule=False)) == repr(base), f'seed {seed}：short_rule=False 與預設逐項相同')
        check(base['version'] == 3 and 'shortRule' not in base, '預設仍是 VERSION 3、沒有 shortRule')
        R0 = sel.select(df, score.score_table(M, REF))
        check([g['final'] for g in base['ranges']] == [R0[nm]['final'] for nm, *_ in sel.RANGES], '預設的最後選擇＝原權重的 select()')
        r = recommend(df, REF, 'TEST', short_rule=True); A = sr.apply(df, S, R, REF, WS); a = A['短期']; g = r['ranges'][0]
        check(r['version'] == 5 and r['shortRule'] == sr.RULE_ID and set(r) - set(base) == {'shortRule'}, f"VERSION 5、shortRule＝{r['shortRule']}，只多這個頂層欄位")
        pooled = odds.overall()['groups']['US']
        for x, b in zip(r['ranges'], base['ranges']):
            check(x['oddsAll'] == pooled[x['key']] and all(c['odds'] == odds.line_odds(df, c['period'], 'SMA') for c in x['candidates']) and 'oddsAll' not in b and not any('odds' in c for c in b['candidates']),
                  f"seed {seed} {x['key']}：每條候選的 odds＝line_odds、oddsAll＝美股全體；預設沒有這兩個欄位")
        check(recommend(df, REF, '^DJI', short_rule=True)['ranges'][0]['oddsAll'] == odds.overall()['groups']['IDX']['short'] and recommend(df, REF, '2330.TW', short_rule=True)['ranges'][2]['oddsAll'] == odds.overall()['groups']['TW']['long'], '指數用 IDX、台股用 TW 的全體數字')
        check(_no_odds(r)['ranges'][1:] == base['ranges'][1:] and _strip_short(r) == _strip_short(base) and r['suitability']['long'] == base['suitability']['long'], f'seed {seed}：中期、長期與預設逐項相同')
        check((g['final'], g['computedFinal'], g['held']) == (a['final'], a['computed'], a['held']) and g['previousFinal'] is None, f"seed {seed}：短期 final {g['final']}／computed {g['computedFinal']}／held {g['held']}＝short_rule.apply")
        check([c['period'] for c in g['candidates']] == [c['均線'] for c in a['cands']] and any(c['period'] == g['final'] for c in g['candidates']), '短期候選＝apply 的候選，含 final')
        for p in (15, 24, 33, g['computedFinal']):
            prev = {**r, 'ranges': [dict(x, final=p) if x['key'] == 'short' else x for x in r['ranges']]}; q = recommend(df, REF, 'TEST', short_rule=True, prev=prev)
            qs = q['ranges'][0]
            check(qs['previousFinal'] == p and {k: v for k, v in qs.items() if k != 'previousFinal'} == {k: v for k, v in g.items() if k != 'previousFinal'}, f'seed {seed}：上次短期 {p} → previousFinal 照記，短期結果不受影響')
        prev = {**base, 'ranges': [dict(x, final=x['min'] + 1) for x in base['ranges']]}
        check(_no_odds(recommend(df, REF, 'TEST', short_rule=True, prev=prev))['ranges'][1:] == recommend(df, REF, 'TEST', prev=prev)['ranges'][1:], f'seed {seed}：有上次檔案時，中期、長期的 hysteresis 與預設相同')
    df, _M, S, R = load(42); r = R['短期']; p = next(x for x in range(15, 34) if x not in {c['均線'] for c in r['cands']})
    with patched(sr, 'replay', lambda *a, **k: p): o = recommend(df, REF, 'TEST', short_rule=True)
    g = o['ranges'][0]
    check(g['held'] is True and g['final'] == p and g['computedFinal'] == r['final'] and g['previousFinal'] is None and g['candidates'][-1]['period'] == p and len(g['candidates']) == len(r['cands']) + 1,
          f'沿用的 SMA{p} 不在候選 → JSON 的 final 是它、held=True、補進 candidates')

if __name__ == '__main__':
    test_weights(); test_mid_and_long_scores_unchanged(); test_keep(); test_replay_skips_short_months(); test_replay_matches_independent_computation()
    test_no_look_ahead(); test_apply(); test_apply_appends_missing_line(); test_keep_threshold_reaches_apply(); test_recommend(); print('ALL PASS')
