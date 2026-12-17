"""Offline witness for the 2026-12-02 Taipei 11:58 reference run."""
import datetime as dt
import io
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
from core import data

DAY = '2026-12-02'
BEFORE = dt.datetime.fromisoformat('2026-12-02T11:58:00+08:00')
AFTER = dt.datetime.fromisoformat('2026-12-02T15:05:00+08:00')

def ts(value):
    return int(dt.datetime.fromisoformat(value).timestamp())

def chart(quote_time):
    present = [100.0, 900.0]
    return {
        "meta": {"gmtoffset": 28800, "exchangeTimezoneName": "Asia/Taipei",
                 "regularMarketTime": ts(quote_time), "currentTradingPeriod": {"regular": {
                     "start": ts("2026-12-02T09:00:00+08:00"), "end": ts("2026-12-02T13:30:00+08:00")}}},
        "timestamp":[ts("2026-12-01T09:00:00+08:00"),ts("2026-12-02T09:00:00+08:00")],
        "indicators":{"quote":[{k:present for k in ("open","high","low","close","volume")}],
                      "adjclose":[{"adjclose":[97.0,900.0]}]},
    }

def test_morning_and_settled():
    morning = chart('2026-12-02T11:57:00+08:00')
    morning['indicators']['adjclose'][0]['adjclose'][-1] = None
    assert len(data.parse_chart(morning)) == 2  # old default fixture path
    safe = data.parse_chart(data.completed_chart(morning, "2330.TW", BEFORE))
    assert safe.time.tolist() == ["2026-12-01"]
    assert safe.close.tolist() == [97.0] and safe.attrs["adjusted"], "partial bar cannot disable historical dividend adjustments"
    close = chart('2026-12-02T13:30:00+08:00')
    assert data.parse_chart(data.completed_chart(close, "2330.TW", AFTER)).time.tolist() == ["2026-12-01",DAY]
    assert data.parse_chart(data.completed_chart(morning, "2330.TW", AFTER)).time.tolist() == ["2026-12-01"]
    close["meta"]["exchangeTimezoneName"] = "America/New_York"
    assert data.parse_chart(data.completed_chart(close, "2330.TW", AFTER)).time.tolist() == ["2026-12-01"]

def test_both_builders_use_verified_cache_without_fetch_or_partial_tail():
    from build_reference import main as normal
    from build_reference_v2 import main as v2
    assert normal is not v2
    with TemporaryDirectory() as folder:
        legacy = Path(folder) / '2330.TW.csv'
        route = lambda payload: io.BytesIO(json.dumps({"chart":{"result":[payload]}}).encode())
        with patch.object(data.urllib.request,"urlopen",return_value=route(chart('2026-12-02T13:30:00+08:00'))) as fetch:
            # Even a packet carrying "future" timestamp relative to this build cannot add today's bar.
            fresh, requested = data.reference_bars(legacy,"2330.TW",DAY,BEFORE)
            assert fresh.time.tolist() == ["2026-12-01"] and requested
            shared, requested = data.reference_bars(legacy,"2330.TW",None,BEFORE)
            assert shared.time.tolist() == ["2026-12-01"] and not requested
            assert fetch.call_count == 1
        proven = legacy.with_suffix(".completed.csv")
        assert DAY not in proven.read_text()
        legacy = Path(folder) / '6488.TWO.csv'
        complete = data.parse_chart(chart('2026-12-02T13:30:00+08:00'))
        complete.drop(columns="date").to_csv(legacy,index=False)
        loaded, requested = data.reference_bars(legacy,"6488.TWO",None,AFTER)
        assert loaded.time.tolist() == ["2026-12-01"] and not requested
    for path in ('scripts/build_reference.py','scripts/build_reference_v2.py'):
        assert 'data.reference_bars(f, tk, a.asof, build_at)' in (ROOT/path).read_text()

if __name__ == '__main__':
    test_morning_and_settled()
    test_both_builders_use_verified_cache_without_fetch_or_partial_tail()
    print('PASS both reference paths: interim Taiwan sample skipped; upstream close and legacy cache handled')
