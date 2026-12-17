"""Partial watch runs never prune or leave a truncated index; all fake data."""
import contextlib
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import build_recommendations as br


def recommendation():
    return {"asof":"2026-12-01","ranges":[{"key":"short","final":20}]}


def test_partial():
    class Pool:
        def __init__(self, *args, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def map(self, function, rows, chunksize):
            assert list(rows) == ['AAPL']
            return [('AAPL',recommendation(),None,None)]

    with TemporaryDirectory() as d:
        out=Path(d)
        ok=out/'MSFT.json'
        ok.write_text(json.dumps(recommendation()))
        corrupted=out/'NVDA.json'
        corrupted.write_text('{')
        shape=out/'AMD.json'
        shape.write_text('{"ranges":[],"asof":"2026-11-30"}')
        log=io.StringIO()
        with patch.object(br,'ProcessPoolExecutor',Pool), contextlib.redirect_stdout(log):
            br.main(['--tickers','AAPL','MSFT','NVDA','--limit','1','--out',d,'--workers','1'])
        indexed=json.loads((out/'index.json').read_text())
        assert [row['ticker'] for row in indexed['symbols']] == ['AAPL','MSFT']
        assert [row['fresh'] for row in indexed['symbols']] == [True,False]
        assert indexed['failed'] == [], 'existing files must not inflate this run failure count'
        assert all(f'{ticker} 舊檔未納入索引' in log.getvalue() for ticker in ('AMD','NVDA'))
        assert indexed['requested'] == 1 and indexed['updated'] == 1
        assert corrupted.read_text() == '{' and shape.exists() and ok.exists()

if __name__=='__main__':
    test_partial()
    print('PASS --limit keeps existing valid recs and index despite malformed old rows')
