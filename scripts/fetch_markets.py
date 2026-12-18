#!/usr/bin/env python3
"""Fetch free market data (Yahoo chart API, thetrading.tools breadth, CNBC/MarketWatch RSS)
and write data.json for the static dashboard. No API key. Partial failures keep last good data."""
import json, math, os, re, sys, time, urllib.request, urllib.parse
from datetime import datetime, timezone
import xml.etree.ElementTree as ET

UA = {"User-Agent": "Mozilla/5.0 (stock-market-dashboard; personal use)"}
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "markets-data.json")

GROUPS = {
 "indices": [("^GSPC","S&P 500"),("^IXIC","Nasdaq Composite"),("^DJI","Dow Jones"),("^RUT","Russell 2000"),("^VIX","VIX (fear index)")],
 "sectors": [("XLK","Technology"),("XLF","Financials"),("XLE","Energy"),("XLV","Health Care"),("XLY","Consumer Discretionary"),("XLP","Consumer Staples"),("XLI","Industrials"),("XLB","Materials"),("XLU","Utilities"),("XLRE","Real Estate"),("XLC","Communication")],
 "futures": [("ES=F","S&P 500 futures"),("NQ=F","Nasdaq futures"),("YM=F","Dow futures"),("RTY=F","Russell futures"),("CL=F","Crude oil WTI"),("GC=F","Gold"),("SI=F","Silver"),("NG=F","Natural gas"),("ZN=F","10-Year Treasury futures")],
 "etfs": [("SPY","S&P 500 ETF"),("QQQ","Nasdaq-100 ETF"),("DIA","Dow ETF"),("IWM","Russell 2000 ETF"),("GLD","Gold ETF"),("SLV","Silver ETF"),("USO","Oil ETF"),("TLT","20Y+ Treasury ETF"),("HYG","High-yield bond ETF"),("LQD","Investment-grade bond ETF"),("RSP","Equal-weight S&P ETF"),("ARKK","Innovation ETF")],
 "macro": [("DX-Y.NYB","US Dollar Index"),("EURUSD=X","Euro / USD"),("USDJPY=X","USD / Yen"),("BTC-USD","Bitcoin"),("ETH-USD","Ethereum"),("^TNX","10Y Treasury yield %"),("^FVX","5Y Treasury yield %"),("^TYX","30Y Treasury yield %"),("^IRX","13-week T-bill yield %")],
 "world": [("^FTSE","FTSE 100 (UK)"),("^GDAXI","DAX (Germany)"),("^FCHI","CAC 40 (France)"),("^N225","Nikkei 225 (Japan)"),("^HSI","Hang Seng (Hong Kong)"),("000001.SS","Shanghai Composite"),("^BSESN","Sensex (India)"),("^STOXX50E","Euro Stoxx 50")],
 "fxcmd": [("GBPUSD=X","GBP / USD"),("BZ=F","Brent crude"),("HG=F","Copper"),("2YY=F","2-Year Treasury yield (futures-implied)"),("AUDUSD=X","AUD / USD"),("USDCAD=X","USD / CAD")],
 "stocks": [(s,s) for s in "AAPL MSFT NVDA AMZN GOOGL META AVGO BRK-B JPM LLY V MA UNH XOM COST HD PG JNJ ABBV BAC CRM NFLX AMD TSLA WMT ORCL CVX PEP KO MRK".split()],
}

def fetch(url, timeout=25, tries=3):
    last=None
    for i in range(tries):
        try:
            req=urllib.request.Request(url,headers=UA)
            with urllib.request.urlopen(req,timeout=timeout) as r: return r.read()
        except Exception as e:
            last=e; time.sleep(2*(i+1))
    raise last

def yahoo(sym):
    url="https://query1.finance.yahoo.com/v8/finance/chart/"+urllib.parse.quote(sym,safe="")+"?range=1y&interval=1d"
    d=json.loads(fetch(url))
    res=d["chart"]["result"][0]; meta=res["meta"]; q=res["indicators"]["quote"][0]
    ts=res.get("timestamp") or []
    rows=[]
    for i,t in enumerate(ts):
        c=q["close"][i]
        if c is None: continue
        rows.append({"t":t,"o":q["open"][i],"h":q["high"][i],"l":q["low"][i],"c":c,"v":q["volume"][i] or 0})
    return meta,rows

