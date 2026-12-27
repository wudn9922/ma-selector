"""實戰指標 core/usability.py（慢幾天／騙幾次／黏線；只顯示，不影響選線）
用法：python tests/test_usability.py"""
import sys
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from core import metrics, usability as us
def check(cond, msg): print(('PASS ' if cond else 'FAIL ') + msg); assert cond, msg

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

if __name__ == '__main__':
    test_usability(); print('ALL PASS')
