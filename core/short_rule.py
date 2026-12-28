"""短期（SMA15–33）選線規則：雜訊、糾結（穿插）加重＋沿用舊線。網頁與批次（Atlas JSON）使用；中期、長期不變。
1) 權重：突破 25、回測 15、雜訊 25、穿插 35；二日法則不計分。中期仍用原本的短期權重（score.WS['短']）與長期各半混合（ws['中短']）。
2) 沿用：用最近 12 個「每月最後一個交易日」加上最新一天，依序各重選一次；新線的平滑結構分沒有比舊線高出 10 分以上就不換。
   每次都從頭重播（不讀上一次的檔案），所以網頁與批次在同一份資料上一定得到同一條線。
   檢查點固定在月底，不會每天跟著移動（從最新一天每 21 根往回數的寫法，隔 10 天有 15% 的股票換線超過 2 天；固定月底是 3%）。
驗證（2026-12，使用者自選股 73 檔）：每月換線超過 2 天 28% → 12%；與使用者的線差 2 天內 32 → 36／65 檔（差異可能是運氣）；被騙次數沒有減少（見 README）。
score.WS、recommend() 的預設都沒有改：不傳 short_rule 時輸出與先前逐位元組相同（凍結證據、regression 不受影響）。"""
import numpy as np, pandas as pd
from . import backtest as bt, events as ev, metrics, score, select as sel
from .data import wilder_atr
from .ma import moving_average
WS_SHORT = {'突破': .25, '二日': 0., '回測': .15, '雜訊': .25, '穿插': .35}
KEEP_POINTS, MONTHS = 10.0, 12
MIN_BARS = 250 + 126                     # 同 recommend.MIN_BARS：重播到太早、資料不夠的月份就略過
RULE_ID = 'noise25+cross35+keep10x12m'

def weights(short=None, long=None):
    """score_table 用的權重；short／long 可由網頁滑桿覆寫"""
    return {'短': dict(short or WS_SHORT), '中短': dict(score.WS['短']), '長': dict(long or score.WS['長'])}

def keep(picks):
    """picks：由舊到新的 [(新選的線, {週期: 平滑結構分})] → 最後使用的線"""
    cur = None
    for f, s in picks:
        if cur is None or s[f] - s[cur] >= KEEP_POINTS: cur = f
    return cur

def month_ends(dates, months=MONTHS):
    """最近 months 個「已結束月份」的根數（該月最後一個交易日為止，含當日）；最新一天所在的月份不算"""
    m = pd.DatetimeIndex(pd.to_datetime(dates)).year * 12 + pd.DatetimeIndex(pd.to_datetime(dates)).month
    return (np.flatnonzero(np.diff(np.asarray(m))) + 1).tolist()[-months:]

def replay(df, S, final, ref, ws, gap=sel.GAP, kind='SMA', cost=ev.COST, window_mode=sel.WINDOW_MODE):
    """S、final＝目前的分數表與 select() 短期結果（最後一步直接用，不重算）→ 沿用後的短期均線"""
    short = tuple(r for r in sel.RANGES if r[0] == '短期'); _nm, lo, hi, _w = short[0]
    r0 = ref[(ref['period'] >= lo) & (ref['period'] <= hi)]; picks = []
    for n in month_ends(df.date):
        if n < MIN_BARS: continue
        d = df.iloc[:n].reset_index(drop=True); s = score.score_table(metrics.compute_metrics(d, periods=range(lo, hi + 1), kind=kind), r0, ws)
        P, Ss = sel.smoothed_scores(s); f = sel.select(d, s, gap=gap, kind=kind, cost=cost, window_mode=window_mode, ranges=short)['短期']['final']
        picks.append((int(f), dict(zip(P.tolist(), Ss.tolist()))))
    P, Ss = sel.smoothed_scores(S); picks.append((int(final), dict(zip(P.tolist(), Ss.tolist()))))
    return keep(picks)

def _candidate(df, p, s, kind, cost, window_mode):
    """沿用的線不在候選裡時，補上與 select() 候選相同的欄位"""
    O, H, L, C, V = (df[k].to_numpy(float) for k in ('open', 'high', 'low', 'close', 'volume')); atr = wilder_atr(df); ma = moving_average(df.close, p, kind)
    lo = max(len(C) - sel.RANGES[0][3], 0); a, _ = bt.run(O, H, L, C, V, ma, atr, lo=lo, mode='simple', longonly=True, cost=cost, window_mode=window_mode)
    b, _ = bt.run(O, H, L, C, V, ma, atr, lo=lo, mode='complex', longonly=True, cost=cost, window_mode=window_mode); r = sel.sar_stats(O, H, L, C, atr, ma, lo, cost=cost, window_mode=window_mode)
    return {'均線': p, '分數': round(s, 1), '結構分': s, '簡單報酬': a['總報酬'], '簡單回撤': a['最大回撤'], '複雜報酬': b['總報酬'], '複雜回撤': b['最大回撤'],
            '反手報酬': r['報酬'], '反手回撤': r['回撤'], '反手勝率': r['勝率'], '反手筆數': r['筆數'], '回測平均': r['報酬']}

def apply(df, S, R, ref, ws, gap=sel.GAP, kind='SMA', cost=ev.COST, window_mode=sel.WINDOW_MODE):
    """R＝select() 的完整結果 → 新的 R：只換短期（final＝沿用後、computed＝這次新算的、held）；final 一定在候選裡。中期、長期原樣"""
    r = R['短期']; f = int(r['final']); p = int(replay(df, S, f, ref, ws, gap, kind, cost, window_mode)); cands = list(r['cands'])
    if all(c['均線'] != p for c in cands):
        P, Ss = sel.smoothed_scores(S); cands.append(_candidate(df, p, float(Ss[np.flatnonzero(P == p)[0]]), kind, cost, window_mode))
    return {**R, '短期': {**r, 'final': p, 'computed': f, 'held': p != f, 'cands': cands}}