def pct(a,b): return None if not a or not b else (a/b-1)*100
def sma(vals,n): return sum(vals[-n:])/n if len(vals)>=n else None
def rsi(closes,n=14):
    if len(closes)<=n: return None
    gains=losses=0.0
    for i in range(-n,0):
        d=closes[i]-closes[i-1]
        gains+=max(d,0); losses+=max(-d,0)
    if losses==0: return 100.0
    rs=(gains/n)/(losses/n); return 100-100/(1+rs)

def metrics(sym,name,meta,rows):
    closes=[r["c"] for r in rows]; vols=[r["v"] for r in rows]
    price=meta.get("regularMarketPrice") or closes[-1]
    if abs(price-closes[-1])/closes[-1]>0.0001: closes=closes+[price]
    def chg(n): return pct(closes[-1],closes[-1-n]) if len(closes)>n else None
    avgvol=sum(vols[-21:-1])/20 if len(vols)>21 else (sum(vols)/len(vols) if vols else 0)
    up=down=0.0
    for i in range(max(1,len(rows)-20),len(rows)):
        if closes[i]>closes[i-1]: up+=vols[i]
        elif closes[i]<closes[i-1]: down+=vols[i]
    buy_share=up/(up+down)*100 if up+down else None
    daily=[abs(pct(closes[i],closes[i-1]) or 0) for i in range(max(1,len(closes)-20),len(closes))]
    avg_move=sum(daily)/len(daily) if daily else None
    vel5=chg(5); velocity=(vel5/5)/avg_move if vel5 is not None and avg_move else None
    ma50,ma200=sma(closes,50),sma(closes,200)
    hist=[[r["t"],round(r["c"],4)] for r in rows[-130:]]
    return {"symbol":sym,"name":name,"price":price,
      "day":chg(1),
      "week":chg(5),"month":chg(21),"qtr":chg(63),
      "volume":meta.get("regularMarketVolume") or (vols[-1] if vols else None),
      "avgVolume":round(avgvol) if avgvol else None,
      "volVsAvg":(vols[-1]/avgvol if avgvol and vols else None),
      "buyShare":buy_share,"velocity":velocity,"rsi":rsi(closes),
      "ma50dist":pct(price,ma50),"ma200dist":pct(price,ma200),
      "hi52":meta.get("fiftyTwoWeekHigh"),"lo52":meta.get("fiftyTwoWeekLow"),
      "fromHi52":pct(price,meta.get("fiftyTwoWeekHigh")),
      "marketTime":meta.get("regularMarketTime"),"history":hist,
      "closes":[round(c,4) for c in closes]}

def clamp(x,a=0,b=100): return max(a,min(b,x))
def score_map(x,lo,hi):  # linear lo->0 hi->100
    return None if x is None else clamp((x-lo)/(hi-lo)*100)

