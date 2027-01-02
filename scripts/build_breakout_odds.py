"""產生 data/breakout_odds.json：「突破後機率」表格的全體對照數字（只顯示，不影響選線）。
每檔用正式選線的短中期、長期均線，近 2 年的突破合計。三組：US 美股、TW 台股（大中小型各 1/3 的抽樣）、IDX 指數與商品。
用法：python scripts/build_breakout_odds.py [--lists lists.json]；不給 --lists 就沿用現有檔案裡的名單重算。成功不到 80% 不寫檔。"""
import argparse, datetime as dt, json, sys, time
from multiprocessing import Pool
from pathlib import Path
import pandas as pd
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from core import data, line_rule, market, odds
OUT = ROOT / 'data' / 'breakout_odds.json'

def one(job):
    g, tk, now = job
    for k in range(3):
        try:
            df = data.fetch_yahoo(tk, completed_at=now); break
        except Exception as e: err = e; time.sleep(2 * (k + 1))
    else: print(tk, '失敗', err, flush=True); return g, tk, None, None
    if len(df) < 900: print(tk, '資料太短', len(df), flush=True); return g, tk, None, None
    try:
        ref = line_rule.full_ref(*(pd.read_parquet(f) for f in market.line_ref(market.market_of(tk), ROOT)[1:])); r = line_rule.select(df, ref, cost=market.cost_of(tk))
    except Exception as e: print(tk, '失敗', e, flush=True); return g, tk, None, None
    return g, tk, str(df.date.iloc[-1].date()), {k: odds.line_odds(df, r[nm]['final']) for nm, k in (('短中期', 'short'), ('長期', 'long'))}

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--lists'); ap.add_argument('--workers', type=int, default=2); a = ap.parse_args()
    lists = json.loads(Path(a.lists).read_text()) if a.lists else {g: v['tickers'] for g, v in json.loads(OUT.read_text())['groups'].items()}
    now = dt.datetime.now(dt.timezone.utc)
    with Pool(a.workers) as p: res = p.map(one, [(g, t, now) for g, L in lists.items() for t in L], chunksize=4)
    out = dict(asof=max(r[2] for r in res if r[2]), bars=odds.BARS, groups={})
    for g, L in lists.items():
        ok = [r for r in res if r[0] == g and r[3]]
        if len(ok) < .8 * len(L): sys.exit(f'{g} 成功 {len(ok)}/{len(L)}，不寫檔')
        out['groups'][g] = dict(n=len(ok), tickers=L, **{rng: {k: [sum(r[3][rng][k][i] for r in ok) for i in (0, 1)] for k in odds.KEYS} for rng in ('short', 'long')})
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')) + '\n'); print('寫入', OUT, {g: v['n'] for g, v in out['groups'].items()})

if __name__ == '__main__': main()
