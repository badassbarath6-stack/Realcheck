#!/usr/bin/env python3
"""Native-source backtests for the six selected take-profit engines on top-10 Binance USD-M perps.
Python strategies run in Freqtrade; Pine strategies run in the pinned PyneCore runtime.
No substitute strategy logic is generated. Runtime failures remain visible in the result manifest.
"""
from __future__ import annotations
import csv,hashlib,json,shutil,subprocess,sys,time
from pathlib import Path
import pandas as pd

OUT=Path("five-year-results")
ROOT=Path("source-harvest")
START="20211129"
END="20261129"
TF_MAP={"5m":5,"15m":15,"30m":30,"1h":60,"4h":240}
FEE_BPS=7.5
SLIPPAGE_BPS=2.5
NOTIONAL=1000.0
ENGINES=[
 {"source_id":"SRC0540","name":"IchiV1","original_name":"ichiV1","class":"ichiV1","runtime":"freqtrade","tf":"5m","source_commission_bps":7.5,"sha256":"c418535cb45ab2b9cbe397a26e8d8128cc1b7f7b1a52d4adb6a056ad68634d80"},
 {"source_id":"SRC0383","name":"Zendog V3 DCA","original_name":"zendog_v3_backtest_dca_bot_3commas_Ejzw96lp","runtime":"pynecore","compiled":"scripts/strategy_zendog_v3_backtest_dca_bot_3commas_Ejzw96lp.py","source_commission_bps":7.5,"sha256":"478f46edd6eda8a7891fcd50657e1abe1432342ca77ed6019f7b78ec7eb957ee"},
 {"source_id":"SRC0399","name":"BBRSITV","original_name":"BBRSITV","class":"BBRSITV","runtime":"freqtrade","tf":"5m","source_commission_bps":7.5,"sha256":"2ed7d6ea73772abe77f787c89662f7396d21eb6627ad283b2cf447a7a5b6f230"},
 {"source_id":"SRC0748","name":"Zeus","original_name":"Zeus","class":"Zeus","runtime":"freqtrade","tf":"4h","source_commission_bps":7.5,"sha256":"23662b687769f48d45f4a8702651b5322f3e34bc796f965d3e71952cb1dee042"},
 {"source_id":"SRC0581","name":"NASOSv4","original_name":"NASOSv4","class":"NASOSv4","runtime":"freqtrade","tf":"5m","source_commission_bps":7.5,"sha256":"cba0e22c708be5e3a0fb7dd4fd6beb78eb88575b2b45b111a7eb600ea7dba992"},
 {"source_id":"SRC0008","name":"3Commas DCA","original_name":"3commas_bot_dca_backtester_signals_free_Txo3OEBa","runtime":"pynecore","compiled":"scripts/strategy_3commas_bot_dca_backtester_signals_free_Txo3OEBa.py","source_commission_bps":5.0,"sha256":"23f1e1cd8c47a3ace03a817291d1da0b8e226a0037dbe477b49a003142ad35b0"},
]

def run(cmd,timeout=1800):
    return subprocess.run(cmd,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=timeout)

def load_sources():
    manifest=list(csv.DictReader((ROOT/"manifest.csv").open()))
    by_id={r.get("harvest_id"):r for r in manifest}
    found={}
    for e in ENGINES:
        r=by_id.get(e["source_id"])
        if not r:
            raise RuntimeError(f"Source ID missing from immutable harvest: {e['source_id']}")
        p=Path(r["artifact_path"])
        if not p.exists():
            raise RuntimeError(f"Harvest source path missing: {p}")
        actual=hashlib.sha256(p.read_bytes()).hexdigest()
        if actual.lower()!=e["sha256"].lower():
            raise RuntimeError(f"Source hash mismatch for {e['source_id']}: {actual}")
        found[e["source_id"]]=p
    return found

def load_universe():
    return json.loads((OUT/"market_universe.json").read_text())["symbols"]