def breadth_and_fear(inst):
    """Fear & Greed style components. Sources: Yahoo history + thetrading.tools (attributed)."""
    comps=[]
    sp=inst.get("^GSPC"); vix=inst.get("^VIX")
    if sp and len(sp["closes"])>=125:
        ma125=sum(sp["closes"][-125:])/125; dist=pct(sp["price"],ma125)
        series=[]
        cl=sp["closes"]
        for i in range(124,len(cl)): series.append([sp["history"][i-(len(cl)-len(sp["history"]))][0] if i-(len(cl)-len(sp["history"]))>=0 else None, round(pct(cl[i],sum(cl[i-124:i+1])/125),2)])
        comps.append({"id":"momentum","title":"Market momentum","sub":"S&P 500 vs its 125-day average",
          "value":f"{dist:+.1f}% vs 125-day average","score":score_map(dist,-8,8),"series":series[-130:],
          "meaning":"When the S&P 500 sits well above its 125-day average trend, investors have been buying confidently (greed). Below it means the trend is down and fear is in charge.",
          "source":"Computed from Yahoo Finance history"})
    if vix and len(vix["closes"])>=50:
        ma50=sum(vix["closes"][-50:])/50; dist=pct(vix["price"],ma50)
        cl=vix["closes"]; series=[]
        off=len(cl)-len(vix["history"])
        for i in range(49,len(cl)):
            j=i-off
            series.append([vix["history"][j][0] if 0<=j<len(vix["history"]) else None, round(pct(cl[i],sum(cl[i-49:i+1])/50),2)])
        comps.append({"id":"volatility","title":"Market volatility","sub":"VIX vs its 50-day average",
          "value":f"VIX {vix['price']:.1f} ({dist:+.1f}% vs 50-day avg)","score":score_map(-dist,-40,40),"series":series[-130:],
          "meaning":"The VIX measures expected market swings (the 'fear index'). VIX far above its average = investors paying up for protection = fear. VIX low and calm = greed.",
          "source":"Computed from Yahoo Finance history"})
    # thetrading.tools breadth datasets
    def tt(path):
        return json.loads(fetch("https://www.thetrading.tools/data/"+path,timeout=40))["data"]
    try:
        nh=tt("market_breadth/nh_nl.json"); last=nh[-1]
        net=last["nyse_new_highs"]-last["nyse_new_lows"]
        series=[[int(datetime.fromisoformat(r["date"]).replace(tzinfo=timezone.utc).timestamp()), r["nyse_new_highs"]-r["nyse_new_lows"]] for r in nh[-130:]]
        comps.append({"id":"strength","title":"Stock price strength","sub":"NYSE new 52-week highs minus lows",
          "value":f"{last['nyse_new_highs']} highs vs {last['nyse_new_lows']} lows (net {net:+d})","score":score_map(net,-150,150),"series":series,
          "meaning":"More stocks making new 52-week highs than lows means strength is broad (greed). Many new lows means damage under the surface, even if the index looks fine (fear).",
          "source":"thetrading.tools breadth data (free, attributed)"})
    except Exception as e: print("nh_nl failed",e,file=sys.stderr)
    try:
        mc=tt("market_breadth/hindenburg_omen.json"); last=mc[-1]
        series=[[int(datetime.fromisoformat(r["date"]).replace(tzinfo=timezone.utc).timestamp()), r["nyse_summation"]] for r in mc[-130:] if r.get("nyse_summation") is not None]
        # score by summation level vs its own recent range (percentile over last year)
        vals=[r["nyse_summation"] for r in mc[-252:] if r.get("nyse_summation") is not None]
        pctile=sum(1 for v in vals if v<last["nyse_summation"])/len(vals)*100 if vals else None
        comps.append({"id":"breadth","title":"Stock price breadth","sub":"McClellan Summation Index (NYSE)",
          "value":f"Summation {last['nyse_summation']:.0f} · oscillator {last['nyse_oscillator']:+.1f}","score":pctile,"series":series,
          "meaning":"The McClellan Summation Index adds up, day after day, whether more NYSE stocks rose or fell (volume-weighted breadth family). Rising = more stocks joining the move (greed); falling = fewer stocks carrying the market (fear). Note: free source gives the advance/decline summation; the pure volume version is paid data.",
          "source":"thetrading.tools breadth data (free, attributed)"})
    except Exception as e: print("mcclellan failed",e,file=sys.stderr)
    try:
        pc=tt("options_oi/spy_putcall.json")
        ratios=[r["pc_ratio"] for r in pc]
        series=[]
        for i in range(4,len(pc)):
            series.append([int(datetime.fromisoformat(pc[i]["date"]).replace(tzinfo=timezone.utc).timestamp()), round(sum(ratios[i-4:i+1])/5,3)])
        avg5=series[-1][1]
        comps.append({"id":"putcall","title":"Put / call options","sub":"5-day average put/call ratio (SPY options)",
          "value":f"5-day avg {avg5:.2f} (latest day {ratios[-1]:.2f}, {pc[-1]['date']})","score":score_map(-avg5,-1.6,-0.7),"series":series[-130:],
          "meaning":"Puts are insurance against falls; calls bet on rises. A high put/call ratio means investors are buying lots of protection (fear). A low ratio means they are chasing upside (greed). SPY options used as the free proxy for the whole market.",
          "source":"thetrading.tools OCC cleared SPY options volume (free, attributed)"})
    except Exception as e: print("putcall failed",e,file=sys.stderr)
    hyg,lqd,spy,tlt=inst.get("HYG"),inst.get("LQD"),inst.get("SPY"),inst.get("TLT")
    if hyg and lqd:
        n=min(len(hyg["closes"]),len(lqd["closes"]),130)
        series=[[hyg["history"][-n+i][0], round(hyg["closes"][-n+i]/lqd["closes"][-n+i],4)] for i in range(n)]
        ch=pct(series[-1][1],series[-22][1]) if len(series)>21 else None
        comps.append({"id":"junk","title":"Junk bond demand","sub":"High-yield (HYG) vs investment-grade (LQD), 20-day",
          "value":f"HYG/LQD {ch:+.2f}% over 20 days" if ch is not None else "—","score":score_map(ch,-2,2),"series":series,
          "meaning":"Junk (high-yield) bonds are risky company debt. When investors buy them over safer bonds, they feel confident (greed). When they dump junk for safety, fear is rising.",
          "source":"Computed from Yahoo Finance history (proxy)"})
    if spy and tlt:
        s20=pct(spy["closes"][-1],spy["closes"][-21]); t20=pct(tlt["closes"][-1],tlt["closes"][-21])
        diff=s20-t20
        n=min(len(spy["closes"]),len(tlt["closes"]),130)
        series=[[spy["history"][-n+i][0], round(pct(spy["closes"][-n+i],spy["closes"][-n])/1,2)] for i in range(n)]
        comps.append({"id":"safehaven","title":"Safe-haven demand","sub":"Stocks (SPY) vs bonds (TLT), 20-day",
          "value":f"Stocks {s20:+.1f}% vs bonds {t20:+.1f}% (gap {diff:+.1f} pts)","score":score_map(diff,-6,6),"series":series,
          "meaning":"When stocks beat safe government bonds over 20 days, investors prefer risk (greed). When bonds win, money is hiding in safety (fear).",
          "source":"Computed from Yahoo Finance history (proxy)"})
    order=["momentum","strength","breadth","putcall","volatility","junk","safehaven"]
    comps.sort(key=lambda c: order.index(c["id"]) if c["id"] in order else 99)
    scores=[c["score"] for c in comps if c["score"] is not None]
    gauge=round(sum(scores)/len(scores)) if scores else None
    label=("Extreme fear" if gauge<25 else "Fear" if gauge<45 else "Neutral" if gauge<55 else "Greed" if gauge<75 else "Extreme greed") if gauge is not None else "Unavailable"
    return {"gauge":gauge,"label":label,"components":comps,
            "note":"Our Fear & Greed style gauge: average of the component scores below (0 = extreme fear, 100 = extreme greed), modelled on CNN's seven indicators with free data. Not CNN's official index."}

