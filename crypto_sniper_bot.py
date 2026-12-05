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

def structure_targets(h1, side, entry, risk):
    """Use confirmed 1H swing liquidity; keep the first target at least 2R away."""
    levels=[]
    for i in range(2,len(h1)-2):
        if side=="LONG":
            level=h1[i]["high"]
            if level>=max(x["high"] for x in h1[i-2:i+3]):
                if level>=entry+2.0*risk:
                    levels.append(level)
        else:
            level=h1[i]["low"]
            if level<=min(x["low"] for x in h1[i-2:i+3]):
                if level<=entry-2.0*risk:
                    levels.append(level)
    if side=="LONG":
        levels=sorted(set(levels))
        tp1=levels[0] if levels else entry+2.5*risk
        farther=[x for x in levels if x>tp1]
        tp2=farther[0] if farther else max(entry+3.5*risk,tp1+0.5*risk)
    else:
        levels=sorted(set(levels),reverse=True)
        tp1=levels[0] if levels else entry-2.5*risk
        farther=[x for x in levels if x<tp1]
        tp2=farther[0] if farther else min(entry-3.5*risk,tp1-0.5*risk)
    return tp1,tp2,abs(tp1-entry)/risk

def scan(symbol):
    """1H trend + 15m EMA pullback; exits target the next 1H liquidity zones."""
    h1=candles(symbol,"1hour",3600)
    m15=candles(symbol,"15min",900)
    if len(h1)<51 or len(m15)<22:
        LOG.info("Rejected %s: insufficient candles",symbol)
        return None

    h1_closes=[c["close"] for c in h1]
    fast,slow=ema(h1_closes,20),ema(h1_closes,50)
    if fast==slow:
        LOG.info("Rejected %s: flat 1H trend",symbol)
        return None
    side="LONG" if fast>slow else "SHORT"

    closes=[c["close"] for c in m15]
    pullback_ema=ema(closes,20)
    last=m15[-1]
    entry=last["close"]

    if side=="LONG":
        if not (last["low"]<=pullback_ema*1.003 and entry>pullback_ema and entry>last["open"]):
            LOG.info("No simple LONG pullback: %s",symbol)
            return None
        stop=min(x["low"] for x in m15[-8:])*0.999
        risk=entry-stop
    else:
        if not (last["high"]>=pullback_ema*0.997 and entry<pullback_ema and entry<last["open"]):
            LOG.info("No simple SHORT pullback: %s",symbol)
            return None
        stop=max(x["high"] for x in m15[-8:])*1.001
        risk=stop-entry

    if risk<=0:
        return None
    tp1,tp2,rr=structure_targets(h1,side,entry,risk)
    return Signal(symbol,side,entry,stop,tp1,tp2,rr,"MEDIUM")

def format_signal(s):
    symbol=s.symbol.replace("-", "/")
    direction="🟢 LONG" if s.side=="LONG" else "🔴 SHORT"
    risk=abs(s.entry-s.stop)
    tp1_rr=abs(s.tp1-s.entry)/risk if risk else 0
    tp2_rr=abs(s.tp2-s.entry)/risk if risk else 0
    return (f"🚨 NEW SIGNAL — {symbol}\n\n{direction}\n"
      f"📍 Entry: {s.entry:.8g}\n"
      f"🎯 TP1: {s.tp1:.8g} ({tp1_rr:.2f}R)\n"
      f"🎯 TP2: {s.tp2:.8g} ({tp2_rr:.2f}R)\n"
      f"🛑 SL: {s.stop:.8g}\n\n"
      "📡 RZP-99 | SIGNAL ONLY")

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

def load_signal_state():
    """Load durable signal-monitoring state from this repository."""
    import base64
    from urllib.request import Request, urlopen
    from urllib.error import HTTPError
    token=os.getenv("GITHUB_TOKEN","").strip(); repo=os.getenv("GITHUB_REPOSITORY","").strip()
    if not token or not repo: raise RuntimeError("GitHub token/repository missing; cannot monitor signals across runs")
    url=f"https://api.github.com/repos/{repo}/contents/signal_state.json"
    req=Request(url,headers={"Authorization":f"Bearer {token}","Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"})
    try:
        with urlopen(req,timeout=15) as response: data=json.loads(response.read().decode())
        return json.loads(base64.b64decode(data["content"]).decode()),data["sha"]
    except HTTPError as exc:
        if exc.code==404: return {},None
        raise