def metrics(trades,engine,source_id,original_name,symbol,tf,year=None):
    trades=sorted(trades,key=lambda x:str(x.get("exit_time","")))
    if year is not None:
        trades=[x for x in trades if pd.to_datetime(x["exit_time"],utc=True,errors="coerce").year==year]
    if not trades:
        return {"engine":engine,"original_name":original_name,"source_id":source_id,"symbol":symbol,
          "timeframe":tf,"year":year,"trades":0,"win_rate_pct":0,"net_pnl_usdt":0,
          "profit_factor":0,"expectancy_usdt":0,"max_drawdown_pct":0}
    p=pd.Series([float(x["net_pnl_usdt"]) for x in trades])
    wins=p[p>0]; losses=p[p<0]
    eq=(1+p/NOTIONAL).cumprod()
    dd=(eq/eq.cummax()-1)*100
    return {"engine":engine,"original_name":original_name,"source_id":source_id,"symbol":symbol,
      "timeframe":tf,"year":year,"trades":len(trades),"win_rate_pct":round((p>0).mean()*100,2),
      "net_pnl_usdt":round(p.sum(),4),
      "profit_factor":round(wins.sum()/abs(losses.sum()),4) if len(losses) else (999.0 if len(wins) else 0),
      "expectancy_usdt":round(p.mean(),5),"max_drawdown_pct":round(dd.min(),3)}

def run_freqtrade(e,source_path,pairs):
    temp=Path("/tmp/realcheck-selected-strategies")
    temp.mkdir(exist_ok=True)
    src_text=source_path.read_text(encoding="utf-8")
    # Compatibility-only rename for Freqtrade 2026; original harvested source remains hash-verified and unchanged.
    src_text=src_text.replace("sell_profit_only", "exit_profit_only")
    (temp/f"{e['source_id']}.py").write_text(src_text,encoding="utf-8")
    config={"dry_run":True,"strategy":e["class"],"timeframe":e["tf"],
      "trading_mode":"futures","margin_mode":"isolated","stake_currency":"USDT",
      "stake_amount":NOTIONAL,"dry_run_wallet":200000,"tradable_balance_ratio":0.99,
      "max_open_trades":10,
      "exchange":{"name":"binance","key":"","secret":"","ccxt_config":{},"ccxt_async_config":{},
        "pair_whitelist":pairs,"pair_blacklist":[]},
      "pairlists":[{"method":"StaticPairList"}],
      "datadir":"user_data/data/binance/futures","dataformat_ohlcv":"feather","dataformat_trades":"feather",
      "fee":FEE_BPS/10000,
      "unfilledtimeout":{"entry":10,"exit":10,"exit_timeout_count":0,"unit":"minutes"},
      "order_types":{"entry":"market","exit":"market","stoploss":"market","stoploss_on_exchange":False},
      "entry_pricing":{"price_side":"other","use_order_book":False,"order_book_top":1},
      "exit_pricing":{"price_side":"other","use_order_book":False,"order_book_top":1}}
    cfg=Path(f"/tmp/{e['source_id']}_config.json")
    cfg.write_text(json.dumps(config))
    dest=OUT/f"{e['source_id']}_{e['name'].replace(' ','_')}_freqtrade.json"
    cmd=[sys.executable,"research/engine_audit/offline_freqtrade_cli_top10.py","backtesting",
      "--config",str(cfg),"--strategy-path",str(temp),"--strategy",e["class"],
      "--timeframe",e["tf"],"--timerange",f"{START}-{END}","--export","trades",
      "--export-filename",str(dest)]
    started=time.time()
    p=run(cmd)
    if p.returncode!=0 or not dest.exists():
        raise RuntimeError(f"Freqtrade failed ({p.returncode}): {p.stdout[-7000:]}")
    raw=json.loads(dest.read_text())
    trades=raw.get("strategy",{}).get(e["class"],{}).get("trades",[])
    rows=[]
    for t in trades:
        amount=abs(float(t.get("amount",0)))
        op=float(t.get("open_rate",0))
        cp=float(t.get("close_rate",0))
        slip=(amount*op+amount*cp)*(SLIPPAGE_BPS/10000)
        native=float(t.get("profit_abs",0))
        rows.append({"engine":e["name"],"original_name":e["original_name"],"source_id":e["source_id"],
          "symbol":t.get("pair",""),"timeframe":e["tf"],"side":"SHORT" if t.get("is_short") else "LONG",
          "entry_time":t.get("open_date"),"exit_time":t.get("close_date"),"entry_price":op,
          "exit_price":cp,"amount":amount,"native_net_pnl_usdt":native,
          "stress_slippage_usdt":slip,"stress_extra_fee_usdt":0.0,"net_pnl_usdt":native-slip,
          "exit_reason":t.get("exit_reason"),"funding_fees":t.get("funding_fees",0),
          "fees_per_side_bps":FEE_BPS,"slippage_per_side_bps":SLIPPAGE_BPS,
          "runtime":"Freqtrade-native"})
    print(f"{e['name']}: {len(rows)} trades, runtime {time.time()-started:.1f}s",flush=True)
    return rows