IMPACT_RULES=[
 (r"resign|steps down|ousted|fired|departs as (ceo|chief)",-1,72,"Leadership shock","A surprise CEO exit creates uncertainty about strategy; the stock often falls as the news spreads and analysts reassess, even if the first minutes are quiet."),
 (r"earnings beat|beats (estimates|expectations)|tops estimates|better.than.expected (earnings|profit)",1,68,"Earnings beat","Beating profit expectations usually lifts the stock and can pull its sector up as investors raise forecasts."),
 (r"earnings miss|misses (estimates|expectations)|profit warning|warns on (profit|revenue)",-1,70,"Earnings miss / warning","Missing expectations or warning on profit usually drops the stock and can drag peers down on read-across fears."),
 (r"raises (guidance|outlook|forecast)|guidance raise|upbeat outlook",1,66,"Guidance raised","Raising future guidance signals stronger demand ahead; stocks typically rise."),
 (r"cuts (guidance|outlook|forecast)|lowers (guidance|outlook)|weak outlook|guidance cut",-1,68,"Guidance cut","Cutting guidance signals weaker demand ahead; stocks typically fall."),
 (r"fed(eral reserve)? (cuts|cut) rates|rate cut|dovish",1,64,"Fed easing","Lower rates make borrowing cheaper and stocks more attractive vs bonds; markets usually rise."),
 (r"fed(eral reserve)? (hikes|raises) rates|rate hike|hawkish|higher for longer",-1,64,"Fed tightening","Higher rates raise borrowing costs and make bonds compete with stocks; markets usually fall, tech most."),
 (r"inflation (falls|cools|eases|slows)|cpi (falls|cools|below)",1,62,"Inflation cooling","Cooler inflation raises hopes of rate cuts; stocks usually rise."),
 (r"inflation (rises|jumps|hot|accelerates)|cpi (rises|above|hot)",-1,64,"Inflation hot","Hot inflation delays rate cuts and pressures valuations; stocks usually fall."),
 (r"tariff|trade war|sanctions|export controls",-1,63,"Tariffs / trade tension","Tariffs raise costs and hurt trade-exposed companies; broad market usually falls, defensives hold up better."),
 (r"\bwar\b|invasion|missile strike|military attack|ceasefire|peace deal",-1,66,"Geopolitics","Conflict news pushes investors to safety (gold, dollar, bonds) and stocks down; a ceasefire/peace deal would flip this positive."),
 (r"layoffs|job cuts|cuts jobs|workforce reduction",0,55,"Layoffs","Layoffs are mixed: cost-cutting can lift margins (stock up) but may signal weak demand (stock down). Direction depends on context."),
 (r"upgrade[sd]?|price target raised|initiates.*buy|overweight",1,58,"Analyst upgrade","Upgrades bring fresh buying from funds that follow analyst ratings; modest upward push."),
 (r"downgrade[sd]?|price target cut|underweight|sell rating",-1,58,"Analyst downgrade","Downgrades trigger selling by rating-following funds; modest downward push."),
 (r"fda approv|approval|breakthrough|record (revenue|sales|profit)",1,65,"Positive catalyst","Approvals and record results expand future revenue; stocks usually rise."),
 (r"lawsuit|investigation|probe|recall|bankruptcy|default|fraud",-1,66,"Legal / distress risk","Legal trouble, recalls or default risk create unknown costs; stocks usually fall until the size is known."),
 (r"acquir|merger|takeover|buyout",1,60,"M&A","The company being bought usually jumps toward the offer price; the buyer often dips on cost/debt worries."),
 (r"dividend (raise|increase|hike)|buyback|share repurchase",1,60,"Cash return","Higher dividends/buybacks return cash to shareholders; usually a mild positive."),
 (r"jobs report|payrolls|unemployment",0,55,"Jobs data","Strong jobs = healthy economy (good) but may delay rate cuts (bad for stocks). Direction depends on how hot the number is vs expectations."),
]
SECTOR_WORDS=[("nvidia|semiconductor|chip|ai\b","Technology / semiconductors (NVDA, XLK)"),("apple|iphone","Apple / Technology"),("tesla|ev\b|electric vehicle","Tesla / Consumer Discretionary"),("oil|opec|crude","Energy (XLE) + airlines opposite"),("bank|jpmorgan|goldman","Financials (XLF)"),("pharma|drug|fda","Health Care (XLV)"),("fed|inflation|cpi|rates|treasury|yield","Whole market, tech/growth most sensitive"),("tariff|china|trade","Trade-exposed: tech, industrials, materials"),("crypto|bitcoin","Crypto + risk mood"),("airline","Airlines / Industrials"),("retail|consumer|walmart|amazon","Consumer sectors (XLY/XLP)")]
def score_news(items):
    for n in items:
        text=(n["title"]+" "+n.get("desc","")).lower(); best=None
        for pat,dirn,prob,label,why in IMPACT_RULES:
            if re.search(pat,text):
                if "ceasefire" in text or "peace deal" in text: dirn,prob=1,64
                best=(dirn,prob,label,why); break
        if best:
            dirn,prob,label,why=best
            affected=[s for pat,s in SECTOR_WORDS if re.search(pat,text)]
            n["impact"]={"event":label,"direction":"UP" if dirn>0 else "DOWN" if dirn<0 else "MIXED",
              "upProb":prob if dirn>0 else (100-prob if dirn<0 else 50),
              "downProb":prob if dirn<0 else (100-prob if dirn>0 else 50),
              "affected":affected or ["Broad market"],"reason":why,
              "note":"Rule-based estimate from headline type + historical patterns. Not a guarantee; markets can do the opposite, especially if the news was already expected."}
        else:
            n["impact"]=None
    return items