def save_signal_state(state, sha):
    import base64
    from urllib.request import Request, urlopen
    token=os.environ["GITHUB_TOKEN"].strip(); repo=os.environ["GITHUB_REPOSITORY"].strip()
    url=f"https://api.github.com/repos/{repo}/contents/signal_state.json"
    body={"message":"Persist signal monitoring state","content":base64.b64encode(json.dumps(state,separators=(",",":")).encode()).decode()}
    if sha: body["sha"]=sha
    req=Request(url,data=json.dumps(body).encode(),method="PUT",headers={"Authorization":f"Bearer {token}","Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28","Content-Type":"application/json"})
    with urlopen(req,timeout=20) as response: result=json.loads(response.read().decode())
    return result["content"]["sha"]

def candle_event(position, candle):
    side=position["side"]; high,low=candle["high"],candle["low"]
    if not position.get("entered"):
        return ["ENTRY"] if (high>=position["entry"] if side=="LONG" else low<=position["entry"]) else []
    stop=(low<=position["stop"]) if side=="LONG" else (high>=position["stop"])
    tp1=(high>=position["tp1"]) if side=="LONG" else (low<=position["tp1"])
    tp2=(high>=position["tp2"]) if side=="LONG" else (low<=position["tp2"])
    if stop: return ["SL"]
    events=[]
    if tp1 and not position.get("tp1_hit"): events.append("TP1")
    if tp2 and not position.get("tp2_hit"): events.append("TP2")
    return events

def deduplicate_active_signals(state):
    """Keep only the oldest open signal for each symbol, regardless of direction."""
    keep={}
    changed=False
    for key,position in sorted(state.items(),key=lambda item:item[0]):
        if position.get("closed"):
            continue
        symbol=position.get("symbol")
        if symbol in keep:
            del state[key]
            changed=True
        else:
            keep[symbol]=key
    return changed

def has_active_signal(state,symbol):
    return any(p.get("symbol")==symbol and not p.get("closed") for p in state.values())

def monitor_open_signals(state):
    changed=False
    for key,position in list(state.items()):
        if position.get("closed"): continue
        try:
            bars=candles(position["symbol"],"15min",900,limit=100)
            for bar in bars:
                if bar["time"]<=position["last_checked"]: continue
                for event in candle_event(position,bar):
                    symbol=position["symbol"].replace("-", "/")
                    side=position["side"]
                    entry=position["entry"]
                    if event=="ENTRY":
                        position["entered"]=True
                        direction="🟢 LONG ACTIVE" if side=="LONG" else "🔴 SHORT ACTIVE"
                        send(f"➕ ENTRY EXECUTED — {symbol}\n\n📍 Entry: {entry:.8g}\n{direction}\n\n🎯 TP1: {position['tp1']:.8g}\n🎯 TP2: {position['tp2']:.8g}\n🛑 SL: {position['stop']:.8g}")
                    elif event=="TP1":
                        position["tp1_hit"]=True
                        move=((position["tp1"]-entry)/entry*100) if side=="LONG" else ((entry-position["tp1"])/entry*100)
                        send(f"🏆 TP1 HIT — {symbol}\n\n{'🟢' if side=='LONG' else '🔴'} {side}\n✅ TP1 hit\n\n📈 Price Move: +{move:.2f}%")
                    elif event=="TP2":
                        position["tp2_hit"]=True; position["closed"]=True
                        move=((position["tp2"]-entry)/entry*100) if side=="LONG" else ((entry-position["tp2"])/entry*100)
                        risk=abs(entry-position["stop"])
                        reward=abs(position["tp2"]-entry)
                        rr=reward/risk if risk else 0
                        send(f"🏆 TP HIT — {symbol}\n\n{'🟢' if side=='LONG' else '🔴'} {side}\n✅ TP hit\n\n📈 Total Profit: +{move:.2f}%\n⚖️ Final R:R: 1:{rr:.2f}\n\n🟢 TRADE CLOSED")
                    elif event=="SL":
                        position["closed"]=True
                        loss=(abs(entry-position["stop"])/entry*100) if entry else 0
                        send(f"🛑 STOP LOSS HIT — {symbol}\n\n{'🟢' if side=='LONG' else '🔴'} {side}\n📍 Entry: {entry:.8g}\n🛑 SL: {position['stop']:.8g} ❌\n\n📉 Loss: -{loss:.2f}%\n\n🔴 TRADE CLOSED")
                position["last_checked"]=bar["time"]; changed=True
                if position.get("closed"): break
        except Exception: LOG.exception("Signal monitoring failed: %s",position.get("symbol"))
    return changed

