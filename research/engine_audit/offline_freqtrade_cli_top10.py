#!/usr/bin/env python3
"""Run Freqtrade with local Binance USD-M data and metadata from market_universe.json."""
from __future__ import annotations
import json,sys
from pathlib import Path

def install_offline_exchange_metadata(exchange):
    universe=json.loads(Path("five-year-results/market_universe.json").read_text())
    markets=[]
    for x in universe["symbols"]:
        base=x["base"]
        symbol=f"{base}/USDT:USDT"
        markets.append({"id":x["symbol"],"symbol":symbol,"base":base,"quote":"USDT","settle":"USDT",
          "baseId":base,"quoteId":"USDT","settleId":"USDT","type":"swap","spot":False,"margin":False,
          "swap":True,"future":False,"option":False,"active":True,"contract":True,"linear":True,"inverse":False,
          "contractSize":1.0,"precision":{"amount":float(x["step_size"]),"price":float(x["tick_size"])},
          "limits":{"amount":{"min":float(x["step_size"]),"max":None},"price":{"min":float(x["tick_size"]),"max":None},
            "cost":{"min":5.0,"max":None},"leverage":{"min":1,"max":125}},
          "maker":0.00075,"taker":0.00075,
          "info":{"symbol":x["symbol"],"contractType":"PERPETUAL","status":"TRADING"}})
    exchange._api.set_markets(markets)
    exchange._api_async.set_markets(markets)
    exchange._markets=exchange._api.markets
    exchange._api_async.markets=exchange._api.markets

def main():
    # Legacy Zeus source imports numpy.lib.math; restore the stdlib math alias for compatibility.
    import math, numpy
    numpy.lib.math = math
    from freqtrade.resolvers import ExchangeResolver
    original=ExchangeResolver.load_exchange
    def load_exchange_offline(config,*,exchange_config=None,validate=True,load_leverage_tiers=False):
        obj=original(config,exchange_config=exchange_config,validate=False,load_leverage_tiers=False)
        install_offline_exchange_metadata(obj)
        return obj
    ExchangeResolver.load_exchange=staticmethod(load_exchange_offline)
    from freqtrade.main import main as freqtrade_main
    freqtrade_main(sys.argv[1:])

if __name__=="__main__":
    main()
