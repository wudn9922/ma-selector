"""市場設定：代號→市場、來回交易成本、基準檔路徑（只放設定，不含計算）
COSTS＝每筆「來回」成本（比例）。台股 0.585%＝牌告手續費 0.1425%×2（買賣各一次）＋賣出證交稅 0.3%，不含券商折扣（保守）；美股沿用 0.1%（舊行為）。
成本只影響回測的交易報酬（events／backtest／select 的反手報酬）；metrics／分數／基準檔與成本無關。"""
import re
from datetime import date
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
COSTS = {'TW': 0.00585, 'US': 0.001}
MARKETS = tuple(COSTS)

# TWSE Domestic Equity ETF register; exact eligibility, not a numeric-prefix rule.
# https://www.twse.com.tw/en/products/securities/etf/products/domestic.html
# Unknown products keep the conservative standard Taiwan estimate; bond ETFs
# may have a separate exemption and must not inherit the equity ETF rule.
TW_EQUITY_ETFS = frozenset({
    '0050.TW', '0051.TW', '0052.TW', '0053.TW', '0055.TW', '0056.TW',
    '0057.TW', '006203.TW', '006208.TW', '00915.TW',
})
TW_EQUITY_ETF_COST = 0.00385  # Two 0.1425% fees and 0.1% sell-side tax
TW_INDICES = frozenset({'^TWII', '^TWOII'})

# 網頁「常用指數／商品」選單：代號 → (名稱, 類別, 可直接輸入的別名)。櫃買指數只有 Atlas 有；鉑金、鈀金、匯率的日K大多沒有高低價，不列入。
INSTRUMENTS = {
    '^TWII': ('台灣加權', '指數', ('加權指數', '台灣加權指數', '加權')), '^TWOII': ('台灣櫃買', '指數', ('櫃買指數', '櫃買', '上櫃指數')), '^DJI': ('道瓊', '指數', ('道瓊工業', '道瓊指數')), '^GSPC': ('標普500', '指數', ('S&P500', '標普')),
    '^IXIC': ('那斯達克', '指數', ('納斯達克',)), '^NDX': ('那斯達克100', '指數', ('納斯達克100',)), '^SOX': ('費城半導體', '指數', ('費半',)), '^RUT': ('羅素2000', '指數', ('羅素',)),
    '^N225': ('日經225', '指數', ('日經',)), '^KS11': ('韓國綜合', '指數', ('韓股', 'KOSPI')), '^HSI': ('香港恆生', '指數', ('恆生', '恆生指數')), '000001.SS': ('上證綜合', '指數', ('上證', '上證指數')),
    '^GDAXI': ('德國DAX', '指數', ('德國',)), '^FTSE': ('英國富時100', '指數', ('英國',)), '^FCHI': ('法國CAC40', '指數', ('法國',)),
    'GC=F': ('黃金', '商品', ('金價',)), 'SI=F': ('白銀', '商品', ('銀價',)), 'HG=F': ('銅', '商品', ('銅價',)), 'CL=F': ('西德州原油', '商品', ('石油', '原油', '油價', 'WTI')), 'BZ=F': ('布蘭特原油', '商品', ('布蘭特',)), 'NG=F': ('天然氣', '商品', ()),
    'BTC-USD': ('比特幣', '加密貨幣', ()), 'ETH-USD': ('以太幣', '加密貨幣', ()),
}

# Atlas（my-stock-screener）的公開日K：指數在 kline-archive 分支（每年一個 CSV），商品與比特幣在 generated 分支（一個 JSON）。沒列的只用 Yahoo。
ATLAS_RAW = 'https://raw.githubusercontent.com/wudn9922/my-stock-screener/'
ATLAS_INDEX = {'^TWII': 'tw', '^TWOII': 'tw', '^DJI': 'us', '^GSPC': 'us', '^IXIC': 'us', '^SOX': 'us', '^RUT': 'us',
               '^N225': 'global', '^KS11': 'global', '^HSI': 'global', '000001.SS': 'global', '^GDAXI': 'global', '^FTSE': 'global', '^FCHI': 'global'}
ATLAS_ASSET = {'GC=F': 'gold', 'SI=F': 'silver', 'HG=F': 'copper', 'CL=F': 'wti', 'BZ=F': 'brent', 'NG=F': 'gas', 'BTC-USD': 'btcusdt'}

def kind_of(ticker):
    """'股票'（含 ETF 與不認得的代號）、'指數'、'商品' 或 '加密貨幣'"""
    t = str(ticker).strip().upper()
    if t in INSTRUMENTS: return INSTRUMENTS[t][1]
    return '指數' if t.startswith('^') else '商品' if t.endswith('=F') else '加密貨幣' if re.fullmatch(r'[A-Z0-9]+-USD', t) else '股票'