def run_cycle(symbols):
    state,state_sha=load_signal_state()
    changed=deduplicate_active_signals(state)
    changed=monitor_open_signals(state) or changed
    blocked,headlines,healthy=news_gate()
    if blocked:
        LOG.warning("News risk warning only; continuing scan. healthy feeds=%s; headlines=%s",healthy,headlines or "unavailable")
    for symbol in symbols:
        try:
            if has_active_signal(state,symbol):
                LOG.info("Duplicate signal suppressed; an open signal already exists: %s",symbol)
                continue
            s=scan(symbol)
            if s:
                delivered=send(format_signal(s))
                if delivered:
                    key=f"{symbol}:{s.side}:{int(time.time())}"
                    state[key]={"symbol":symbol,"side":s.side,"entry":s.entry,"stop":s.stop,"tp1":s.tp1,"tp2":s.tp2,"entered":False,"tp1_hit":False,"tp2_hit":False,"closed":False,"last_checked":int(time.time()//900*900)-900}
                    changed=True
                    LOG.info("Telegram signal delivered and monitoring started: %s %s",symbol,s.side)
                else: LOG.error("Signal NOT delivered to Telegram: %s %s",symbol,s.side)
            else: LOG.info("No setup: %s",symbol)
        except Exception: LOG.exception("Scan failed: %s",symbol)
    if changed: save_signal_state(state,state_sha)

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

    changed=False
    for key,position in list(state.items()):
        if position.get("closed"): continue
        try:
            bars=candles(position["symbol"],"15min",900,limit=100)
            for bar in bars:
                if bar["time"]<=position["last_checked"]: continue
                for event in candle_event(position,bar):
                    symbol=position["symbol"].replace("-", "/")
                    side=position["side"]
                    entry=position["entry"]
                    if event=="ENTRY":
                        position["entered"]=True
                        direction="🟢 LONG ACTIVE" if side=="LONG" else "🔴 SHORT ACTIVE"
                        send(f"➕ ENTRY EXECUTED — {symbol}\n\n📍 Entry: {entry:.8g}\n{direction}\n\n🎯 TP1: {position['tp1']:.8g}\n🎯 TP2: {position['tp2']:.8g}\n🛑 SL: {position['stop']:.8g}")
                    elif event=="TP1":
                        position["tp1_hit"]=True
                        move=((position["tp1"]-entry)/entry*100) if side=="LONG" else ((entry-position["tp1"])/entry*100)
                        send(f"🏆 TP1 HIT — {symbol}\n\n{'🟢' if side=='LONG' else '🔴'} {side}\n✅ TP1 hit\n\n📈 Price Move: +{move:.2f}%")
                    elif event=="TP2":
                        position["tp2_hit"]=True; position["closed"]=True
                        move=((position["tp2"]-entry)/entry*100) if side=="LONG" else ((entry-position["tp2"])/entry*100)
                        risk=abs(entry-position["stop"])
                        reward=abs(position["tp2"]-entry)
                        rr=reward/risk if risk else 0
                        send(f"🏆 TP HIT — {symbol}\n\n{'🟢' if side=='LONG' else '🔴'} {side}\n✅ TP hit\n\n📈 Total Profit: +{move:.2f}%\n⚖️ Final R:R: 1:{rr:.2f}\n\n🟢 TRADE CLOSED")
                    elif event=="SL":
                        position["closed"]=True
                        loss=(abs(entry-position["stop"])/entry*100) if entry else 0
                        send(f"🛑 STOP LOSS HIT — {symbol}\n\n{'🟢' if side=='LONG' else '🔴'} {side}\n📍 Entry: {entry:.8g}\n🛑 SL: {position['stop']:.8g} ❌\n\n📉 Loss: -{loss:.2f}%\n\n🔴 TRADE CLOSED")
                position["last_checked"]=bar["time"]; changed=True
                if position.get("closed"): break
        except Exception: LOG.exception("Signal monitoring failed: %s",position.get("symbol"))
    return changed

def run_cycle(symbols):
    state,state_sha=load_signal_state()
    changed=monitor_open_signals(state)
    blocked,headlines,healthy=news_gate()
    if blocked:
        LOG.warning("News risk warning only; continuing scan. healthy feeds=%s; headlines=%s",healthy,headlines or "unavailable")
    for symbol in symbols:
        try:
            s=scan(symbol)
            if s:
                delivered=send(format_signal(s))
                if delivered:
                    key=f"{symbol}:{s.side}:{int(time.time())}"
                    state[key]={"symbol":symbol,"side":s.side,"entry":s.entry,"stop":s.stop,"tp1":s.tp1,"tp2":s.tp2,"entered":False,"tp1_hit":False,"tp2_hit":False,"closed":False,"last_checked":int(time.time()//900*900)-900}
                    changed=True
                    LOG.info("Telegram signal delivered and monitoring started: %s %s",symbol,s.side)
                else: LOG.error("Signal NOT delivered to Telegram: %s %s",symbol,s.side)
            else: LOG.info("No setup: %s",symbol)
        except Exception: LOG.exception("Scan failed: %s",symbol)
    if changed: save_signal_state(state,state_sha)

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