def news():
    feeds=[("CNBC","https://www.cnbc.com/id/100003114/device/rss/rss.html"),
           ("MarketWatch","https://feeds.marketwatch.com/marketwatch/topstories/"),
           ("CNBC Markets","https://www.cnbc.com/id/20910258/device/rss/rss.html"),("Seeking Alpha","https://seekingalpha.com/market_currents.xml")]
    items=[]; seen=set()
    for src,url in feeds:
        try:
            root=ET.fromstring(fetch(url,timeout=25))
            for it in root.iter("item"):
                title=(it.findtext("title") or "").strip(); link=(it.findtext("link") or "").strip()
                if not title or title in seen: continue
                seen.add(title)
                items.append({"title":title,"link":link,"source":src,"time":(it.findtext("pubDate") or "").strip(),
                              "desc":re.sub("<[^>]+>","",(it.findtext("description") or "")).strip()[:220]})
        except Exception as e: print("news",src,e,file=sys.stderr)
    return score_news(items[:30])

def main():
    old={}
    if os.path.exists(OUT):
        try: old=json.load(open(OUT))
        except Exception: old={}
    groups={}; inst={}; errors=[]
    for g,items in GROUPS.items():
        groups[g]=[]
        for sym,name in items:
            try:
                meta,rows=yahoo(sym); m=metrics(sym,name,meta,rows)
                inst[sym]=m; groups[g].append({k:v for k,v in m.items() if k!="closes"})
            except Exception as e:
                errors.append(f"{sym}: {e}")
                prev=None
                for o in old.get("groups",{}).get(g,[]):
                    if o["symbol"]==sym: prev=o
                if prev: groups[g].append(prev); inst[sym]={**prev,"closes":[h[1] for h in prev.get("history",[])]}
                else: groups[g].append({"symbol":sym,"name":name,"unavailable":True})
            time.sleep(0.15)
    try: fear=breadth_and_fear(inst)
    except Exception as e:
        print("fear failed",e,file=sys.stderr); fear=old.get("fearGreed",{"gauge":None,"label":"Unavailable","components":[]})
    nw=news() or old.get("news",[])
    # breadth snapshot from ad data is inside fear components; movers from stocks group
    stocks=[s for s in groups["stocks"] if s.get("day") is not None]
    movers={"gainers":sorted(stocks,key=lambda s:-s["day"])[:6],
            "losers":sorted(stocks,key=lambda s:s["day"])[:6],
            "active":sorted(stocks,key=lambda s:-(s.get("volume") or 0))[:6]}
    data={"updated":datetime.now(timezone.utc).isoformat(),
          "note":"Prices from Yahoo Finance chart API (free, may be delayed ~15 min for some exchanges; futures near-live). Breadth/put-call from thetrading.tools. News CNBC/MarketWatch RSS.",
          "groups":groups,"fearGreed":fear,"news":nw,"movers":movers,"errors":errors}
    with open(OUT,"w") as f: json.dump(data,f)
    print("wrote",OUT,"errors",len(errors),"gauge",fear.get("gauge"),"news",len(nw))

if __name__=="__main__": main()
