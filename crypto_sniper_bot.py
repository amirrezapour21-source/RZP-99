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

MIN_LISTING_AGE_DAYS=30
MAX_SPREAD_PCT_DEFAULT=0.12
ENTRY_TTL_SECONDS=4*15*60
MIN_TARGET_GAP_R=0.5
MAX_TP1_R=5.0
MAX_TP2_R=8.0

def has_minimum_listing_history(symbol, now=None):
    """Reject markets without at least 30 days of daily candle history."""
    now=int(now or time.time())
    cutoff=now-MIN_LISTING_AGE_DAYS*86400
    history=candles(symbol,"1day",86400,limit=35)
    if len(history)<MIN_LISTING_AGE_DAYS:
        return False
    return history[0]["time"]<=cutoff

def ticker_spread_pct(item):
    """Calculate the current top-of-book spread from KuCoin allTickers."""
    try:
        bid=float(item.get("buy") or 0)
        ask=float(item.get("sell") or 0)
    except (TypeError,ValueError):
        return None
    if bid<=0 or ask<bid:
        return None
    mid=(bid+ask)/2
    return (ask-bid)/mid*100 if mid>0 else None

def active_symbols(limit=40):
    """Select the 40 highest-turnover eligible USDT markets, excluding listings under 30 days."""
    tickers=api(f"{API}/api/v1/market/allTickers").get("ticker",[])
    excluded=("2L","2S","3L","3S","5L","5S","UP","DOWN","BULL","BEAR")
    non_crypto_bases={"USDC","USDE","DAI","TUSD","FDUSD","PYUSD","USDD","USD1","USDG","EURC","EUR","NVDAX","NVDAON","QQQX","SPYX","SNDKX"}
    ranked=[]
    max_spread=float(os.getenv("MAX_SPREAD_PCT",str(MAX_SPREAD_PCT_DEFAULT)))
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
        spread=ticker_spread_pct(item)
        if spread is None or spread>max_spread:
            LOG.info("Rejected %s: spread unavailable or above %.3f%%",symbol,max_spread)
            continue
        if turnover>0:
            ranked.append((turnover,symbol,spread))
    ranked.sort(reverse=True)
    selected=[]
    target=max(1,int(limit))
    # Check a wider liquidity-ranked pool so new listings do not reduce the
    # eligible universe below 40 when older, liquid markets are available.
    for _,symbol,_ in ranked[:target*3]:
        try:
            if has_minimum_listing_history(symbol):
                selected.append(symbol)
                if len(selected)>=target:
                    break
            else:
                LOG.info("Rejected %s: market has less than %s days of history",symbol,MIN_LISTING_AGE_DAYS)
        except Exception as exc:
            LOG.warning("Rejected %s: listing-age check unavailable: %s",symbol,exc)
    LOG.info("Eligible high-volume USDT markets: %s/%s (minimum age: %s days; max spread: %.3f%%)",len(selected),target,MIN_LISTING_AGE_DAYS,max_spread)
    return selected

def signal_entry_expired(position, candle_time):
    """Expire a pending entry once one hour has passed since signal creation."""
    if position.get("entered"):
        return False
    created_at=int(position.get("created_at") or 0)
    return created_at>0 and candle_time>=created_at+ENTRY_TTL_SECONDS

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
    score:float=0.0

MAX_SIGNALS_PER_UTC_DAY=5
MAX_ACTIVE_POSITIONS_PER_SIDE=2
MAX_DAILY_STOP_LOSSES=2
SPIKE_RANGE_ATR=1.8
MAX_EMA_EXTENSION_ATR=1.5

def market_regime():
    """Only permit trades when BTC daily and 4H trend agree and have directional slope."""
    d1=candles("BTC-USDT","1day",86400,limit=80)
    h4=candles("BTC-USDT","4hour",14400,limit=100)
    if len(d1)<55 or len(h4)<55:
        LOG.warning("Market regime unavailable: insufficient BTC higher-timeframe history")
        return None
    def direction(bars):
        closes=[x["close"] for x in bars]
        fast,slow=ema(closes,20),ema(closes,50)
        prior_fast=ema(closes[:-3],20)
        if fast>slow and closes[-1]>fast and fast>prior_fast: return "LONG"
        if fast<slow and closes[-1]<fast and fast<prior_fast: return "SHORT"
        return None
    daily=direction(d1); four_hour=direction(h4)
    if daily is None or daily!=four_hour:
        LOG.info("No trade: BTC daily and 4H regimes are not aligned (D1=%s, H4=%s)",daily,four_hour)
        return None
    return daily

