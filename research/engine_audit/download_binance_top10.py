#!/usr/bin/env python3
"""Select current top-10 Binance USD-M USDT perpetuals and download verified Binance Vision 5m data.

Primary universe: top 10 active USDT perpetuals by trailing 30 completed daily quote volume.
Fallback: Binance's official Top Volume table (24h) when fapi.binance.com is region-blocked.
"""
from __future__ import annotations
import hashlib,json,re,time,zipfile
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
from pathlib import Path
import requests
import pandas as pd

API="https://fapi.binance.com"
BASE="https://data.binance.vision/data/futures/um"
START=pd.Timestamp("2021-11-29T00:00:00Z")
END=pd.Timestamp("2026-11-29T00:00:00Z")
START_MS,END_MS=int(START.timestamp()*1000),int(END.timestamp()*1000)
DATA_ROOT=Path("user_data/data/binance/futures")
ARCHIVE_ROOT=Path("/tmp/binance-vision-top10")
OUT=Path("five-year-results")
STABLE_BASES={"USDC","BUSD","FDUSD","TUSD","USDP","DAI","USDE","USDS","EUR","AEUR","USTC","USDD"}
TIMEFRAMES={"5m":1,"15m":3,"30m":6,"1h":12,"4h":48}
SESSION=requests.Session()
SESSION.headers.update({"User-Agent":"Realcheck-Top10-Research/1.0"})
# Official Binance Markets page's Top Volume list, checked 2026-11-29.
# These are retained only as a transparent 24h fallback when the futures REST API returns HTTP 451.
FALLBACK=[
 ("BTCUSDT","BTC",0.1,0.001),("ETHUSDT","ETH",0.01,0.001),
 ("SOLUSDT","SOL",0.01,0.01),("XRPUSDT","XRP",0.0001,1.0),
 ("BNBUSDT","BNB",0.01,0.001),("HYPEUSDT","HYPE",0.001,0.01),
 ("ZECUSDT","ZEC",0.1,0.001),("WLFIUSDT","WLFI",0.00001,1.0),
 ("TRUMPUSDT","TRUMP",0.001,0.01),("DOGEUSDT","DOGE",0.00001,1.0)
]

def get_json(url,params=None,tries=4):
    last=None
    for n in range(tries):
        try:
            r=SESSION.get(url,params=params,timeout=30)
            if r.status_code==451:
                raise PermissionError("Binance futures REST API returned HTTP 451 (regional restriction)")
            if r.status_code==429 or r.status_code>=500:
                time.sleep(min(2**n,10));continue
            r.raise_for_status()
            return r.json()
        except PermissionError:
            raise
        except Exception as e:
            last=e;time.sleep(min(2**n,10))
    raise RuntimeError(f"GET failed {url} params={params}: {last}")

def write_universe(chosen,selection,source):
    OUT.mkdir(exist_ok=True)
    (OUT/"market_universe.json").write_text(json.dumps({
      "selection":selection,"selection_source":source,
      "selection_timestamp_utc":datetime.now(timezone.utc).isoformat(),
      "symbols":chosen},indent=2))
    print("SELECTED TOP 10:")
    for x in chosen:print(x["rank"],x["symbol"],x.get("quote_volume_30d_usdt"),flush=True)
    return chosen

def discover_top10():
    try:
        info=get_json(API+"/fapi/v1/exchangeInfo")
        contracts=[x for x in info["symbols"] if x.get("status")=="TRADING"
          and x.get("contractType")=="PERPETUAL" and x.get("quoteAsset")=="USDT"
          and x.get("baseAsset") not in STABLE_BASES]
        def volume(x):
            rows=get_json(API+"/fapi/v1/klines",{"symbol":x["symbol"],"interval":"1d","limit":32})
            now=int(datetime.now(timezone.utc).timestamp()*1000)
            rows=[r for r in rows if int(r[6])<now][-30:]
            return sum(float(r[7]) for r in rows),len(rows)
        scored=[]
        with ThreadPoolExecutor(max_workers=8) as pool:
            futs={pool.submit(volume,x):x for x in contracts}
            for fut in as_completed(futs):
                x=futs[fut]
                try:
                    qv,n=fut.result()
                    if n>=25 and qv>0:scored.append((qv,x))
                except Exception as e:print(f"VOLUME_SKIP {x['symbol']}: {e}",flush=True)
        if len(scored)<10:raise RuntimeError(f"Only {len(scored)} contracts had valid 30d quote-volume data")
        scored.sort(key=lambda z:z[0],reverse=True)
        chosen=[]
        for rank,(qv,x) in enumerate(scored[:10],1):
            chosen.append({"rank":rank,"symbol":x["symbol"],"base":x["baseAsset"],"quote":"USDT","settle":"USDT",
              "contract_type":x["contractType"],"status":x["status"],"quote_volume_30d_usdt":round(qv,2),
              "tick_size":next((f["tickSize"] for f in x.get("filters",[]) if f.get("filterType")=="PRICE_FILTER"),"0.00000001"),
              "step_size":next((f["stepSize"] for f in x.get("filters",[]) if f.get("filterType")=="LOT_SIZE"),"0.00000001")})
        return write_universe(chosen,"Top 10 TRADING USDT-margined PERPETUAL contracts by trailing 30 completed UTC daily candles' quote asset volume","Binance USD-M Futures REST API")
    except PermissionError as e:
        print(f"REST API blocked: {e}. Using official Binance Top Volume 24h fallback.",flush=True)
    except Exception as e:
        print(f"30d universe discovery failed: {e}. Using official Binance Top Volume 24h fallback.",flush=True)
    chosen=[]
    for rank,(symbol,base,tick,step) in enumerate(FALLBACK,1):
        chosen.append({"rank":rank,"symbol":symbol,"base":base,"quote":"USDT","settle":"USDT",
          "contract_type":"PERPETUAL","status":"TRADING","quote_volume_30d_usdt":None,
          "tick_size":str(tick),"step_size":str(step)})
    return write_universe(chosen,
      "Fallback: Binance official Markets Top Volume ranking (24h), filtered to USD-M USDT perpetual contracts; not the recommended 30d ranking",
      "https://www.binance.com/en/markets/trading_data/rankings")