def run_pynecore(e,universe):
    from pynecore.core.script_runner import ScriptRunner
    from pynecore.core.syminfo import SymInfo
    from pynecore.types.ohlcv import OHLCV
    compiled=Path("/tmp/pynecore-strategies")/e["compiled"]
    if not compiled.exists():
        raise FileNotFoundError(compiled)
    rows=[]
    for meta in universe:
        symbol=meta["symbol"]
        for tf,minutes in TF_MAP.items():
            f=Path("user_data/data/binance/futures")/f"{symbol[:-4]}_USDT-{tf}-futures.feather"
            if not f.exists():
                continue
            d=pd.read_feather(f)
            candles=[OHLCV(timestamp=int(pd.Timestamp(r.date).timestamp()*1000),
              open=float(r.open),high=float(r.high),low=float(r.low),close=float(r.close),volume=float(r.volume))
              for r in d.itertuples()]
            tick=float(meta["tick_size"])
            si=SymInfo(prefix="BINANCE",ticker=symbol,currency="USDT",basecurrency=meta["base"],
              description=f"Binance USD-M {symbol}",period=str(minutes),type="crypto",mintick=tick,mincontract=1.0,
              pricescale=max(1,int(round(1/tick))),minmove=1,pointvalue=1.0,timezone="UTC",
              volumetype="base",opening_hours=[],session_starts=[],session_ends=[])
            runner=ScriptRunner(script_path=compiled,ohlcv_iter=candles,syminfo=si)
            closed=[]
            for item in runner.run_iter():
                if len(item)==3 and item[2]:
                    closed.extend(item[2])
            for trade in closed:
                size=float(getattr(trade,"size",0) or 0)
                ep=float(getattr(trade,"entry_price",0) or 0)
                xp=float(getattr(trade,"exit_price",0) or 0)
                if not size or not ep or not xp:
                    continue
                native=float(getattr(trade,"profit",0) or 0)
                slip=(abs(size)*ep+abs(size)*xp)*(SLIPPAGE_BPS/10000)
                extra_fee=max(0.0,FEE_BPS-e["source_commission_bps"])/10000*(abs(size)*ep+abs(size)*xp)
                eb=int(getattr(trade,"entry_bar_index",0) or 0)
                xb=int(getattr(trade,"exit_bar_index",0) or 0)
                et=str(d.date.iloc[min(max(eb,0),len(d)-1)])
                xt=str(d.date.iloc[min(max(xb,0),len(d)-1)])
                rows.append({"engine":e["name"],"original_name":e["original_name"],"source_id":e["source_id"],
                  "symbol":symbol,"timeframe":tf,"side":"SHORT" if size<0 else "LONG",
                  "entry_time":et,"exit_time":xt,"entry_price":ep,"exit_price":xp,"amount":abs(size),
                  "native_net_pnl_usdt":native,"stress_slippage_usdt":slip,
                  "stress_extra_fee_usdt":extra_fee,"net_pnl_usdt":native-slip-extra_fee,
                  "exit_reason":"Pine-native trade close","fees_per_side_bps":e["source_commission_bps"],
                  "slippage_per_side_bps":SLIPPAGE_BPS,"runtime":"PyneCore-native",
                  "note":"Pine source commission is embedded. Extra fee/slippage stress is estimated on average entry/exit exposure; incremental safety-order fill slippage is not reconstructed."})
            print(f"{e['name']} {symbol} {tf}: {len(closed)} closed trades",flush=True)
    return rows