def atr_value(bars, period=20):
    if len(bars)<period+1: return None
    ranges=[]
    for i in range(1,len(bars)):
        c=bars[i]; prev=bars[i-1]["close"]
        ranges.append(max(c["high"]-c["low"],abs(c["high"]-prev),abs(c["low"]-prev)))
    return sum(ranges[-period:])/period

def spike_guard(bars, side):
    """Reject fresh spike candles and never fade a recent high-range impulse."""
    if len(bars)<25: return False
    atr=atr_value(bars[:-1],20)
    if not atr or atr<=0: return False
    last=bars[-1]
    if last["high"]-last["low"]>=SPIKE_RANGE_ATR*atr or abs(last["close"]-last["open"])>=1.3*atr:
        LOG.info("Rejected: fresh volatility spike; no entry against/into spike")
        return False
    for c in bars[-3:-1]:
        if c["high"]-c["low"]>=SPIKE_RANGE_ATR*atr:
            impulse="LONG" if c["close"]>c["open"] else "SHORT"
            LOG.info("Rejected: post-spike cooldown (%s impulse; candidate %s)",impulse,side)
            return False
    closes=[x["close"] for x in bars]
    if abs(last["close"]-ema(closes,20))>MAX_EMA_EXTENSION_ATR*atr:
        LOG.info("Rejected: price is extended from 1H mean; late-trend entry")
        return False
    return True

def supply_demand_retest(h4, side):
    """Find a fresh 4H supply/demand base and require a first retest reaction."""
    if len(h4)<30 or side not in ("LONG","SHORT"):
        return None
    atr=atr_value(h4[:-1],20)
    if not atr or atr<=0:
        return None
    tolerance=0.15*atr
    last=h4[-1]
    first=max(22,len(h4)-35)
    for departure_idx in range(len(h4)-2,first-1,-1):
        base=h4[departure_idx-2:departure_idx]
        departure=h4[departure_idx]
        if len(base)!=2:
            continue
        base_high=max(x["high"] for x in base)
        base_low=min(x["low"] for x in base)
        if base_high-base_low>1.2*atr:
            continue
        body=departure["close"]-departure["open"]
        if side=="LONG":
            if body<atr or departure["close"]<=base_high:
                continue
            zone={"low":base_low,
                  "high":max(max(x["open"],x["close"]) for x in base),
                  "type":"DEMAND"}
        else:
            if body>-atr or departure["close"]>=base_low:
                continue
            zone={"low":min(min(x["open"],x["close"]) for x in base),
                  "high":base_high,"type":"SUPPLY"}
        if zone["high"]<=zone["low"]:
            continue
        revisited=any(candle["low"]<=zone["high"] and candle["high"]>=zone["low"]
                      for candle in h4[departure_idx+1:-1])
        if revisited:
            continue
        touched=last["low"]<=zone["high"]+tolerance and last["high"]>=zone["low"]
        reaction=(last["close"]>zone["high"] and last["close"]>last["open"]) if side=="LONG" else (
            last["close"]<zone["low"] and last["close"]<last["open"])
        if touched and reaction:
            zone["departure_index"]=departure_idx
            return zone
    return None


def structure_targets(h1, side, entry, risk):
    """Return two distinct, practical 1H swing-liquidity targets or None.

    Both targets must be real pivots in the trade direction. TP1 must be
    between 2R and 5R; TP2 must be no farther than 8R and at least 0.5R
    beyond TP1. No synthetic R-multiple fallback is permitted.
    """
    if risk<=0 or side not in ("LONG","SHORT"):
        return None
    levels=[]
    for i in range(2,len(h1)-2):
        window=h1[i-2:i+3]
        if side=="LONG":
            level=h1[i]["high"]
            is_swing=level>=max(x["high"] for x in window)
            is_ahead=level>entry
            distance_r=(level-entry)/risk
        else:
            level=h1[i]["low"]
            is_swing=level<=min(x["low"] for x in window)
            is_ahead=level<entry
            distance_r=(entry-level)/risk
        if is_swing and is_ahead and 2.0<=distance_r<=MAX_TP2_R:
            levels.append(level)
    levels=sorted(set(levels),reverse=(side=="SHORT"))
    if not levels:
        return None
    tp1=levels[0]
    tp1_r=abs(tp1-entry)/risk
    if not 2.0<=tp1_r<=MAX_TP1_R:
        return None
    min_gap=MIN_TARGET_GAP_R*risk
    farther=[x for x in levels[1:]
             if (x-tp1)>=min_gap if side=="LONG"] if side=="LONG" else [
                 x for x in levels[1:] if (tp1-x)>=min_gap]
    if not farther:
        return None
    tp2=farther[0]
    tp2_r=abs(tp2-entry)/risk
    if tp2_r>MAX_TP2_R:
        return None
    if side=="LONG" and not (entry<tp1<tp2):
        return None
    if side=="SHORT" and not (entry>tp1>tp2):
        return None
    return tp1,tp2,tp1_r

