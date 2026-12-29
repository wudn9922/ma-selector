"""指數／商品／加密貨幣：代號解析（data.resolve_ticker）、分類與成本說明（core/market.py）、Atlas 讀檔與 Yahoo 備援。
urlopen 全部換成假的，不連網。用法：python tests/test_instruments.py"""
import io, json, sys, urllib.request
from pathlib import Path
import pandas as pd
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from core import data, market

def check(cond, msg): print(('PASS ' if cond else 'FAIL ') + msg); assert cond, msg
def no_network(*a, **k): raise AssertionError('測試不可連網')
urllib.request.urlopen = no_network
RAW = 'https://raw.githubusercontent.com/wudn9922/my-stock-screener/'

class patched:
    def __init__(self, obj, name, value): self.a = (obj, name, value)
    def __enter__(self): obj, name, value = self.a; self.old = getattr(obj, name); setattr(obj, name, value)
    def __exit__(self, *e): setattr(self.a[0], self.a[1], self.old)

def server(files, seen):
    """假的 urlopen：files＝{ATLAS_RAW 之後的路徑: 文字}"""
    def fake(req, timeout=None):
        url = req.full_url; seen.append((url, req.get_header('User-agent'), timeout))
        assert url.startswith(RAW), url
        return io.BytesIO(files[url[len(RAW):]].encode())      # 沒準備的路徑 → KeyError
    return patched(urllib.request, 'urlopen', fake)

def rows(dates, volume=''):
    return 'date,open,high,low,close,volume\n' + ''.join(f'{d:%Y-%m-%d},{i + 10},{i + 12},{i + 9},{i + 11},{volume}\n' for i, d in enumerate(dates))

def raises(fn, exc):
    try: fn()
    except exc: return True
    return False

def test_resolve():
    for text, want in (('黃金', 'GC=F'), ('金價', 'GC=F'), ('石油', 'CL=F'), ('原油', 'CL=F'), ('WTI', 'CL=F'), ('日經225', '^N225'), ('日經 225', '^N225'), (' 道瓊 ', '^DJI'),
                       ('加權指數', '^TWII'), ('櫃買指數', '^TWOII'), ('費半', '^SOX'), ('上證', '000001.SS'), ('比特幣', 'BTC-USD'), ('S&P500', '^GSPC'),
                       ('aapl', 'AAPL'), (' 2330.tw ', '2330.TW'), ('BRK-B', 'BRK-B'), ('gc=f', 'GC=F'), ('GC=F', 'GC=F'), ('^twii', '^TWII')):
        check(data.resolve_ticker(text) == want, f'resolve_ticker({text!r}) → {want}（{data.resolve_ticker(text)}）')
    for bad in ('../x', 'A B', '', '   ', None, 123, '不是代號', '=F', '<script>', 'A/B', 'A' * 33):
        check(data.resolve_ticker(bad) is None, f'resolve_ticker 拒絕 {bad!r}')
    check(data.normalize_ticker('黃金') is None and data.normalize_ticker('GC=F') == 'GC=F', 'normalize_ticker 只收代號（接受 =），中文名稱只在網頁解析')
    check(all(data.resolve_ticker(n) == s and data.resolve_ticker(s) == s and all(data.resolve_ticker(a) == s for a in al) for s, (n, _k, al) in market.INSTRUMENTS.items()), '選單裡每個代號、名稱、別名都解析到自己')

def test_kind_group_cost():
    for tk, kind, group in (('AAPL', '股票', 'US'), ('2330.TW', '股票', 'TW'), ('6274.TWO', '股票', 'TW'), ('BRK-B', '股票', 'US'), ('0050.TW', '股票', 'TW'),
                            ('^TWII', '指數', 'IDX'), ('^TWOII', '指數', 'IDX'), ('000001.SS', '指數', 'IDX'), ('^ABC', '指數', 'IDX'), ('GC=F', '商品', 'IDX'), ('ZW=F', '商品', 'IDX'),
                            ('BTC-USD', '加密貨幣', 'IDX'), ('sol-usd', '加密貨幣', 'IDX')):
        check(market.kind_of(tk) == kind and market.odds_group(tk) == group, f'{tk}：kind_of {market.kind_of(tk)}、odds_group {market.odds_group(tk)}')
    check(market.cost_note('^TWII') == market.cost_note('^TWOII') == '台灣指數：不可直接交易；以台股標準成本模擬' and market.cost_of('^TWOII') == 0.00585 and market.market_of('^TWOII') == 'TW', '台灣指數（含櫃買）：台股成本')
    for tk, kind in (('^DJI', '指數'), ('GC=F', '商品'), ('BTC-USD', '加密貨幣')):
        check(market.cost_note(tk) == f'{kind}：以 0.1% 模擬，不是實際交易成本' and market.cost_of(tk) == 0.001, f'{tk}：{market.cost_note(tk)}')
    check(market.cost_note('AAPL') == '美股', '美股說明不變')
    check(set(market.ATLAS_INDEX) | set(market.ATLAS_ASSET) <= set(market.INSTRUMENTS) and not set(market.ATLAS_INDEX) & set(market.ATLAS_ASSET), 'Atlas 清單都在選單內、兩類不重疊')

