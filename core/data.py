"""抓資料（fetch_v 改成回傳 DataFrame）、load、wilder_atr"""
import datetime as dt
import json, re, urllib.request
from urllib.parse import quote, urlencode
from pathlib import Path
from zoneinfo import ZoneInfo
import numpy as np, pandas as pd

_TICKER = re.compile(r"[A-Z0-9^][A-Z0-9.\-]{0,31}", re.ASCII)


def normalize_ticker(value):
    """One allowlist for text input, deep links and Yahoo's symbol path."""
    if not isinstance(value, str) or not value.strip().isascii():
        return None
    ticker = value.strip().upper()
    return ticker if _TICKER.fullmatch(ticker) else None


def fetch_yahoo(tk, rng="5y", adjust=True, *, completed_at=None):
    """抓 Yahoo 日線。adjust=True（預設）→ 用 adjclose/close 還原股利（價格已含拆股還原，這裡補除息），volume 不動；
    adjclose 缺漏／長度不符／壞值 → 不還原照常回傳。結果記在 df.attrs['adjusted']。adjust=False → 與舊版逐位元組相同（凍結證據腳本用）"""
    tk = normalize_ticker(tk)
    if tk is None:
        raise ValueError("Invalid ticker symbol")
    params = {"range": rng, "interval": "1d"}
    if adjust:
        params["events"] = "div,splits"
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(tk, safe='')}?{urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as response:
        res = json.load(response)["chart"]["result"][0]
    return parse_chart(completed_chart(res, tk, completed_at) if completed_at is not None else res, adjust)

def reference_timezone(ticker):
    from core.market import market_of
    return ZoneInfo("Asia/Taipei" if market_of(ticker) == "TW" else "America/New_York")


def completed_chart(res, ticker, now):
    """Trim an incomplete tail before it can affect prices, adjustments or cache."""
    if now.tzinfo is None:
        raise ValueError("Reference cutoff must be timezone-aware")
    zone = reference_timezone(ticker)
    local = now.astimezone(zone)
    today = local.date()
    cutoff = today - dt.timedelta(days=1)
    meta = res["meta"]
    try:
        period = meta["currentTradingPeriod"]["regular"]
        end = dt.datetime.fromtimestamp(period["end"], zone)
        start = dt.datetime.fromtimestamp(period["start"], zone)
        quote_time = dt.datetime.fromtimestamp(meta["regularMarketTime"], zone)
        if (
            meta.get("exchangeTimezoneName") == zone.key
            and today.weekday() < 5
            and start.date() == end.date() == quote_time.date() == today
            and dt.timedelta(hours=3) <= end - start <= dt.timedelta(hours=8)
            and local >= end + dt.timedelta(minutes=5)
            and end - dt.timedelta(minutes=1) <= quote_time <= local
        ):
            cutoff = today
    except (KeyError, ValueError, TypeError, OverflowError, OSError):
        pass
    timestamps = res["timestamp"]
    keep = [i for i, stamp in enumerate(timestamps)
            if dt.datetime.fromtimestamp(stamp, zone).date() <= cutoff]
    indicators = {
        key: [{field: [values[i] for i in keep]
               if isinstance(values, list) and len(values) == len(timestamps) else values
               for field, values in record.items()} for record in records]
        if key in {"quote", "adjclose"} and isinstance(records, list)
        and all(isinstance(record, dict) for record in records) else records
        for key, records in res["indicators"].items()
    }
    return {**res, "timestamp": [timestamps[i] for i in keep], "indicators": indicators}


def reference_bars(path, ticker, asof, now):
    """Only the completed-reference cache may carry this session's rows."""
    path = Path(path)
    completed = path.with_suffix(".completed.csv")
    today = now.astimezone(reference_timezone(ticker)).date()
    if completed.is_file():
        cutoff = min(today, dt.date.fromisoformat(asof)) if asof else today
        return load(completed, cutoff), False
    if path.is_file():
        # Old caches don't say whether their current-day bar was complete.
        cutoff = today - dt.timedelta(days=1)
        if asof:
            cutoff = min(cutoff, dt.date.fromisoformat(asof))
        return load(path, cutoff), False
    frame = fetch_yahoo(ticker, completed_at=now)
    # This is a disposable, distinct cache, not the reference data output.
    frame.drop(columns="date").to_csv(completed, index=False)
    return normalize(frame, asof), True


def parse_chart(res, adjust=True):
    """chart result（dict）→ DataFrame；不做網路。分開寫是為了能用合成 payload 測試"""
    q, off = res["indicators"]["quote"][0], res["meta"].get("gmtoffset", 0)
    df = pd.DataFrame({"time": [pd.to_datetime(t + off, unit="s").strftime("%Y-%m-%d") for t in res["timestamp"]],
                       "open": q["open"], "high": q["high"], "low": q["low"], "close": q["close"], "volume": q["volume"]})
    f = div_factor(res, df["close"]) if adjust else None
    if f is not None:
        for c in ("open", "high", "low", "close"): df[c] = pd.to_numeric(df[c], errors="coerce") * f
    df.attrs["adjusted"] = f is not None
    return normalize(df)

def div_factor(res, close):
    """每根 factor = adjclose / close（numpy 陣列）；任何異常回傳 None（＝不還原）。
    close 為空值的那根（normalize 會丟掉）factor 用 1.0；其餘 close／adjclose 必須是有限正數，否則整條序列視為無法還原"""
    try:
        a = res["indicators"]["adjclose"][0]["adjclose"]
        if not isinstance(a, list) or len(a) != len(close) or len(res["timestamp"]) != len(close): return None
        c = pd.to_numeric(pd.Series(list(close), dtype=object), errors="coerce").to_numpy(float)
        a = pd.to_numeric(pd.Series(a, dtype=object), errors="coerce").to_numpy(float)
        f = np.ones(len(c)); ok = ~np.isnan(c)
        if not (np.isfinite(c[ok]).all() and (c[ok] > 0).all() and np.isfinite(a[ok]).all() and (a[ok] > 0).all()): return None
        f[ok] = a[ok] / c[ok]; return f
    except Exception: return None

def normalize(df, asof=None):
    """欄位 time,open,high,low,close,volume → 多一欄 date，排序、去重、去空值；asof 之後的資料截掉"""
    attrs = dict(df.attrs); df = df.copy(); df.columns = [str(c).strip().lower() for c in df.columns]
    if "time" not in df.columns and "date" in df.columns: df = df.rename(columns={"date": "time"})
    df["volume"] = df["volume"].fillna(0) if "volume" in df.columns else 0
    df = df.dropna(subset=["open", "high", "low", "close"])
    df["date"] = pd.to_datetime(df["time"])
    df = df.drop_duplicates("date", keep="last").sort_values("date")
    if asof is not None: df = df[df.date <= pd.Timestamp(asof)]
    df = df[["time", "open", "high", "low", "close", "volume", "date"]].reset_index(drop=True); df.attrs.update(attrs)   # attrs（如 adjusted）要保留
    return df

def load(path, asof=None):
    return normalize(pd.read_csv(path), asof)

def wilder_atr(df, n=14):
    pc = df["close"].shift()
    tr = pd.concat([df.high - df.low, (df.high - pc).abs(), (df.low - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean().to_numpy()