def liquidity_sweep_reclaim(h1, side):
    """Require a stop-hunt through a repeatedly tested 1H liquidity pool, then reclaim."""
    if len(h1)<35 or side not in ("LONG","SHORT"):
        return None
    atr=atr_value(h1[:-1],20)
    if not atr or atr<=0:
        return None
    history=h1[-31:-1]
    pivots=[]
    for i in range(2,len(history)-2):
        level=history[i]["high"] if side=="SHORT" else history[i]["low"]
        is_pivot=(level>max(x["high"] for k,x in enumerate(history[i-2:i+3]) if k!=2)) if side=="SHORT" else (
            level<min(x["low"] for k,x in enumerate(history[i-2:i+3]) if k!=2))
        if is_pivot:
            pivots.append(level)
    tolerance=0.12*atr
    pools=[]
    for level in pivots:
        cluster=[x for x in pivots if abs(x-level)<=tolerance]
        if len(cluster)>=2:
            pools.append(sum(cluster)/len(cluster))
    if not pools:
        return None
    pool_level=max(pools) if side=="SHORT" else min(pools)
    last=h1[-1]
    swept=(last["high"]>pool_level+0.03*atr and last["close"]<pool_level and
           last["close"]<last["open"]) if side=="SHORT" else (
           last["low"]<pool_level-0.03*atr and last["close"]>pool_level and
           last["close"]>last["open"])
    return {"level":pool_level,"extreme":last["high"] if side=="SHORT" else last["low"]} if swept else None


def structure_break_retest(bars, side, after_time):
    """Require post-sweep structure break, retest of the broken level, then continuation."""
    post=[b for b in bars if b["time"]>=after_time]
    prior=[b for b in bars if b["time"]<after_time]
    if len(prior)<8 or len(post)<3:
        return False
    atr=atr_value(bars,20)
    if not atr or atr<=0:
        return False
    tolerance=0.12*atr
    # Use the most recent confirmed structure level before the liquidity sweep.
    reference=prior[-12:]
    level=max(x["high"] for x in reference) if side=="LONG" else min(x["low"] for x in reference)
    for i in range(len(post)-2):
        brk=post[i]
        broke=brk["close"]>level if side=="LONG" else brk["close"]<level
        if not broke:
            continue
        for j in range(i+1,len(post)-1):
            retest=post[j]
            touched=(retest["low"]<=level+tolerance and retest["low"]>=level-tolerance and
                     retest["close"]>level) if side=="LONG" else (
                     retest["high"]>=level-tolerance and retest["high"]<=level+tolerance and
                     retest["close"]<level)
            directional=(retest["close"]>retest["open"]) if side=="LONG" else (
                retest["close"]<retest["open"])
            if not (touched and directional):
                continue
            confirm=post[-1]
            continued=(confirm["close"]>retest["high"] and confirm["close"]>confirm["open"]) if side=="LONG" else (
                confirm["close"]<retest["low"] and confirm["close"]<confirm["open"])
            if continued:
                return True
    return False