def sha256(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1<<20),b""):h.update(b)
    return h.hexdigest()

def download_verified(url):
    ARCHIVE_ROOT.mkdir(parents=True,exist_ok=True)
    path=ARCHIVE_ROOT/url.rsplit("/",1)[-1]
    if not path.exists():
        r=SESSION.get(url,timeout=180)
        if r.status_code==404:return None
        r.raise_for_status();path.write_bytes(r.content)
    chk=SESSION.get(url+".CHECKSUM",timeout=60)
    if chk.status_code==404:
        path.unlink(missing_ok=True);raise RuntimeError(f"No checksum for {url}")
    chk.raise_for_status();m=re.search(r"\b([0-9a-fA-F]{64})\b",chk.text)
    if not m or sha256(path).lower()!=m.group(1).lower():
        path.unlink(missing_ok=True);raise RuntimeError(f"SHA-256 mismatch for {url}")
    return path

def archive_urls(symbol):
    urls=[];y,m=2021,11
    while (y,m)<=(2026,10):
        fn=f"{symbol}-5m-{y}-{m:02d}.zip"
        urls.append(f"{BASE}/monthly/klines/{symbol}/5m/{fn}")
        m+=1
        if m==13:y,m=y+1,1
    for day in range(1,29):
        fn=f"{symbol}-5m-2026-11-{day:02d}.zip"
        urls.append(f"{BASE}/daily/klines/{symbol}/5m/{fn}")
    return urls

def load_symbol(meta):
    symbol=meta["symbol"];frames=[];found=0
    for i,url in enumerate(archive_urls(symbol),1):
        p=download_verified(url)
        if p is None:continue
        found+=1
        with zipfile.ZipFile(p) as z:
            names=[n for n in z.namelist() if n.lower().endswith(".csv")]
            if not names:raise RuntimeError(f"No CSV member in {p}")
            with z.open(names[0]) as raw:
                d=pd.read_csv(raw,header=None,usecols=list(range(6)),
                  names=["open_ms","open","high","low","close","volume"])
                d["open_ms"]=pd.to_numeric(d.open_ms,errors="coerce")
                for c in ("open","high","low","close","volume"):d[c]=pd.to_numeric(d[c],errors="coerce")
                d=d.dropna();d=d[(d.open_ms>=START_MS)&(d.open_ms<END_MS)]
                if len(d):frames.append(d)
        if i%12==0:print(f"{symbol}: archive {i}/{len(archive_urls(symbol))}",flush=True)
    if not frames:raise RuntimeError(f"No Binance Vision 5m data found for {symbol}")
    d=pd.concat(frames,ignore_index=True).drop_duplicates("open_ms").sort_values("open_ms")
    d["date"]=pd.to_datetime(d.open_ms,unit="ms",utc=True)
    d=d.set_index("date")[["open","high","low","close","volume"]].astype(float)
    if ((d.low>d[["open","close"]].min(axis=1))|(d.high<d[["open","close"]].max(axis=1))|
      (d.high<d.low)|(d.volume<0)).any():raise RuntimeError(f"Invalid OHLCV candle detected in {symbol}")
    DATA_ROOT.mkdir(parents=True,exist_ok=True)
    manifest={"symbol":symbol,"verified_archives":found,"timeframes":{},"five_minute_gaps":0}
    if len(d)>1:
        gaps=d.index.to_series().diff().dropna()
        manifest["five_minute_gaps"]=int((gaps!=pd.Timedelta(minutes=5)).sum())
    for tf,count in TIMEFRAMES.items():
        if count==1:bars=d.copy()
        else:
            rule=f"{count*5}min"
            bars=d.resample(rule,origin="epoch",label="left",closed="left").agg(
              {"open":"first","high":"max","low":"min","close":"last","volume":"sum"})
            counts=d["close"].resample(rule,origin="epoch",label="left",closed="left").count()
            bars=bars[counts==count]
        bars=bars.dropna().reset_index()
        if bars.empty:raise RuntimeError(f"No {tf} bars for {symbol}")
        path=DATA_ROOT/f"{symbol[:-4]}_USDT-{tf}-futures.feather"
        bars.to_feather(path)
        manifest["timeframes"][tf]={"bars":len(bars),"first":str(bars.date.iloc[0]),
          "last":str(bars.date.iloc[-1]),"file":str(path)}
    print(f"{symbol}: {len(d):,} 5m bars; gaps={manifest['five_minute_gaps']}; archives={found}",flush=True)
    return manifest

def main():
    OUT.mkdir(exist_ok=True)
    symbols=discover_top10()
    rows=[load_symbol(x) for x in symbols]
    (OUT/"data_manifest.json").write_text(json.dumps({
      "source":"Binance Vision USD-M monthly/daily 5m kline archives","checksum_verified":True,
      "period_utc":{"start_inclusive":START.isoformat(),"end_exclusive":END.isoformat()},
      "universe_selection":json.loads((OUT/"market_universe.json").read_text()),"symbols":rows},indent=2))
    print("DATA MANIFEST WRITTEN")

if __name__=="__main__":
    main()
