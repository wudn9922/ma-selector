"""實戰指標（只顯示，不參與分數與選線）：慢幾天、騙幾次、黏線幾 %，三項都是越低越好。
慢（天）＝價格波段轉折（從高低點反轉達 ZZ_ATR 倍 ATR 才確認；轉折日＝高低點當天）後，收盤明顯站到正確一側（差 >0.1 ATR）平均要幾天；
  到下一個轉折都沒換邊 → 以整段長度計；最後一段還沒換邊 → 計到最後一根。波段是事後標出來的，只能描述過去。
騙（次/年）＝明顯穿越後 5 根內又穿回（同 metrics.quickfail_counts）＋影線假突破（events 的 wick）。
黏線＝收盤離均線 ≤ STUCK_ATR 倍 ATR 的天數比例。"""
import numpy as np
from . import events as ev
from .metrics import SV, clear_crossings, quickfail_counts
ZZ_ATR, STUCK_ATR = 3.0, 0.5

def swings(H, L, atr, k=ZZ_ATR):
    """價格波段轉折（與均線無關）→ [(轉折 K 棒, 之後方向 +1/−1)]"""
    d = hi = lo = 0; out = []
    for t in range(1, len(H)):
        if d >= 0 and H[t] > H[hi]: hi = t
        if d <= 0 and L[t] < L[lo]: lo = t
        if d >= 0 and hi < t and H[hi] - L[t] >= k * atr[t]: out.append((hi, -1)); d = -1; lo = t
        elif d <= 0 and lo < t and H[t] - L[lo] >= k * atr[t]: out.append((lo, 1)); d = 1; hi = t
    return out

def line_stats(O, H, L, C, atr, ma, W, piv=None):
    """一條均線近 W 根的 dict(慢, 騙, 黏)；piv＝swings(H, L, atr)，同一檔多條均線可共用。沒有轉折 → 慢＝nan"""
    N = len(C); lo = max(N - W, 0); d = C - ma; piv = swings(H, L, atr) if piv is None else piv
    side = np.where(np.isnan(d), 0, np.where(d > SV * atr, 1, np.where(d < -SV * atr, -1, 0)))
    i = np.where(side != 0, np.arange(N), 0); np.maximum.accumulate(i, out=i); side = side[i]      # 沒有明顯在某一側的日子沿用前一側
    lag = []
    for j, (t, g) in enumerate(piv):
        if t < lo: continue
        e = piv[j + 1][0] if j + 1 < len(piv) else N; ok = np.flatnonzero(side[t:e] == g); lag.append(int(ok[0]) if len(ok) else e - t)
    _n, quick, _p = quickfail_counts(clear_crossings(C, ma, atr), lo, N)
    wick = sum(v['t'] >= lo for v in ev.events(O, H, L, C, ma, atr)[1])
    near = np.abs(d[lo:]) <= STUCK_ATR * atr[lo:]; valid = ~np.isnan(d[lo:])
    return dict(慢=float(np.mean(lag)) if lag else float('nan'), 騙=(quick + wick) * 252 / max(N - lo, 1), 黏=float(near[valid].mean()) if valid.any() else float('nan'))