def scan(symbol, allowed_side=None):
    """HTF-aligned liquidity sweep/reclaim with 15m structure and volume confirmation."""
    d1=candles(symbol,"1day",86400,limit=80)
    h4=candles(symbol,"4hour",14400,limit=100)
    h1=candles(symbol,"1hour",3600,limit=100)
    m15=candles(symbol,"15min",900,limit=100)
    if min(len(d1),len(h4),len(h1),len(m15))<55:
        LOG.info("Rejected %s: insufficient multi-timeframe history",symbol)
        return None
    def aligned_direction(bars):
        closes=[x["close"] for x in bars]
        fast,slow=ema(closes,20),ema(closes,50)
        prior_fast=ema(closes[:-3],20)
        if fast>slow and closes[-1]>fast and fast>prior_fast: return "LONG"
        if fast<slow and closes[-1]<fast and fast<prior_fast: return "SHORT"
        return None
    daily=aligned_direction(d1); four_hour=aligned_direction(h4); hourly=aligned_direction(h1)
    if not daily or daily!=four_hour or daily!=hourly or daily!=allowed_side:
        LOG.info("Rejected %s: D1/H4/H1 trend not aligned with BTC regime",symbol)
        return None
    side=daily
    if not spike_guard(h1,side) or not spike_guard(h4,side):
        LOG.info("Rejected %s: spike/late-trend protection",symbol)
        return None

    zone=supply_demand_retest(h4,side)
    if zone is None:
        LOG.info("Rejected %s: no fresh 4H %s zone first-retest reaction",symbol, "demand" if side=="LONG" else "supply")
        return None
    LOG.info("%s confirmed 4H %s zone: %.8g-%.8g",symbol,zone["type"],zone["low"],zone["high"])

    # First require a genuine stop-hunt through a repeatedly tested 1H liquidity pool.
    sweep=liquidity_sweep_reclaim(h1,side)
    if sweep is None:
        LOG.info("Rejected %s: no 1H equal-high/low liquidity sweep and reclaim",symbol)
        return None

    # Then require the full sequence: 15m structure break -> retest -> continuation.
    if not structure_break_retest(m15,side,sweep_time:=h1[-1]["time"]+3600):
        LOG.info("Rejected %s: no post-sweep 15m break/retest/continuation sequence",symbol)
        return None
    last=m15[-1]
    prior_volumes=[x["volume"] for x in m15[-21:-1]]
    median_volume=sorted(prior_volumes)[len(prior_volumes)//2] if prior_volumes else 0
    if median_volume<=0 or last["volume"]<1.1*median_volume:
        LOG.info("Rejected %s: continuation volume below 1.1x median",symbol)
        return None
    sweep_extreme=sweep["extreme"]

    entry=last["close"]; m15_atr=atr_value(m15,20)
    if not m15_atr: return None
    buffer=0.15*m15_atr
    stop=sweep_extreme-buffer if side=="LONG" else sweep_extreme+buffer
    risk=entry-stop if side=="LONG" else stop-entry
    risk_pct=risk/entry*100 if entry else 0
    if risk<=0 or not 0.15<=risk_pct<=2.0:
        LOG.info("Rejected %s: stop distance is impractical (%.3f%%)",symbol,risk_pct)
        return None
    targets=structure_targets(h1,side,entry,risk)
    if targets is None:
        LOG.info("Rejected %s: no two real opposing liquidity targets with usable spacing",symbol)
        return None
    tp1,tp2,rr=targets
    volume_ratio=last["volume"]/median_volume
    score=50+min(volume_ratio,2.0)*10+min(rr,4.0)*5
    return Signal(symbol,side,entry,stop,tp1,tp2,rr,"HIGH",score)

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
        entry_touched=(high>=position["entry"]) if side=="LONG" else (low<=position["entry"])
        if not entry_touched:
            return []
        stop_touched=(low<=position["stop"]) if side=="LONG" else (high>=position["stop"])
        # Stop has priority when entry and stop are touched in one candle.
        if stop_touched:
            return ["ENTRY","SL"]
        # The same candle may continue through one or both targets after entry.
        tp1=(high>=position["tp1"]) if side=="LONG" else (low<=position["tp1"])
        tp2=(high>=position["tp2"]) if side=="LONG" else (low<=position["tp2"])
        events=["ENTRY"]
        if tp1: events.append("TP1")
        if tp2: events.append("TP2")
        return events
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
            if not position.get("created_at"):
                try: position["created_at"]=int(key.rsplit(":",1)[1])
                except (ValueError,IndexError): position["created_at"]=int(position.get("last_checked",0))+900
                changed=True
            bars=candles(position["symbol"],"15min",900,limit=100)
            for bar in bars:
                if bar["time"]<=position["last_checked"]: continue
                if signal_entry_expired(position,bar["time"]):
                    symbol=position["symbol"].replace("-", "/")
                    expiry_message=f"⌛ SIGNAL EXPIRED — {symbol}\n\nEntry was not reached within 1 hour. This setup is no longer active.\n\n📡 RZP-99 | SIGNAL ONLY"
                    if send(expiry_message):
                        position["closed"]=True
                        position["cancelled"]=True
                        position["close_reason"]="entry_not_reached_within_1h"
                        position["last_checked"]=bar["time"]
                        changed=True
                    else:
                        LOG.error("Signal expiry notification failed; state left unchanged: %s",symbol)
                    break
                notification_failed=False
                for event in candle_event(position,bar):
                    symbol=position["symbol"].replace("-", "/")
                    side=position["side"]
                    entry=position["entry"]
                    message=None
                    if event=="ENTRY":
                        direction="🟢 LONG ACTIVE" if side=="LONG" else "🔴 SHORT ACTIVE"
                        message=f"➕ ENTRY EXECUTED — {symbol}\n\n📍 Entry: {entry:.8g}\n{direction}\n\n🎯 TP1: {position['tp1']:.8g}\n🎯 TP2: {position['tp2']:.8g}\n🛑 SL: {position['stop']:.8g}"
                    elif event=="TP1":
                        move=((position["tp1"]-entry)/entry*100) if side=="LONG" else ((entry-position["tp1"])/entry*100)
                        message=f"🏆 TP1 HIT — {symbol}\n\n{'🟢' if side=='LONG' else '🔴'} {side}\n✅ TP1 hit\n\n📈 Price Move: +{move:.2f}%"
                    elif event=="TP2":
                        move=((position["tp2"]-entry)/entry*100) if side=="LONG" else ((entry-position["tp2"])/entry*100)
                        risk=abs(entry-position["stop"])
                        reward=abs(position["tp2"]-entry)
                        rr=reward/risk if risk else 0
                        message=f"🏆 TP HIT — {symbol}\n\n{'🟢' if side=='LONG' else '🔴'} {side}\n✅ TP hit\n\n📈 Total Profit: +{move:.2f}%\n⚖️ Final R:R: 1:{rr:.2f}\n\n🟢 TRADE CLOSED"
                    elif event=="SL":
                        loss=(abs(entry-position["stop"])/entry*100) if entry else 0
                        message=f"🛑 STOP LOSS HIT — {symbol}\n\n{'🟢' if side=='LONG' else '🔴'} {side}\n📍 Entry: {entry:.8g}\n🛑 SL: {position['stop']:.8g} ❌\n\n📉 Loss: -{loss:.2f}%\n\n🔴 TRADE CLOSED"
                    if message is not None and not send(message):
                        LOG.error("Event notification failed; candle cursor retained for retry: %s %s",symbol,event)
                        notification_failed=True
                        break
                    if event=="ENTRY": position["entered"]=True; changed=True
                    elif event=="TP1": position["tp1_hit"]=True; changed=True
                    elif event=="TP2":
                        position["tp2_hit"]=True; position["closed"]=True
                        position["close_reason"]="take_profit_2"; position["closed_at"]=bar["time"]; changed=True
                    elif event=="SL":
                        position["closed"]=True; position["close_reason"]="stop_loss"
                        position["closed_at"]=bar["time"]; changed=True
                if notification_failed:
                    # Do not advance the candle cursor; retry this exact event next cycle.
                    break
                position["last_checked"]=bar["time"]; changed=True
                if position.get("closed"): break
        except Exception: LOG.exception("Signal monitoring failed: %s",position.get("symbol"))
    return changed


def send_pending_cancellation_notices(state):
    pending=[p for p in state.values()
             if p.get("cancelled") and p.get("cancellation_notice_pending")]
    if not pending:
        return False
    symbols=sorted({p.get("symbol","UNKNOWN").replace("-", "/") for p in pending})
    message=("⚠️ INVALID SIGNALS CANCELLED\n\n"
             +", ".join(symbols)
             +"\n\nThe previous setups used synthetic take-profit levels and are invalid under the corrected rules. "
             "Do not use their old Entry, TP, or SL levels.\n\n📡 RZP-99 | SIGNAL ONLY")
    try:
        if send(message):
            for position in pending:
                position["cancellation_notice_pending"]=False
                position["cancellation_notice_sent"]=True
            return True
    except Exception:
        LOG.exception("Consolidated cancellation notice failed; will retry")
    return False

def daily_signal_count(state, now=None):
    """Count all signals issued on the current UTC day, including closed signals."""
    now=int(now or time.time())
    today=datetime.fromtimestamp(now,timezone.utc).date()
    return sum(1 for p in state.values()
               if p.get("symbol") and int(p.get("created_at") or 0)>0
               and datetime.fromtimestamp(int(p["created_at"]),timezone.utc).date()==today)

def active_position_count(state, side):
    """Count all pending and entered, non-closed positions in one direction."""
    return sum(1 for p in state.values()
               if not p.get("closed") and p.get("side")==side)


def daily_stop_loss_count(state, now=None):
    """Count today's confirmed stop-outs, including legacy records without close_reason."""
    now=int(now or time.time())
    today=datetime.fromtimestamp(now,timezone.utc).date()
    count=0
    for p in state.values():
        if not p.get("symbol") or not p.get("closed") or not p.get("entered"):
            continue
        # Older state records predate explicit close metadata. TP2 closes are
        # identifiable by tp2_hit; cancelled pending signals are not losses.
        is_stop=(p.get("close_reason")=="stop_loss" or
                 (not p.get("close_reason") and not p.get("tp2_hit") and not p.get("cancelled")))
        if not is_stop:
            continue
        stamp=int(p.get("closed_at") or p.get("last_checked") or p.get("created_at") or 0)
        if stamp>0 and datetime.fromtimestamp(stamp,timezone.utc).date()==today:
            count+=1
    return count


def run_cycle(symbols):
    state,state_sha=load_signal_state()
    changed=deduplicate_active_signals(state)
    changed=send_pending_cancellation_notices(state) or changed
    changed=monitor_open_signals(state) or changed
    blocked,headlines,healthy=news_gate()
    if blocked:
        LOG.warning("News risk warning only; continuing scan. healthy feeds=%s; headlines=%s",healthy,headlines or "unavailable")

    issued=daily_signal_count(state)
    slots=max(0,MAX_SIGNALS_PER_UTC_DAY-issued)
    losses=daily_stop_loss_count(state)
    LOG.info("Daily signal limit: %s/%s already issued; remaining slots=%s",issued,MAX_SIGNALS_PER_UTC_DAY,slots)
    LOG.info("Daily stop-loss circuit breaker: %s/%s",losses,MAX_DAILY_STOP_LOSSES)
    if losses>=MAX_DAILY_STOP_LOSSES:
        LOG.warning("New signals blocked for the rest of this UTC day after %s stop-losses",losses)
    elif slots:
        regime=market_regime()
        if regime is None:
            LOG.info("No signals: BTC market regime is mixed/flat; waiting for alignment")
        else:
            active_same_side=active_position_count(state,regime)
            side_slots=max(0,MAX_ACTIVE_POSITIONS_PER_SIDE-active_same_side)
            LOG.info("BTC regime confirmed: %s; active same-side positions=%s/%s; scanning markets",regime,active_same_side,MAX_ACTIVE_POSITIONS_PER_SIDE)
            if side_slots<=0:
                LOG.warning("New %s signals blocked: same-direction exposure cap reached",regime)
            candidates=[]
            for symbol in symbols:
                try:
                    if has_active_signal(state,symbol):
                        LOG.info("Duplicate signal suppressed: %s",symbol)
                        continue
                    s=scan(symbol,allowed_side=regime)
                    if s: candidates.append(s)
                except Exception:
                    LOG.exception("Scan failed: %s",symbol)
            candidates.sort(key=lambda x:x.score,reverse=True)
            selected=candidates[:min(slots,side_slots)]
            LOG.info("Qualified candidates=%s; selected best=%s (daily slots=%s, same-side capacity=%s)",len(candidates),len(selected),slots,side_slots)
            for s in selected:
                if send(format_signal(s)):
                    created=int(time.time())
                    key=f"{s.symbol}:{s.side}:{created}"
                    state[key]={"symbol":s.symbol,"side":s.side,"entry":s.entry,"stop":s.stop,
                      "tp1":s.tp1,"tp2":s.tp2,"entered":False,"tp1_hit":False,"tp2_hit":False,
                      "closed":False,"created_at":created,"last_checked":int(created//900*900)}
                    changed=True
                    LOG.info("Top-ranked signal delivered: %s %s score=%.1f",s.symbol,s.side,s.score)
                else:
                    LOG.error("Signal NOT delivered to Telegram: %s %s",s.symbol,s.side)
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
    LOG.info("RZP-99 Crypto Sniper starting; signal-only mode; eligible top-volume USDT markets=%s; minimum market age=%s days",len(symbols),MIN_LISTING_AGE_DAYS)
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
