"""短中期合併選線（網頁的現行選線；JSON 的 shortMedium 區塊）
- 短期 15–33 與中期 34–45 合成一段「短中期」SMA15–45，全部用近 1 年資料；長期 46–110 與原本完全相同。
- 短中期權重＝原本中期的權重（原短期與長期權重的平均）：突破類減半，穿插加重並加入快敗。
- 候選、規則 B、短期 rescue 的規則與門檻不變（core/select.py，傳入 ranges=RANGES）。
原本的三段（score.WS、select.RANGES）保留不動：regression／凍結證據、實驗選線 v2 與 JSON 既有的 short／medium／long 都還用它。
依據與限制：experiments/short_mid_merge/report.md"""
import numpy as np, pandas as pd
from . import score, select as sel, standardize
WS = {'短中': {'突破': .125, '二日': .10, '回測': .075, '雜訊': .075, '穿插': .375, '快敗': .25}, '長': score.WS['長']}
RANGES = (('短中期', 15, 45, 252), ('長期', 46, 110, 756))

def _apply(S, ws=None):
    """S：score.score_table／standardize.scores_from_features 的輸出（只用百分位欄）→ 換成 分數_短中、分數_長、分數"""
    ws = score.normalize_ws(ws or WS)
    comp = lambda w, y: sum(v * S[f'p{k}_{y}' if k in ('穿插', '快敗') else 'p' + k] for k, v in w.items())
    P = S.drop(columns=['分數_短', '分數_中', '分數_長', '分數']); P['分數_短中'] = comp(ws['短中'], '1y'); P['分數_長'] = comp(ws['長'], '3y')
    P['分數'] = np.where(P.period <= RANGES[0][2], P['分數_短中'], P['分數_長']); return P

def score_table(M, ref, ws=None, pct_mode=score.PCT_MODE): return _apply(score.score_table(M, ref, pct_mode=pct_mode), ws)

def select(df, S, **kw): return sel.select(df, S, ranges=RANGES, **kw)

def range_bests(S): return standardize.range_bests(S, ranges=RANGES)

def ref_stock_bests(ref, ws=None):
    """基準每檔股票的區間最高分 → DataFrame(ticker, 短中期, 長期)"""
    ref = ref.reset_index(drop=True); S = _apply(standardize.scores_from_features(ref, ref), ws); S['ticker'] = ref['ticker'].to_numpy()
    return pd.DataFrame([{'ticker': t, **range_bests(g)} for t, g in S.groupby('ticker', sort=False)])