def test_atlas_index():
    # 7 個年度檔（2020–2026），只該抓最後 6 個；再裁到最後一根往回 5 年
    years = list(range(2020, 2027)); seen = []
    files = {'kline-archive/index/tw/%255ETWII.json': json.dumps(dict(years=[str(y) for y in (2026, 2020, 2022, 2021, 2023, 2025, 2024)]))}
    for y in years[1:]:
        ds = [pd.Timestamp(y, 1, 5), pd.Timestamp(y, 6, 30), pd.Timestamp(y, 12, 20)]
        files[f'kline-archive/tw/%5ETWII/{y}.csv'] = rows(ds)
    with server(files, seen): df = data.fetch_atlas('^TWII')
    check([u for u, _a, _t in seen] == [RAW + 'kline-archive/index/tw/%255ETWII.json'] + [RAW + f'kline-archive/tw/%5ETWII/{y}.csv' for y in years[1:]], 'URL：雙重編碼的索引檔名、只抓最後 6 個年度')
    check(all(a == 'ma-selector' and t == 30 for _u, a, t in seen), '通用 User-Agent、timeout 30 秒')
    check(df.date.iloc[0] == pd.Timestamp(2021, 12, 20) and df.date.iloc[-1] == pd.Timestamp(2026, 12, 20) and len(df) == 16, f'裁到 5 年（含起點那天）：{df.date.iloc[0].date()}～{df.date.iloc[-1].date()}，{len(df)} 根')
    check(list(df.columns) == ['time', 'open', 'high', 'low', 'close', 'volume', 'date'] and (df.volume == 0).all(), '欄位同 normalize；空白成交量 → 0')
    check(df.attrs == {'adjusted': False, 'source': 'Atlas'} and list(df.index) == list(range(16)), 'attrs：未還原、來源 Atlas')
    seen = []
    with server({'kline-archive/index/global/%255EN225.json': '{"years":[2026]}', 'kline-archive/global/%5EN225/2026.csv': rows([pd.Timestamp(2026, 1, 5)], '7')}, seen):
        df = data.fetch_atlas('^N225')
    check(len(df) == 1 and df.volume.iloc[0] == 7, '國際指數走 global 資料夾')

def test_atlas_asset():
    bars = [['2019-01-02', 1, 2, 0.5, 1.5, 3], ['2021-12-28', 2, 3, 1, 2.5, None], ['2026-12-28', 3, 4, 2, 3.5, 5]]; seen = []
    with server({'generated/docs/report/research/candles/gold.json': json.dumps(dict(bars=bars))}, seen): df = data.fetch_atlas('GC=F')
    check([u for u, _a, _t in seen] == [RAW + 'generated/docs/report/research/candles/gold.json'], '商品：generated 分支一個 JSON')
    check(df.time.tolist() == ['2021-12-28', '2026-12-28'] and df.close.tolist() == [2.5, 3.5] and df.volume.tolist() == [0, 5] and df.attrs['source'] == 'Atlas', '5 年裁切、空成交量 → 0')

def test_unlisted():
    for tk in ('AAPL', '^NDX', 'ETH-USD', '../x'):
        check(raises(lambda: data.fetch_atlas(tk), ValueError), f'fetch_atlas 拒絕沒列出的 {tk!r}（不發任何請求）')

def frame(n, source=None):
    df = pd.DataFrame({'time': pd.date_range('2020-01-01', periods=n).strftime('%Y-%m-%d'), 'open': 1.0, 'high': 2.0, 'low': .5, 'close': 1.5, 'volume': 1.0})
    df = data.normalize(df)
    if source: df.attrs.update(adjusted=False, source=source)
    return df

def test_fetch_fallback():
    calls = []
    def yahoo(tk, *a, **k): calls.append(tk); df = frame(1000); df.attrs['adjusted'] = True; return df
    def boom(tk, *a, **k): calls.append('atlas'); raise OSError('down')
    with patched(data, 'fetch_yahoo', yahoo):
        with patched(data, 'fetch_atlas', boom):
            df = data.fetch('GC=F'); check(calls == ['atlas', 'GC=F'] and df.attrs['source'] == 'Yahoo', 'Atlas 失敗 → Yahoo')
            for tk in ('AAPL', '2330.TW', '0050.TW', '^NDX', 'ETH-USD'):
                calls.clear(); df = data.fetch(tk); check(calls == [tk] and df.attrs['source'] == 'Yahoo' and df.attrs['adjusted'] is True, f'{tk}：直接 Yahoo，不碰 Atlas')
        for n, source in ((899, 'Yahoo'), (900, 'Atlas')):
            for tk in ('000001.SS', 'GC=F'):
                calls.clear()
                with patched(data, 'fetch_atlas', lambda t, *a, **k: frame(n, 'Atlas')): df = data.fetch(tk)
                check(df.attrs['source'] == source and calls == ([tk] if source == 'Yahoo' else []) and len(df) == (1000 if source == 'Yahoo' else 900), f'{tk}：Atlas {n} 根 → 用 {source}')
    # urlopen 層失敗（真的 fetch_atlas）也要退回 Yahoo
    calls.clear()
    with patched(data, 'fetch_yahoo', yahoo), server({}, []): df = data.fetch('^TWII')
    check(calls == ['^TWII'] and df.attrs['source'] == 'Yahoo', 'Atlas 讀不到檔案 → Yahoo')

if __name__ == '__main__':
    test_resolve(); test_kind_group_cost(); test_atlas_index(); test_atlas_asset(); test_unlisted(); test_fetch_fallback(); print('ALL PASS')
