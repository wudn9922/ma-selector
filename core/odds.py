"""突破後機率：描述一條均線過去的突破後來怎樣（只顯示，不影響分數與選線）。
突破只看收盤：收盤從均線一側站到另一側的那天＝突破日（向下完全對稱）。突破失敗後收盤回到原側不算反向突破；失敗後沒有離開雜訊區（+1%／−1.5%）又穿回，算同一次。
收回＝之後某天收盤回到「當天的」均線原側。收盤站到新的一側滿 5 天、或二日成立／補成立，才算換邊（之後才會有反向突破）。
3%／5% 有兩個起點：
  E＝均線進場價：碰到前一日均線 +1%（向下 −1.5%）就進場，跳空用開盤價；所有突破（day34E）也算進「盤中碰到、收盤沒站上」的雜訊進場。同一天先進場才有最高價，所以進場當天就算。
  C＝突破日收盤價，從第二天開始看。
每個值＝[次數, 已有結果的次數]；結果還沒出來的不計。"""
import json
from functools import lru_cache
from pathlib import Path
import numpy as np
from .data import wilder_atr
from .ma import moving_average

BARS, UP, DN, TOL = 504, 1.01, .985, 1e-6
KEYS = ('ok', 'stay', 'back', 'e3', 'e5', 'c3', 'c5', 'okHigh', 'okE3', 'okE5', 'okC3', 'okC5', 'stayOk', 'stayBack', 'stayE3', 'stayE5', 'stayC3', 'stayC5',
        'failRev', 'failFlat', 'failGo', 'retouch', 'hold0', 'hold3', 'holdNew')
# (名稱, 主要鍵, 併列的第二鍵, 定義)
MAIN = (('隔天二日成立', 'ok', None, '突破隔天的最高價和收盤價都比突破日高（跌破看最低價和收盤價）。'),
        ('先到 3%／5%（均線＋1% 進場）', 'e3', 'e5', '盤中碰到均線＋1%（跌破 −1.5%）就進場，收回之前先漲（跌）到 3%／5%；包含收盤沒站上的雜訊進場。'),
        ('先到 3%／5%（突破日收盤進場）', 'c3', 'c5', '用突破日收盤價進場，收回之前先漲（跌）到 3%／5%。'),
        ('成立後：先過第二天高點', 'okHigh', None, '二日成立後，收回之前先超過第二天的最高價（跌破看最低價）。'),
        ('成立後：先到 3%／5%（均線＋1%）', 'okE3', 'okE5', '只看二日成立的突破，進場價同上。二日成立時價格已經先走了一段，所以比較高。'),
        ('成立後：先到 3%／5%（突破日收盤）', 'okC3', 'okC5', '只看二日成立的突破，從突破日收盤價算。'))
MORE = (('隔天沒成立，但還站著', 'stay', None, '二日沒成立，但隔天收盤還在突破那一側。'),
        ('隔天就收回', 'back', None, '隔天收盤就回到均線原來那側。'),
        ('站著之後：5 天內補成立', 'stayOk', None, '突破後第 2～5 天，有一天最高價和收盤價都超過突破日，而且之前沒收回。'),
        ('站著之後：收回', 'stayBack', None, '還沒補成立，20 天內就收回。'),
        ('站著之後：先到 3%／5%（均線＋1%）', 'stayE3', 'stayE5', '進場價同上，只看「沒成立但還站著」的突破。'),
        ('站著之後：先到 3%／5%（突破日收盤）', 'stayC3', 'stayC5', '同上，從突破日收盤價算。'),
        ('收回之後：反轉', 'failRev', None, '突破後 5 天內收回；從收回日收盤起 10 天內，先往反方向走 2 倍 ATR（近 14 天平均每日波動）。'),
        ('收回之後：整理', 'failFlat', None, '10 天內兩個方向都沒走到 2 倍 ATR。'),
        ('收回之後：再突破', 'failGo', None, '10 天內先往突破方向走 2 倍 ATR。'),
        ('收回之後：又碰到均線', 'retouch', None, '還沒離開就直接穿回，或離開均線後 20 天內再碰到（差 0.1 倍 ATR 以內）。'),
        ('回測均線：當天守住', 'hold0', None, '收回並離開均線後再碰到均線，當天收盤仍在原來那側。'),
        ('回測均線：連後 3 天都守住', 'hold3', None, '碰到均線那天和之後 3 天，收盤都在原來那側。'),
        ('回測均線：守住並續創新低', 'holdNew', None, '收盤穿回之前，20 天內先跌破收回以來的最低價（跌破失敗則看續創新高）。'))

def attempts(O, H, L, C, ma):
    """→ (突破 [(t, up)], 雜訊進場 [(t, up)])。只用到當天為止的資料決定某天算不算突破"""
    N = len(C); out = []; wick = []; t = 0
    while t < N and (np.isnan(ma[t]) or C[t] == ma[t]): t += 1
    if t >= N: return out, wick
    S = 1 if C[t] > ma[t] else -1; armed = True; run = 0; act = None; gt = lambda a, b: a - b > TOL * abs(b)
    left = lambda k: bool(C[k] <= ma[k] * DN if S < 0 else C[k] >= ma[k] * UP)
    for t in range(t + 1, N):
        n = -S; side = 1 if C[t] > ma[t] else -1 if C[t] < ma[t] else S; h = H if n > 0 else -L; c = n * C
        if act is None:
            if side == n:
                if armed: out.append((t, n > 0)); act = t; run = 1
                else:
                    run += 1
                    if run >= 5: S = n; armed = True; run = 0
            else:
                run = 0
                if armed and (H[t] >= ma[t - 1] * UP if n > 0 else L[t] <= ma[t - 1] * DN): wick.append((t, n > 0))
                if not armed and left(t): armed = True
        elif side != n: act = None; armed = left(t); run = 0
        else:
            run += 1
            if (gt(h[t], h[act]) and gt(c[t], c[act]) and t <= act + 5) or run >= 6: S = n; act = None; armed = True; run = 0
    return out, wick

