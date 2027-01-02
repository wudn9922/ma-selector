"""core/odds.py（突破後機率，只顯示）的測試：手寫 K 棒、答案照定義用手算；不連網。
多數案例把均線固定在 100、ATR 固定在 2（換掉 odds.moving_average／wilder_atr），門檻就是：
進場 101（向上）／98.5（向下）、貼回均線 99.8、收回後 ±2 倍 ATR。
用法：python tests/test_odds.py"""
import json, sys
from contextlib import contextmanager
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
from regression_synth import synth
from core import data, odds

def check(cond, msg): print(('PASS ' if cond else 'FAIL ') + msg); assert cond, msg

# (開, 高, 低, 收)
START = (99, 99.5, 98.8, 99)                 # 在均線下方
BRK = (99.5, 101.5, 99.4, 100.8)             # 突破日：進場 101（3%＝104.03、5%＝106.05）；收盤進場 3%＝103.824、5%＝105.84
BACK = (100, 100.2, 99, 99.5)                # 收回（沒離開雜訊區）

def frame(bars):
    df = pd.DataFrame(bars, columns=['open', 'high', 'low', 'close']).astype(float)
    df['volume'] = 1.0; df['time'] = pd.date_range('2020-01-01', periods=len(df)).strftime('%Y-%m-%d')
    return data.normalize(df)

@contextmanager
def fixed():
    o = (odds.moving_average, odds.wilder_atr)
    odds.moving_average = lambda close, p, kind='SMA': np.full(len(close), 100.0); odds.wilder_atr = lambda df, n=14: np.full(len(df), 2.0)
    try: yield
    finally: odds.moving_average, odds.wilder_atr = o

def run(bars):
    with fixed(): return odds.line_odds(frame(bars), 20)

def att(bars):
    d = frame(bars); return odds.attempts(*(d[k].to_numpy(float) for k in ('open', 'high', 'low', 'close')), np.full(len(d), 100.0))

def expect(R, msg, **want):
    """沒列出的鍵都必須是 [0, 0]"""
    full = {k: list(want.get(k, [0, 0])) for k in odds.KEYS}
    diff = {k: (R[k], full[k]) for k in odds.KEYS if R[k] != full[k]}
    check(set(R) == set(odds.KEYS) and not diff, msg + (f'（實際, 預期）{diff}' if diff else ''))

def sub(R, msg, **want):
    diff = {k: (R[k], list(v)) for k, v in want.items() if R[k] != list(v)}
    check(not diff, msg + (f'（實際, 預期）{diff}' if diff else ''))

Y, N_ = [1, 1], [0, 1]

def test_ok():
    bars = [START, BRK, (101, 102, 100.9, 101.5), (101.5, 104.1, 101.4, 103), (103, 106.06, 102.9, 105)]
    expect(run(bars), 'ok：隔天二日成立，之後 3%／5% 都到、先過第二天高點', ok=Y, stay=N_, back=N_, e3=Y, e5=Y, c3=Y, c5=Y, okHigh=Y, okE3=Y, okE5=Y, okC3=Y, okC5=Y)
    expect(run(bars[:3]), '資料在第二天結束：只有 ok／stay／back 有結果，3%／5%、第二天高點都還沒出來', ok=Y, stay=N_, back=N_)
    expect(run(bars[:2]), '突破日是最後一根：什麼都不算')
    expect(run(bars[:4]), '只到第 4 根：3% 有結果、5% 還沒', ok=Y, stay=N_, back=N_, e3=Y, c3=Y, okHigh=Y, okE3=Y, okC3=Y)

def test_ok_high_fails():
    bars = [START, BRK, (101, 102, 100.9, 101.5), (100.5, 100.8, 99, 99.5)]
    expect(run(bars), '成立後還沒過第二天高點就收回', ok=Y, stay=N_, back=N_, e3=N_, e5=N_, c3=N_, c5=N_, okHigh=N_, okE3=N_, okE5=N_, okC3=N_, okC5=N_)
    check(att(bars)[0] == [(1, True), (3, False)], '二日成立就算換邊 → 之後收盤跌回下方是反向突破')

def test_stay_back():
    bars = [START, (99.5, 105, 99.4, 100.8), (100.5, 100.7, 100.1, 100.4), (100.2, 100.3, 99.2, 99.5)]
    expect(run(bars), 'stay：均線進場當天就到 3%；收盤進場從隔天起算（突破日的高點不算）', ok=N_, stay=Y, back=N_,
           e3=Y, e5=N_, c3=N_, c5=N_, stayOk=N_, stayBack=Y, stayE3=Y, stayE5=N_, stayC3=N_, stayC5=N_)
    expect(run([START, BRK, BACK]), 'back：隔天就收回；stay* 不計；收回後的結果還沒走完 → 不計', ok=N_, stay=N_, back=Y, e3=N_, e5=N_, c3=N_, c5=N_)

