#!/usr/bin/env python3
"""Simple signal-only KuCoin scanner. It never places orders."""
import json, logging, os, time, xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.request import Request, urlopen

API = "https://api.kucoin.com"
LOG = logging.getLogger("rzp99")
FEEDS = [
 "https://www.coindesk.com/arc/outboundfeeds/rss/?outputType=xml",
 "https://cointelegraph.com/rss",
 "https://www.sec.gov/news/pressreleases.rss",
 "https://www.bls.gov/feed/bls_latest.rss",
 "https://www.federalreserve.gov/feeds/press_all.xml",
]
NEWS_WORDS = ("hack","exploit","breach","outage","halt","delist","lawsuit",
 "investigation","enforcement","bankruptcy","insolvency","depeg","ETF approval",
 "ETF rejection","CPI","inflation","FOMC","Federal Reserve","interest rate",
 "payroll","unemployment","PCE","GDP","tariff","sanction")

def load_env():
    if os.path.exists(".env"):
        for line in open(".env", encoding="utf-8"):
            line=line.strip()
            if line and not line.startswith("#") and "=" in line:
                k,v=line.split("=",1); os.environ.setdefault(k.strip(),v.strip().strip('"').strip("'"))

def api(url):
    req=Request(url,headers={"User-Agent":"RZP99-Sniper/1.0"})
    with urlopen(req,timeout=12) as r: data=json.loads(r.read().decode())
    if data.get("code")!="200000": raise RuntimeError(data.get("msg","KuCoin API error"))
    return data["data"]

def candles(symbol, kind, seconds, limit=100):
    end=int(time.time()); start=end-seconds*(limit+3)
    raw=api(f"{API}/api/v1/market/candles?symbol={symbol}&type={kind}&startAt={start}&endAt={end}")
    out=[]
    for x in reversed(raw or []):
        ts=int(x[0])
        if ts+seconds<=end:
            out.append(dict(time=ts,open=float(x[1]),close=float(x[2]),high=float(x[3]),low=float(x[4]),volume=float(x[5])))
    return out[-limit:]

def active_symbols(limit=40):
    """Select the most liquid USDT spot markets from KuCoin's 24h ticker."""
    tickers=api(f"{API}/api/v1/market/allTickers").get("ticker",[])
    excluded=("2L","2S","3L","3S","5L","5S","UP","DOWN","BULL","BEAR")
    non_crypto_bases={"USDC","USDE","DAI","TUSD","FDUSD","PYUSD","USDD","USD1","USDG","EURC","EUR","NVDAX","NVDAON","QQQX","SPYX","SNDKX"}
    ranked=[]
    for item in tickers:
        symbol=item.get("symbol","")
        if not symbol.endswith("-USDT"):
            continue
        base=symbol[:-5]
        if base.endswith(excluded) or base in non_crypto_bases:
            continue
        try:
            turnover=float(item.get("volValue") or 0)
        except (TypeError,ValueError):
            continue
        if turnover>0:
            ranked.append((turnover,symbol))
    ranked.sort(reverse=True)
    return [symbol for _,symbol in ranked[:max(1,int(limit))]]

def ema(a,n):
    if len(a)<n: raise ValueError("Not enough candles")
    v=sum(a[:n])/n; k=2/(n+1)
    for x in a[n:]: v=x*k+v*(1-k)
    return v

def news_gate():
    urls=[x.strip() for x in os.getenv("NEWS_RSS_URLS","").split(",") if x.strip()] or FEEDS
    now=datetime.now(timezone.utc); healthy=0; hits=[]
    for url in urls:
        try:
            req=Request(url,headers={"User-Agent":"RZP99-Sniper/1.0"})
            with urlopen(req,timeout=8) as r: root=ET.fromstring(r.read())
            items=[e for e in root.iter() if e.tag.rsplit("}",1)[-1] in ("item","entry")]
            if not items: raise ValueError("Empty news feed")
            healthy+=1
            for item in items:
                f={e.tag.rsplit("}",1)[-1]:(e.text or "").strip() for e in item.iter()}
                title=f.get("title","")
                if not title or not any(w.lower() in title.lower() for w in NEWS_WORDS): continue
                stamp=f.get("pubDate") or f.get("published") or f.get("updated","")
                fresh=True
                if stamp:
                    try:
                        try: dt=parsedate_to_datetime(stamp)
                        except Exception: dt=datetime.fromisoformat(stamp.replace("Z","+00:00"))
                        if dt.tzinfo is None: dt=dt.replace(tzinfo=timezone.utc)
                        age=(now-dt.astimezone(timezone.utc)).total_seconds()
                        fresh=0<=age<=6*3600
                    except Exception: fresh=True
                if fresh: hits.append(title)
        except Exception as e: LOG.warning("News feed unavailable %s: %s",url,e)
    return bool(hits) or healthy==0, hits[:4], healthy

