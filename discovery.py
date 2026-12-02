import os, json, urllib.request, urllib.parse, re
def marketplace_links(q):
    q=urllib.parse.quote_plus(q)
    return {"Etsy":"https://www.etsy.com/search?q="+q,"Amazon":"https://www.amazon.com/s?k="+q,"TeePublic":"https://www.teepublic.com/t-shirts?query="+q,"Redbubble":"https://www.redbubble.com/shop/?query="+q,"Google Trends":"https://trends.google.com/trends/explore?geo=US&q="+q}
def etsy_discover(q):
    key=os.environ.get("ETSY_API_KEY")
    if not key: return [],"Etsy API key not configured. Use marketplace search links or record observations manually."
    url="https://openapi.etsy.com/v3/application/listings/active?"+urllib.parse.urlencode({"keywords":q,"limit":50,"includes":"Images"})
    req=urllib.request.Request(url,headers={"x-api-key":key})
    with urllib.request.urlopen(req,timeout=25) as r: payload=json.load(r)
    rows=[]
    for p in payload.get("results",[]):
        images=p.get("images") or []
        rows.append({"title":p.get("title",""),"url":p.get("url",""),"image":images[0].get("url_570xN","") if images else "","favorites":p.get("num_favorers"),"source":"Etsy"})
    rows.sort(key=lambda x:x["favorites"] or 0,reverse=True)
    return rows,"Ranked by available favorites, not sales."

from pathlib import Path
import time, threading
_cache={}
_lock=threading.Lock()
_last_request=0
def sources():
    return json.loads((Path(__file__).parent / "research/sources.json").read_text())

def is_apparel(title):
    title=title.lower()
    return bool(re.search(r"\b(?:t[ -]?shirts?|tee shirts?|graphic tees?|tees?|hoodies?|sweatshirts?)\b",title)) and not bool(re.search(r"\b(?:ebook|paperback|hardcover|audiobook|kindle edition|digital download|svg bundle|png bundle)\b",title))

def indexed_search(source, q):
    # Use an explicitly configured search service, not direct marketplace scraping.
    endpoint=os.environ.get("SEARXNG_URL","").rstrip("/")
    if not endpoint: return [], "Search service not configured"
    host=urllib.parse.urlsplit(source["url"]).hostname
    terms=(q+" t shirt" if q else source["name"])
    query="site:"+host.removeprefix("www.")+" "+terms
    req=urllib.request.Request(endpoint+"/search?"+urllib.parse.urlencode({"q":query,"format":"json","categories":"general"}),headers={"Accept":"application/json"})
    with urllib.request.urlopen(req,timeout=15) as response: payload=json.load(response)
    rows=[]
    for p in payload.get("results",[])[:50]:
        if not is_apparel(p.get("title","")): continue
        url=p.get("url","")
        parsed=urllib.parse.urlsplit(url)
        if parsed.scheme!="https" or parsed.hostname not in (host,host.removeprefix("www.")): continue
        path=parsed.path
        if not any(x in path for x in ("/dp/","/gp/product/","/listing/","/t-shirt/","/t-shirts/","/i/","/people/")): continue
        image=p.get("img_src") or p.get("thumbnail") or ""
        if not isinstance(image,str) or not image.startswith("https://"): image=""
        rows.append({"title":p.get("title",""),"url":url,"image":image,"favorites":None,"source":source["provider"],"signal":"Indexed listing; sales unknown"})
    return rows, f"{len(rows)} apparel matches from {len(payload.get('results', []))} raw results; {len(payload.get('unresponsive_engines', []))} engine warnings"

def discover(q, selected=""):
    targets=[s for s in sources() if not selected or s["url"]==selected]
    def run(s):
        try: return indexed_search(s,q)
        except Exception: return [],"Search unavailable"
    # One request per marketplace for a niche; serialize requests and cache successes.
    global _last_request
    unique={}
    for s in targets:
        unique.setdefault(s["provider"],s)
    targets=list(unique.values()) if q else targets
    results=[]
    with _lock:
        for s in targets:
            key=(s["provider"],q or s["url"])
            cached=_cache.get(key)
            if cached and time.monotonic()-cached[0]<900:
                results.append(cached[1]); continue
            time.sleep(max(0,3-(time.monotonic()-_last_request)))
            result=run(s)
            _last_request=time.monotonic()
            _cache[key]=(_last_request,result)
            results.append(result)
            if not result[0] and "0 raw results" in result[1] and "0 engine warnings" not in result[1]:
                for remaining in targets[len(results):]:
                    results.append(([],"Skipped: upstream search unavailable; retry later"))
                break
    rows=[]; messages=[]; seen=set()
    for s,(items,status) in zip(targets,results):
        messages.append(s["name"]+": "+status)
        for item in items:
            if item["url"] not in seen:
                seen.add(item["url"]); rows.append(item)
    if q and os.environ.get("ETSY_API_KEY") and (not selected or any(s["provider"]=="Etsy" for s in targets)):
        try:
            items,status=etsy_discover(q)
            rows.extend(i for i in items if i["url"] not in seen and is_apparel(i["title"]))
            messages.append("Etsy API: "+status)
        except Exception: messages.append("Etsy API unavailable")
    return rows," | ".join(messages)