def odds_group(ticker): return market_of(ticker) if kind_of(ticker) == '股票' else 'IDX'   # data/breakout_odds.json 的組別

def market_of(ticker):
    """代號 → 'TW'（後綴 .TW／.TWO 或已知台灣指數）或 'US'（其餘）。"""
    t = str(ticker).strip().upper()
    return 'TW' if t in TW_INDICES or t.endswith(('.TW', '.TWO')) else 'US'

def cost_of(ticker):
    t = str(ticker).strip().upper()
    return TW_EQUITY_ETF_COST if t in TW_EQUITY_ETFS else COSTS[market_of(t)]

def cost_note(ticker):
    t = str(ticker).strip().upper()
    if t in TW_INDICES:
        return '台灣指數：不可直接交易；以台股標準成本模擬'
    if t in TW_EQUITY_ETFS:
        return '台灣股票 ETF：牌告手續費 0.1425%×2＋賣出證交稅 0.1%，不含券商折扣'
    if market_of(t) == 'TW':
        return '台股：牌告手續費 0.1425%×2＋賣出證交稅 0.3%，不含券商折扣'
    k = kind_of(t)
    return '美股' if k == '股票' else f'{k}：以 0.1% 模擬，不是實際交易成本'

# Explicit footer keys avoid relying on pandas-version-specific attrs round trips.
_ASOF_MIN = b'ma-selector.asof-min'
_ASOF_MAX = b'ma-selector.asof-max'


def write_reference(path, frame, earliest, latest):
    """Write the same feature columns, plus reference-date bounds in the footer."""
    from pyarrow import Table
    from pyarrow.parquet import write_table
    table = Table.from_pandas(frame, preserve_index=False)
    metadata = (table.schema.metadata or {}) | {
        _ASOF_MIN: earliest.encode('ascii'), _ASOF_MAX: latest.encode('ascii'),
    }
    write_table(table.replace_schema_metadata(metadata), path)


def read_reference_metadata(path, legacy):
    """Only expose bounds if the footer and the unchanged JSON sidecar agree."""
    from pyarrow.parquet import read_schema
    metadata = read_schema(path).metadata or {}
    try:
        earliest = date.fromisoformat(metadata[_ASOF_MIN].decode('ascii'))
        latest = date.fromisoformat(metadata[_ASOF_MAX].decode('ascii'))
    except (KeyError, ValueError):
        return legacy
    if earliest <= latest and latest.isoformat() == legacy.get('asof'):
        return {**legacy, 'asofMin': earliest.isoformat()}
    return legacy


def reference_coverage_label(meta):
    """Never present the newest ticker's date as the entire pool's date."""
    meta = meta or {}
    earliest, latest = meta.get('asofMin'), meta.get('asof')
    if not latest:
        return '未記錄資料日'
    if not earliest:
        return f'最新資料日 {latest}（最早日期未記錄）'
    if earliest == latest:
        return f'資料日 {latest}'
    return f'個股資料日 {earliest} 至 {latest}'


def ref_files(market, root=ROOT):
    """市場 → 該市場基準檔路徑 dict(sma, v2)（不檢查是否存在；json 為同名 .json）"""
    d = Path(root) / 'data'; sfx = '' if market == 'US' else '_tw'
    return dict(sma=d / f'reference{sfx}.parquet', v2=d / f'reference{sfx}_v2.parquet')

def line_ref(market, root=ROOT):
    """core/line_rule.py 的基準 → (池, v2 路徑, 區間外 edge 路徑)；台股兩個檔都在才用台股池，否則退回美股"""
    d = Path(root) / 'data'; tw = d / 'reference_tw_v2.parquet', d / 'reference_edge_tw.parquet'
    return ('TW', *tw) if market == 'TW' and all(f.exists() for f in tw) else ('US', d / 'reference_v2.parquet', d / 'reference_edge.parquet')

def pick_pool(market, root=ROOT):
    """市場 → (sma 基準池, sma 路徑, v2 路徑, v2 基準池)。台股且 reference_tw.parquet 存在 → 'TW'，否則退回美股檔（同過去）；
    v2 與 sma 各自獨立判斷：台股 v2 檔不存在就用美股 v2（第四項＝v2 實際用的池）"""
    us, tw = ref_files('US', root), ref_files('TW', root)
    pool = 'TW' if market == 'TW' and tw['sma'].exists() else 'US'
    v2_pool = 'TW' if market == 'TW' and tw['v2'].exists() else 'US'
    return pool, (tw if pool == 'TW' else us)['sma'], (tw if v2_pool == 'TW' else us)['v2'], v2_pool