@dataclass
class Signal:
    symbol:str; side:str; entry:float; stop:float; tp1:float; tp2:float; rr:float; risk:str

def scan(symbol):
    h1=candles(symbol,"1hour",3600); m15=candles(symbol,"15min",900)
    if len(h1)<55 or len(m15)<35:
        LOG.info("Rejected %s: insufficient candles (1H=%s, 15m=%s)", symbol, len(h1), len(m15))
        return None
    closes=[c["close"] for c in h1]; fast,slow=ema(closes,20),ema(closes,50)
    side="LONG" if closes[-1]>fast>slow else "SHORT" if closes[-1]<fast<slow else None
    if not side:
        LOG.info("Rejected %s: 1H EMA20/EMA50 trend not aligned", symbol)
        return None
    base=m15[-30:-8]
    avg_body=sum(abs(c["close"]-c["open"]) for c in base)/len(base)
    avg_vol=sum(c["volume"] for c in base)/len(base)
    impulse_i=None
    for i in range(len(m15)-5,max(-1,len(m15)-10),-1):
        c=m15[i]; d="LONG" if c["close"]>c["open"] else "SHORT"
        if d==side and abs(c["close"]-c["open"])>=1.25*avg_body and c["volume"]>=1.15*avg_vol:
            impulse_i=i; break
    if impulse_i is None:
        LOG.info("Rejected %s: no matching 15m impulse (body>=1.25x average and volume>=1.15x)", symbol)
        return None
    imp=m15[impulse_i]; after=m15[impulse_i+1:-1]; last=m15[-1]
    if len(after)<2:
        LOG.info("Rejected %s: insufficient pullback candles after impulse", symbol)
        return None
    q=api(f"{API}/api/v1/market/orderbook/level1?symbol={symbol}")
    entry=float(q["price"]); bid=float(q["bestBid"]); ask=float(q["bestAsk"])
    ob=api(f"{API}/api/v3/market/orderbook/level2_20?symbol={symbol}")
    b=sum(float(x[1]) for x in ob.get("bids",[])); a=sum(float(x[1]) for x in ob.get("asks",[]))
    size=abs(imp["close"]-imp["open"])
    if side=="LONG":
        low=min(c["low"] for c in after); retr=(imp["close"]-low)/max(size,1e-12)
        if not (0.20<=retr<=0.75 and last["close"]>last["open"] and last["close"]>=m15[-2]["close"] and b>=a*1.00):
            LOG.info("Rejected %s LONG: pullback=%.2f (allowed 0.20-0.75), continuation=%s, book_bid/ask=%.3f (min 1.00)", symbol, retr, last["close"]>last["open"] and last["close"]>=m15[-2]["close"], b/max(a,1e-12))
            return None
        if entry>imp["high"]+size*0.15:
            LOG.info("Rejected %s LONG: entry too far above impulse high", symbol)
            return None
        stop=low*0.999; risk=entry-stop
        if risk<=0:
            LOG.info("Rejected %s: invalid stop distance", symbol)
            return None
        pool=max(c["high"] for c in m15[-30:-1]); tp1=pool if pool>entry else entry+1.2*risk
        tp2=max(tp1,entry+2*risk)
    else:
        high=max(c["high"] for c in after); retr=(high-imp["close"])/max(size,1e-12)
        if not (0.20<=retr<=0.75 and last["close"]<last["open"] and last["close"]<=m15[-2]["close"] and a>=b*1.00):
            LOG.info("Rejected %s SHORT: pullback=%.2f (allowed 0.20-0.75), continuation=%s, book_ask/bid=%.3f (min 1.00)", symbol, retr, last["close"]<last["open"] and last["close"]<=m15[-2]["close"], a/max(b,1e-12))
            return None
        if entry<imp["low"]-size*0.15:
            LOG.info("Rejected %s SHORT: entry too far below impulse low", symbol)
            return None
        stop=high*1.001; risk=stop-entry
        if risk<=0: return None
        pool=min(c["low"] for c in m15[-30:-1]); tp1=pool if pool<entry else entry-1.2*risk
        tp2=min(tp1,entry-2*risk)
    spread=(ask-bid)/entry*100; rr=abs(tp2-entry)/abs(entry-stop)
    if spread<0 or spread>float(os.getenv("MAX_SPREAD_PCT","0.12")) or rr<1.8:
        LOG.info("Rejected %s: spread=%.4f%% (max %.4f%%), RR=%.2f (min 1.80)", symbol, spread, float(os.getenv("MAX_SPREAD_PCT","0.12")), rr)
        return None
    return Signal(symbol,side,entry,stop,tp1,tp2,rr,"LOW" if spread<=0.04 and rr>=2.2 else "MEDIUM")