def test_wick():
    expect(run([START, (99, 101.2, 98.9, 99.5)]), '雜訊進場（盤中碰 101、收盤沒站上）只算進 e3／e5；最後一根也算', e3=N_, e5=N_)
    expect(run([START, (99, 104.1, 98.9, 99.5)]), '雜訊進場當天到 3% 沒到 5%', e3=Y, e5=N_)
    expect(run([START, (103, 106.05, 98.9, 99)]), '雜訊進場跳空用開盤價 103：106.05 不到 106.09', e3=N_, e5=N_)
    expect(run([START, (99, 100.99, 98.9, 99.5)]), '沒碰到 101：什麼都沒有')
    check(att([START, (99, 101.2, 98.9, 99.5)]) == ([], [(1, True)]), 'attempts：雜訊進場列在第二個清單')

def test_gap_entry():
    bars = [START, (103, 104.5, 102, 103.5), (103, 106.05, 102.5, 103.2), (103, 106.1, 102.6, 103.3)]
    sub(run(bars[:3]), '跳空進場價 103（3%＝106.09）：104.5、106.05 都不算到，結果未定', e3=[0, 0], stayE3=[0, 0], stay=Y)
    sub(run(bars), '之後高點 106.1 ≥ 106.09 才算', e3=Y, stayE3=Y, e5=[0, 0])

def test_stay_ok_and_window():
    quiet = (100.6, 101.2, 100.2, 100.5); good = (100.6, 102, 100.5, 101.2)
    sub(run([START, BRK, quiet, good]), '站著之後 5 天內補成立', stay=Y, ok=N_, stayOk=Y, stayBack=N_, okHigh=[0, 0], okE3=[0, 0])
    sub(run([START, BRK] + [quiet] * 4 + [good]), '突破後第 5 天（t+5）補成立還算', stayOk=Y)
    late = [START, BRK] + [quiet] * 5 + [good] + [quiet] * 15          # good 在 t+6；u+20＝22，共 23 根
    sub(run(late), '超過範圍不算補成立；20 天沒收回也不算收回', stayOk=N_, stayBack=N_)
    sub(run(late[:22]), '20 天還沒走完 → 不計', stayOk=[0, 0], stayBack=[0, 0])

def test_fail_outcome():
    head = [START, BRK, BACK]; flat = (99.4, 99.6, 99, 99.3)          # 收回日收盤 99.5 → 反轉 ≤95.5、再突破 ≥103.5
    sub(run(head + [(99, 99.2, 95.4, 96)]), '收回後先走 -2ATR＝反轉', failRev=Y, failFlat=N_, failGo=N_)
    sub(run(head + [(99, 103.6, 98.8, 99)]), '收回後先走 +2ATR＝再突破', failGo=Y, failRev=N_, failFlat=N_)
    sub(run(head + [(99, 103.6, 95.4, 99)] + [flat] * 12), '同一天兩邊都到 → 分不出先後，不計', failRev=[0, 0], failFlat=[0, 0], failGo=[0, 0])
    sub(run(head + [flat] * 10), '10 天都沒走到 2ATR＝整理', failFlat=Y, failRev=N_, failGo=N_)
    sub(run(head + [flat] * 9), '只走了 9 天 → 未定', failRev=[0, 0], failFlat=[0, 0], failGo=[0, 0])

    day5 = [START, BRK] + [(100.6, 101.2, 100.2, 100.5)] * 4 + [BACK, (99, 99.2, 95.4, 96)]      # 第 t+5 天收回
    sub(run(day5), '突破後第 5 天收回仍算失敗，結果從收回日起算', failRev=Y, failFlat=N_, failGo=N_)
    day6 = [START, BRK] + [(100.6, 101.2, 100.2, 100.5)] * 5 + [BACK, (99, 99.2, 95.4, 96)]
    sub(run(day6), '超過 5 天才跌回 → 不算收回之後的三分類（那是反向突破）', failRev=[0, 0], failFlat=[0, 0], failGo=[0, 0], retouch=[0, 0])

