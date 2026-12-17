"""市場設定：代號→市場、來回交易成本、基準檔路徑（只放設定，不含計算）
COSTS＝每筆「來回」成本（比例）。台股 0.585%＝牌告手續費 0.1425%×2（買賣各一次）＋賣出證交稅 0.3%，不含券商折扣（保守）；美股沿用 0.1%（舊行為）。
成本只影響回測的交易報酬（events／backtest／select 的反手報酬）；metrics／分數／基準檔與成本無關。"""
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
TW_INDICES = frozenset({'^TWII'})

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
    return '美股'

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

def pick_pool(market, root=ROOT):
    """市場 → (sma 基準池, sma 路徑, v2 路徑, v2 基準池)。台股且 reference_tw.parquet 存在 → 'TW'，否則退回美股檔（同過去）；
    v2 與 sma 各自獨立判斷：台股 v2 檔不存在就用美股 v2（第四項＝v2 實際用的池）"""
    us, tw = ref_files('US', root), ref_files('TW', root)
    pool = 'TW' if market == 'TW' and tw['sma'].exists() else 'US'
    v2_pool = 'TW' if market == 'TW' and tw['v2'].exists() else 'US'
    return pool, (tw if pool == 'TW' else us)['sma'], (tw if v2_pool == 'TW' else us)['v2'], v2_pool