def line_odds(df, p, kind='SMA', bars=BARS):
    """一條均線近 bars 根的突破 → {鍵: [次數, 已有結果的次數]}（KEYS 全部都有）"""
    O, Hh, Ll, C = (df[k].to_numpy(float) for k in ('open', 'high', 'low', 'close')); ma = np.asarray(moving_average(df.close, int(p), kind), float); atr = wilder_atr(df)
    N = len(C); R = {k: [0, 0] for k in KEYS}; gt = lambda a, b: a - b > TOL * abs(b)
    def add(k, v):
        if v is not None: R[k][0] += int(v); R[k][1] += 1
    B, W = attempts(O, Hh, Ll, C, ma); lo = N - bars
    for t, up in W:
        if t < lo: continue
        s = 1 if up else -1; h = Hh[t] if up else -Ll[t]; e = max(s * O[t], s * ma[t - 1] * (UP if up else DN))
        for g in (3, 5): add(f'e{g}', h >= e + g / 100 * abs(e))
    for t, up in B:
        u = t + 1
        if t < lo or u >= N: continue
        s = 1 if up else -1; H, L = (Hh, Ll) if up else (-Ll, -Hh); c, m, o = s * C, s * ma, s * O
        st = gt(H[u], H[t]) and gt(c[u], c[t]); side = 'ok' if st else 'stay' if c[u] >= m[u] else 'back'
        for k in ('ok', 'stay', 'back'): add(k, side == k)
        def reach(k0, target):
            for k in range(k0, N):
                if H[k] >= target: return 1
                if c[k] < m[k]: return 0
        ent = None                                    # 第一次碰到均線進場價的那天（收回當天為止）
        for k in range(t, N):
            U = m[k - 1] * (UP if up else DN)
            if H[k] >= U: ent = (k, max(o[k], U)); break
            if c[k] < m[k]: break
        for g in (3, 5):
            v = None if ent is None else reach(ent[0], ent[1] + g / 100 * abs(ent[1])); w = reach(u, c[t] + g / 100 * abs(c[t])); add(f'e{g}', v); add(f'c{g}', w)
            if side != 'back': add(f'{side}E{g}', v); add(f'{side}C{g}', w)
        if st: add('okHigh', next((gt(H[k], H[u]) for k in range(u + 1, N) if gt(H[k], H[u]) or c[k] < m[k]), None))
        if side == 'stay':
            r = None if u + 20 >= N else 0
            for k in range(u + 1, min(u + 21, N)):
                if k <= t + 5 and gt(H[k], H[t]) and gt(c[k], c[t]): r = 1; break
                if c[k] < m[k]: r = 2; break
            if r is not None: add('stayOk', r == 1); add('stayBack', r == 2)
        f = None                                      # 5 天內、（補）成立之前就收回的那天
        for k in range(u, min(t + 6, N)):
            if c[k] < m[k]: f = k; break
            if gt(H[k], H[t]) and gt(c[k], c[t]): break
        if f is None: continue
        r = None if f + 10 >= N else 'failFlat'
        for k in range(f + 1, min(f + 11, N)):
            a, b = H[k] >= c[f] + 2 * atr[f], L[k] <= c[f] - 2 * atr[f]
            if a or b: r = None if a and b else 'failGo' if a else 'failRev'; break
        if r:
            for k in ('failRev', 'failFlat', 'failGo'): add(k, r == k)
        # 回測均線：價格在原側（s*價格 < s*均線），先整根離開，再碰回來
        away = None; crossed = False
        for k in range(f + 1, min(f + 21, N)):
            if c[k] > m[k]: crossed = True; break
            if H[k] < m[k] - .1 * atr[k]: away = k; break
        if crossed: add('retouch', 1); continue
        if away is None:
            if f + 20 < N: add('retouch', 1)          # 20 天都黏在均線上
            continue
        q = next((k for k in range(away + 1, min(away + 21, N)) if H[k] >= m[k] - .1 * atr[k]), None)
        if q is None:
            if away + 20 < N: add('retouch', 0)
            continue
        add('retouch', 1); add('hold0', c[q] <= m[q])
        if q + 3 < N: add('hold3', all(c[k] <= m[k] for k in range(q, q + 4)))
        low = L[f:q].min(); v = None if q + 20 >= N else 0
        for k in range(q, min(q + 21, N)):
            if c[k] > m[k]: v = 0; break
            if k > q and gt(low, L[k]): v = 1; break
        add('holdNew', v)
    return R

@lru_cache(maxsize=1)
def overall(path=str(Path(__file__).resolve().parents[1] / 'data' / 'breakout_odds.json')):
    """全體對照數字（scripts/build_breakout_odds.py 產生）；檔案不存在 → None（表格就不顯示「全體」欄）"""
    f = Path(path); return json.loads(f.read_text()) if f.exists() else None

def cell(v):
    """[次數, 已有結果的次數] → '45%（13/29）'；沒有就 '—'"""
    return '—' if not v or not v[1] else f"{100 * v[0] / v[1]:.0f}%（{v[0]}/{v[1]}）"

def pair(d, a, b=None):
    """一格顯示：單一鍵，或 3%／5% 併列（次數以 3% 的為準）"""
    x = (d or {}).get(a)
    if b is None or not x or not x[1]: return cell(x)
    y = d[b]; return f"{100 * x[0] / x[1]:.0f}%／{100 * y[0] / y[1]:.0f}%（{x[1]} 次）" if y[1] else cell(x)