def test_retouch_hold():
    head = [START, BRK, BACK, (99, 99.5, 98, 99), (98.8, 99, 97, 98)]   # 第 3 根起整根在 99.8 之下＝離開；收回以來最低 97
    q = (99, 99.9, 98.8, 99.2); b6 = (99, 99.3, 96.9, 97.5); b7 = (97.5, 98, 97.2, 97.6)
    sub(run(head + [q, b6, b7, b7]), '回測均線：當天守住、連 3 天守住、續創新低', retouch=Y, hold0=Y, hold3=Y, holdNew=Y)
    sub(run(head + [q, b6, b7]), '第 3 天還沒到 → hold3 不計', retouch=Y, hold0=Y, hold3=[0, 0], holdNew=Y)
    sub(run(head + [q]), '剛碰到：只有當天守住有結果', retouch=Y, hold0=Y, hold3=[0, 0], holdNew=[0, 0])
    sub(run(head + [q, b7, (99, 100.6, 98.9, 100.5), b7]), '回測後第 2 天收盤穿回：當天守住、3 天沒守住、沒續創新低', hold0=Y, hold3=N_, holdNew=N_)
    sub(run(head + [(99, 100.5, 98.8, 100.3), b6, b7, b7]), '回測當天收盤就穿回：三項都是沒守住', hold0=N_, hold3=N_, holdNew=N_)
    sub(run([START, BRK, BACK, (99.6, 100.7, 99.5, 100.5)]), '還沒離開就直接穿回＝又碰到均線（守不守不計）', retouch=Y, hold0=[0, 0], hold3=[0, 0], holdNew=[0, 0])
    away = [START, BRK, BACK] + [(99, 99.5, 98, 99)] * 21               # 離開＝第 3 根，再 20 天到第 23 根
    sub(run(away), '離開後 20 天沒再碰到', retouch=N_, hold0=[0, 0]); sub(run(away[:23]), '20 天還沒走完 → 不計', retouch=[0, 0])
    stuck = [START, BRK] + [BACK] * 21                                   # 收回日＝第 2 根，+20＝22
    sub(run(stuck), '20 天都黏在均線上＝又碰到', retouch=Y, hold0=[0, 0]); sub(run(stuck[:22]), '黏著但 20 天未滿 → 不計', retouch=[0, 0])

def test_attempt_identity():
    again = (100, 101, 99.9, 100.5)
    check(att([START, BRK, BACK])[0] == [(1, True)], '突破失敗收盤回原側：不算反向突破')
    check(att([START, BRK, BACK, again])[0] == [(1, True)], '沒離開 -1.5% 又穿回：同一次')
    check(att([START, BRK, (100, 100.2, 98.6, 98.6), again])[0] == [(1, True)], '收 98.6（仍在雜訊區）也是同一次')
    check(att([START, BRK, (100, 100.2, 98.3, 98.4), again])[0] == [(1, True), (3, True)], '收 98.4（離開雜訊區）→ 新的一次')
    check(att([START, BRK, BACK, (99, 99.2, 98, 98.4), again])[0] == [(1, True), (4, True)], '收回後幾天才離開雜訊區 → 再穿是新的一次')
    hold = (101, 101.2, 100.2, 100.5)
    check(att([START, BRK] + [hold] * 5 + [(100, 100.1, 99, 99.5)])[0] == [(1, True), (7, False)], '突破後再站 5 天＝換邊 → 跌回是向下突破')

def mirror(bars): return [(200 - o, 200 - l, 200 - h, 200 - c) for o, h, l, c in bars]

def test_mirror():
    # 幅度都離 3%／5% 與 101／98.5 很遠，上下不對稱的雜訊區不影響結果
    cases = {'ok 後大漲': [START, (99.5, 102, 99.4, 101), (102, 103, 101.5, 102.5), (103, 112, 102.5, 110)],
             '收回→離開→回測→守住→續創新低': [START, (99.5, 102, 99.4, 101), BACK, (99, 99.5, 97, 98), (99, 99.9, 98, 99), (98, 98.5, 95, 96), (96, 96.5, 95.5, 96), (96, 96.5, 95.5, 96)],
             '雜訊進場': [START, (99, 108, 98.9, 99)]}
    for name, bars in cases.items():
        a, b = run(bars), run(mirror(bars))
        check(a == b and any(v[1] for v in a.values()), f'上下鏡射結果相同：{name}' + ('' if a == b else str({k: (a[k], b[k]) for k in a if a[k] != b[k]})))
        check([[(t, not u) for t, u in x] for x in att(bars)] == [list(x) for x in att(mirror(bars))], f'鏡射後突破方向相反、日期相同：{name}')

