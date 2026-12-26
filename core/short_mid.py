"""短中期合併選線（網頁的現行選線；JSON 的 shortMedium 區塊）
- 短期 15–33 與中期 34–45 合成一段「短中期」SMA15–45，全部用近 1 年資料；長期 46–110 與原本完全相同。
- 短中期權重＝原本中期的權重（原短期與長期權重的平均）：突破類減半，穿插加重並加入快敗。
- 候選、規則 B、短期 rescue 的規則與門檻不變（core/select.py）。
- 最後選擇以 20 左右優先：15–33 與 34–45 各自照規則選出一條；34–45 那條要結構分高出 ≥ PREFER_POINTS 分，而且反手報酬不低於另一條 5 個百分點以上，才改選它。
  沒被選上的 34–45 候選仍列在候選表。
原本的三段（score.WS、select.RANGES）保留不動：regression／凍結證據、實驗選線 v2 與 JSON 既有的 short／medium／long 都還用它。
依據與限制：experiments/short_mid_merge/report.md"""
import numpy as np, pandas as pd
from . import score, select as sel, standardize
WS = {'短中': {'突破': .125, '二日': .10, '回測': .075, '雜訊': .075, '穿插': .375, '快敗': .25}, '長': score.WS['長']}
RANGES = (('短中期', 15, 45, 252), ('長期', 46, 110, 756))
SPLIT = 33                                          # 15–33＝優先；34–45＝要明顯較好才選
PREFER_POINTS = 10.0                                # 「明顯較好」＝與短期 rescue 相同的 10 分（sel.RESCUE_POINTS）

def _apply(S, ws=None):
    """S：score.score_table／standardize.scores_from_features 的輸出（只用百分位欄）→ 換成 分數_短中、分數_長、分數"""
    ws = score.normalize_ws(ws or WS)
    comp = lambda w, y: sum(v * S[f'p{k}_{y}' if k in ('穿插', '快敗') else 'p' + k] for k, v in w.items())
    P = S.drop(columns=['分數_短', '分數_中', '分數_長', '分數']); P['分數_短中'] = comp(ws['短中'], '1y'); P['分數_長'] = comp(ws['長'], '3y')
    P['分數'] = np.where(P.period <= RANGES[0][2], P['分數_短中'], P['分數_長']); return P

def score_table(M, ref, ws=None, pct_mode=score.PCT_MODE): return _apply(score.score_table(M, ref, pct_mode=pct_mode), ws)

def prefer_short(a, b, points=PREFER_POINTS):
    """a＝15–33 選出的候選、b＝34–45 選出的候選（select() 的候選 dict）→ 最後選哪一個"""
    return b if b['結構分'] >= a['結構分'] + points and b['反手報酬'] >= a['反手報酬'] - sel.SAR_PP else a

def select(df, S, gap=sel.GAP, points=PREFER_POINTS, **kw):
    """→ {'短中期', '長期'}，格式同 sel.select()。分數在 15–45 整段平滑後才分成兩組挑選"""
    nm, lo, hi, W = RANGES[0]
    r = sel.select(df, S, gap=gap, ranges=((nm, lo, SPLIT, W), ('40左右', SPLIT + 1, hi, W), RANGES[1]), smooth_ranges=RANGES, **kw)
    g, h = r[nm], r['40左右']; of = lambda x: next(c for c in x['cands'] if c['均線'] == x['final'])
    f = prefer_short(of(g), of(h), points); top = max(c['結構分'] for c in g['cands'] + h['cands']); cands = list(g['cands'])
    # 34–45 的候選：與整段最高分差 ≤ gap、和已列出的差 >2 才列；被選上的一定列
    for c in h['cands']:
        if c is f or (c['結構分'] >= top - gap and all(abs(c['均線'] - d['均線']) > 2 for d in cands if d is not f)): cands.append(c)
    if f not in g['cands']: cands = [c for c in cands if c is f or abs(c['均線'] - f['均線']) > 2]
    return {nm: dict(final=f['均線'], cands=sorted(cands, key=lambda c: (-c['結構分'], c['均線'])), best=max(g['best'], h['best'])), '長期': r['長期']}

def range_bests(S): return standardize.range_bests(S, ranges=RANGES)

def ref_stock_bests(ref, ws=None):
    """基準每檔股票的區間最高分 → DataFrame(ticker, 短中期, 長期)"""
    ref = ref.reset_index(drop=True); S = _apply(standardize.scores_from_features(ref, ref), ws); S['ticker'] = ref['ticker'].to_numpy()
    return pd.DataFrame([{'ticker': t, **range_bests(g)} for t, g in S.groupby('ticker', sort=False)])