def main():
    OUT.mkdir(exist_ok=True)
    universe=load_universe()
    sources=load_sources()
    pairs=[f"{x['base']}/USDT:USDT" for x in universe]
    if not Path("/tmp/pynecore-strategies/.git").exists():
        p=run(["git","clone","https://github.com/theonetrade/pynecore-strategies.git","/tmp/pynecore-strategies"],timeout=900)
        if p.returncode:
            raise RuntimeError(p.stdout[-4000:])
    p=run(["git","-C","/tmp/pynecore-strategies","checkout","13f6388d7d95144bb828f8881bede77cf2008ea7"],timeout=300)
    if p.returncode:
        raise RuntimeError(p.stdout[-4000:])
    alltr=[]
    statuses=[]
    for e in ENGINES:
        try:
            rows=run_freqtrade(e,sources[e["source_id"]],pairs) if e["runtime"]=="freqtrade" else run_pynecore(e,universe)
            alltr.extend(rows)
            statuses.append({"source_id":e["source_id"],"original_name":e["original_name"],
              "engine":e["name"],"status":"BACKTESTED","trades":len(rows)})
        except Exception as ex:
            statuses.append({"source_id":e["source_id"],"original_name":e["original_name"],
              "engine":e["name"],"status":"FAILED","trades":0,"error":f"{type(ex).__name__}: {ex}"})
            print(f"ENGINE_FAILED {e['name']}: {ex}",flush=True)
    if alltr:
        t=pd.DataFrame(alltr)
        t.to_csv(OUT/"profitable_tp_top10_trade_ledger.csv",index=False)
        t["exit_dt"]=pd.to_datetime(t.exit_time,utc=True,errors="coerce")
        t["year"]=t.exit_dt.dt.year
        summaries=[]
        yearly=[]
        for (eng,sym,tf),g in t.groupby(["engine","symbol","timeframe"]):
            summaries.append(metrics(g.to_dict("records"),eng,g.source_id.iloc[0],
              g.original_name.iloc[0],sym,tf))
            for year in sorted(g.year.dropna().unique()):
                yearly.append(metrics(g[g.year==year].to_dict("records"),eng,g.source_id.iloc[0],
                  g.original_name.iloc[0],sym,tf,int(year)))
        pd.DataFrame(summaries).to_csv(OUT/"profitable_tp_top10_symbol_timeframe_summary.csv",index=False)
        pd.DataFrame(yearly).to_csv(OUT/"profitable_tp_top10_yearly_summary.csv",index=False)
        aggregate=[]
        for eng,g in t.groupby("engine"):
            aggregate.append(metrics(g.to_dict("records"),eng,g.source_id.iloc[0],
              g.original_name.iloc[0],"ALL_TOP10","native_timeframe_or_all_pine_timeframes"))
        pd.DataFrame(aggregate).sort_values("profit_factor",ascending=False).to_csv(
          OUT/"profitable_tp_top10_engine_ranking.csv",index=False)
    report={"statuses":statuses,"total_trade_records":len(alltr),
      "fee_bps_per_side_freqtrade":FEE_BPS,"slippage_bps_per_side_stress":SLIPPAGE_BPS,
      "fixed_notional_usdt_per_freqtrade_trade":NOTIONAL,
      "limitations":[
        "Universe is the current top ten TRADING USDT-margined PERPETUAL contracts by trailing 30 completed UTC daily candles' quote volume; it is not a historical monthly-rotating universe.",
        "Period is 2021-11-29 through 2026-11-29 UTC, end-exclusive. Each contract uses its full available history; data coverage is in data_manifest.json.",
        "Freqtrade-native engines use 7.5 bps/side fees and 2.5 bps/side adverse slippage deducted from exported trade PnL.",
        "Pine DCA engines retain their embedded source commission and receive estimated stress slippage on average entry/exit exposure; incremental slippage on each safety-order fill is not separately reconstructed.",
        "Funding is not independently added in this run; any funding_fees reported by Freqtrade are retained in its native profit_abs.",
        "DCA basket exposure, liquidation and margin stress require a separate portfolio-level simulation."
      ]}
    (OUT/"profitable_tp_top10_status.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))
    if any(x["status"]!="BACKTESTED" for x in statuses):
        sys.exit(2)

if __name__=="__main__":
    main()