def test_window_504():
    wick = (99, 101.2, 98.9, 99.5)
    for at, want in ((6, N_), (5, [0, 0])):
        bars = [START] * 510; bars[at] = wick
        sub(run(bars), f'510 根（起點＝第 6 根）：第 {at} 根的雜訊進場{"算" if want[1] else "不算"}', e3=want, e5=want)
    for at, want in ((6, Y), (5, [0, 0])):
        bars = [START] * 510; bars[at] = BRK; bars[at + 1] = BACK
        sub(run(bars), f'第 {at} 根的突破{"算" if want[1] else "不算"}', back=want)
    check(odds.BARS == 504, 'BARS＝504')

def test_real_ma_and_invariants():
    seen = 0
    for seed in (3, 7, 11, 42):
        df = data.normalize(synth(seed, n=1300))
        for p, kind in ((15, 'SMA'), (40, 'SMA'), (100, 'SMA'), (20, 'EMA')):
            R = odds.line_odds(df, p, kind)
            assert set(R) == set(odds.KEYS) and all(0 <= h <= n for h, n in R.values()), (seed, p, R)
            assert R['ok'][1] == R['stay'][1] == R['back'][1] == R['ok'][0] + R['stay'][0] + R['back'][0], (seed, p, R)
            assert R['failRev'][1] == R['failFlat'][1] == R['failGo'][1] == R['failRev'][0] + R['failFlat'][0] + R['failGo'][0], (seed, p, R)
            seen += R['ok'][1]
    check(seen > 0, f'合成股 4 檔×4 條均線：次數 ≤ 總數、ok+stay+back＝總突破數、失敗三分類互斥完整（共 {seen} 次突破）')
    # 真的 SMA3：收盤 10,10,9（均線 9.67，下方）→ 12（均線 10.33，突破）→ 13 二日成立
    R = odds.line_odds(frame([(10, 10, 10, 10), (10, 10, 10, 10), (9, 9, 9, 9), (10, 12, 10, 12), (12, 13, 12, 13)]), 3)
    sub(R, '用 p 指定的均線（SMA3 手算）', ok=Y, stay=N_, back=N_)

def test_format():
    check(odds.cell(None) == '—' and odds.cell([0, 0]) == '—' and odds.cell([13, 29]) == '45% (13/29)' and odds.cell([0, 4]) == '0% (0/4)', 'cell()')
    d = {'e3': [1, 2], 'e5': [1, 4], 'c3': [1, 2], 'c5': [0, 0], 'okE3': [0, 0], 'okE5': [0, 0], 'ok': [2, 3]}
    check(odds.pair(d, 'ok') == '67% (2/3)' and odds.pair(d, 'e3', 'e5') == '50/25% (2)', 'pair()：單一與併列（次數用 3% 的）')
    check(odds.pair(d, 'okE3', 'okE5') == '—' and odds.pair(None, 'ok') == '—' and odds.pair(d, 'c3', 'c5') == '50% (1/2)', 'pair()：沒資料 —；5% 沒結果時只顯示 3%')
    check({k for _n, a, b, _d in odds.MAIN + odds.MORE for k in (a, b) if k} == set(odds.KEYS), 'MAIN／MORE 用到每一個鍵')

def test_pooled_file():
    j = json.loads((ROOT / 'data' / 'breakout_odds.json').read_text())
    check(set(j['groups']) == {'US', 'TW', 'IDX'} and j['bars'] == 504 and j['asof'] and odds.overall() == j, 'breakout_odds.json：US／TW／IDX、504 根；overall() 讀同一份')
    for g, v in j['groups'].items():
        ok = 0 < v['n'] <= len(v['tickers'])
        for r in ('short', 'long'):   # 兩段選線；舊檔多出的 medium 不要求也不使用
            ok = ok and set(v[r]) == set(odds.KEYS) and all(0 <= h <= n for h, n in v[r].values()) and v[r]['ok'][1] == v[r]['stay'][1] == v[r]['back'][1] == sum(v[r][k][0] for k in ('ok', 'stay', 'back')) > 0
        check(ok, f'{g}：短中期與長期、每個鍵、次數 ≤ 總數（n={v["n"]}）')
    check(odds.overall(str(ROOT / 'data' / 'no_such_file.json')) is None, '沒有檔案 → None')

if __name__ == '__main__':
    test_ok(); test_ok_high_fails(); test_stay_back(); test_wick(); test_gap_entry(); test_stay_ok_and_window(); test_fail_outcome(); test_retouch_hold()
    test_attempt_identity(); test_mirror(); test_window_504(); test_real_ma_and_invariants(); test_format(); test_pooled_file(); print('ALL PASS')