def format_signal(s):
    icon="🟢" if s.side=="LONG" else "🔴"
    return (f"📊 {s.symbol.replace('-', '/')} — SIGNAL\n\n{icon} Direction: {s.side}\n"
      "📈 Strategy: Trend + Spike Pullback + Liquidity\n\n"
      f"📍 Entry\n{s.entry:.8g}\n\n🛑 Stop Loss\n{s.stop:.8g}\n\n"
      f"🎯 Take Profit\nTP1 → {s.tp1:.8g}\nTP2 → {s.tp2:.8g}\n\n"
      f"⚖️ Risk/Reward\n1 : {s.rr:.2f}\n\n⚠️ Risk Level\n{s.risk}\n\n🏦 Exchange\nKuCoin")

def send(message):
    token=os.getenv("TELEGRAM_BOT_TOKEN","").strip()
    chat=os.getenv("TELEGRAM_CHAT_ID","").strip()
    if not token or not chat:
        LOG.error("Telegram is NOT configured: add TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in GitHub Actions secrets")
        print(message)
        return False
    from urllib.parse import urlencode
    req=Request(f"https://api.telegram.org/bot{token}/sendMessage",
        data=urlencode({"chat_id":chat,"text":message,"disable_web_page_preview":"true"}).encode(),
        headers={"Content-Type":"application/x-www-form-urlencoded"})
    with urlopen(req,timeout=15) as r:
        result=json.loads(r.read().decode())
    if not result.get("ok"):
        raise RuntimeError("Telegram API rejected message: "+str(result.get("description","unknown error")))
    return True

def test_telegram():
    if not os.getenv("TELEGRAM_BOT_TOKEN","").strip() or not os.getenv("TELEGRAM_CHAT_ID","").strip():
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID GitHub secret")
    if not send("RZP-99 Telegram connection test successful. Signal-only mode is active; no trades are executed."):
        raise RuntimeError("Telegram test message was not delivered")
    LOG.info("Telegram test message delivered successfully")

def run_cycle(symbols):
    blocked,headlines,healthy=news_gate()
    if blocked:
        LOG.warning("News risk gate active; healthy feeds=%s; headlines=%s",healthy,headlines or "unavailable")
        return
    for symbol in symbols:
        try:
            s=scan(symbol)
            if s:
                delivered=send(format_signal(s))
                if delivered:
                    LOG.info("Telegram signal delivered: %s %s",symbol,s.side)
                else:
                    LOG.error("Signal NOT delivered to Telegram: %s %s",symbol,s.side)
            else:
                LOG.info("No setup: %s",symbol)
        except Exception:
            LOG.exception("Scan failed: %s",symbol)

def main():
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--once",action="store_true",help="Run one scan cycle and exit")
    parser.add_argument("--test-telegram",action="store_true",help="Send a Telegram connection test and exit")
    args=parser.parse_args()
    load_env(); logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    if args.test_telegram:
        test_telegram()
        return
    symbols=active_symbols(int(os.getenv("SCAN_TOP_N","40")))
    delay=max(60,int(os.getenv("POLL_SECONDS","90")))
    LOG.info("RZP-99 Crypto Sniper starting; signal-only mode; top liquid USDT markets=%s",len(symbols))
    if args.once:
        run_cycle(symbols)
        return
    while True:
        try:
            run_cycle(symbols)
            time.sleep(delay)
        except KeyboardInterrupt:
            break
        except Exception:
            LOG.exception("Main loop failed")
            time.sleep(delay)

if __name__=="__main__": main()
