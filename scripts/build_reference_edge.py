"""產生 data/reference_edge.parquet（美股）與 data/reference_edge_tw.parquet（台股）：SMA11–14、111–114 的基準特徵，格式同 reference_v2。
core/line_rule.py 判斷「高峰」時要看區間外的線，這些線只用來比較，不會被選。
用法：python scripts/build_reference_edge.py --market us|tw [--tickers-file 名單]；不給名單就沿用現有 .json 裡的名單（美股第一次用 core/universe.TICKERS）。
成功不到 80% 不寫檔。"""
import argparse, json, sys, time
from pathlib import Path
import pandas as pd
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from core import data, metrics, score_v2
from core.market import write_reference
from core.universe import TICKERS
PERIODS = [*range(11, 15), *range(111, 115)]

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--market', choices=('us', 'tw'), required=True); ap.add_argument('--tickers-file'); a = ap.parse_args()
    out = ROOT / 'data' / ('reference_edge.parquet' if a.market == 'us' else 'reference_edge_tw.parquet'); meta = out.with_suffix('.json')
    tks = Path(a.tickers_file).read_text().split() if a.tickers_file else json.loads(meta.read_text())['tickers'] if meta.exists() else list(TICKERS) if a.market == 'us' else sys.exit('台股第一次要給 --tickers-file')
    rows, used, days = [], [], []
    for tk in tks:
        try: df = data.fetch_yahoo(tk)
        except Exception as e: print(tk, '失敗', e, flush=True); continue
        time.sleep(.3)
        if len(df) < 900: print(tk, '資料太短，略過', len(df)); continue
        F = score_v2.make_features_v2(metrics.compute_metrics(df, periods=PERIODS)); F.insert(0, 'ticker', tk); rows.append(F); used.append(tk); days.append(str(df.date.iloc[-1].date()))
    if len(used) < .8 * len(tks): sys.exit(f'成功的股票只有 {len(used)}／{len(tks)} 檔，不寫檔')
    R = pd.concat(rows, ignore_index=True); write_reference(out, R, earliest=min(days), latest=max(days))
    meta.write_text(json.dumps(dict(asof=max(days), tickers=tks, n=len(R), version='edge', market=a.market), ensure_ascii=False)); print('寫入', out, R.shape, len(used))

if __name__ == '__main__': main()
