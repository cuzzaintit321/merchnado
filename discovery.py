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

from html.parser import HTMLParser
from urllib.robotparser import RobotFileParser
from urllib.error import HTTPError

class ListingParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.scripts=[]; self.active=False; self.parts=[]
    def handle_starttag(self,tag,attrs):
        if tag=="script" and dict(attrs).get("type","").lower()=="application/ld+json":
            self.active=True; self.parts=[]
    def handle_data(self,data):
        if self.active: self.parts.append(data)
    def handle_endtag(self,tag):
        if tag=="script" and self.active:
            self.scripts.append("".join(self.parts)); self.active=False

def parse_products(html, source, url):
    parser=ListingParser(); parser.feed(html)
    rows=[]; seen=set()
    host=urllib.parse.urlsplit(url).hostname.removeprefix("www.")
    def visit(node):
        if isinstance(node,list):
            for n in node: visit(n)
        elif isinstance(node,dict):
            types=node.get("@type",[])
            if isinstance(types,str): types=[types]
            if "Product" in types:
                title=node.get("name","")
                link=urllib.parse.urljoin(url,node.get("url","")) if isinstance(node.get("url"),str) else ""
                p=urllib.parse.urlsplit(link)
                img=node.get("image","")
                if isinstance(img,list): img=img[0] if img else ""
                if isinstance(img,dict): img=img.get("url","")
                if isinstance(title,str) and is_apparel(title) and p.scheme=="https" and (p.hostname or "").removeprefix("www.")==host and link not in seen:
                    seen.add(link)
                    rows.append({"title":title,"url":link,"image":img if isinstance(img,str) and img.startswith("https://") else "","source":source["provider"],"favorites":None,"signal":"Marketplace structured listing; sales unknown"})
            for value in node.values():
                if isinstance(value,(list,dict)): visit(value)
    for script in parser.scripts:
        try: visit(json.loads(script))
        except (ValueError,TypeError,RecursionError): continue
    return rows[:100]

def direct_search(source,q):
    # Only enable hosts for which the operator has confirmed automated access.
    url=source["url"]
    if q:
        url=marketplace_links(q+" t shirt").get(source["provider"],url)
    p=urllib.parse.urlsplit(url)
    host=p.hostname.removeprefix("www.")
    allowed={h.strip() for h in os.environ.get("MERCHNADO_ALLOWED_HOSTS","").split(",")}
    if host not in allowed:
        return [],"Direct access not enabled: confirm marketplace permission or use authorized API"
    agent="MerchNadoResearch/1.0"
    class SameHostRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,req,fp,code,msg,headers,newurl):
            target=urllib.parse.urlsplit(newurl)
            if target.scheme!="https" or (target.hostname or "").removeprefix("www.")!=host:
                raise ValueError("Cross-host redirect refused")
            return super().redirect_request(req,fp,code,msg,headers,newurl)
    opener=urllib.request.build_opener(SameHostRedirect())
    def get(target):
        with opener.open(urllib.request.Request(target,headers={"User-Agent":agent,"Accept":"text/html,text/plain"}),timeout=12) as response:
            return response.read(4000000).decode("utf-8","replace")
    robots=RobotFileParser()
    try:
        robots.parse(get(p.scheme+"://"+p.netloc+"/robots.txt").splitlines())
    except HTTPError as exc:
        if exc.code!=404: return [],"Robots policy unavailable; skipped"
        robots.parse([])
    if not robots.can_fetch(agent,url): return [],"Robots policy disallows this path; skipped"
    html=get(url)
    if re.search(r"robot check|verify you are human|captcha challenge|access denied",html[:15000],re.I):
        return [],"Marketplace access challenge; stopped"
    rows=parse_products(html,source,url)
    return rows,f"{len(rows)} structured apparel listings" if rows else "No supported product data in page; API or permitted adapter required"

def discover(q,selected=""):
    targets=[s for s in sources() if not selected or s["url"]==selected]
    
    rows=[]; messages=[]; seen=set()
    for s in targets:
        key=("direct",s["url"],q)
        with _lock:
            cached=_cache.get(key)
            if cached and time.monotonic()-cached[0]<900:
                items,status=cached[1]
            else:
                try:
                    if s["provider"]=="Etsy" and os.environ.get("ETSY_API_KEY"):
                        items,status=etsy_discover(q or "t shirt")
                    else:
                        items,status=direct_search(s,"")
                        if q:
                            terms=q.casefold().split()
                            items=[i for i in items if all(t in i["title"].casefold() for t in terms)]
                            status+=f"; {len(items)} matching keyword"
                    
                except HTTPError as exc:
                    items,status=[],f"Marketplace HTTP {exc.code}; stopped"
                except Exception as exc:
                    items,status=[],f"Source unavailable ({type(exc).__name__})"
                _cache[key]=(time.monotonic(),(items,status))
        messages.append(s["name"]+": "+status)
        for item in items:
            if item["url"] not in seen and is_apparel(item["title"]):
                seen.add(item["url"]); rows.append(item)
    return rows," | ".join(messages)

def parse_saved_page(html, source):
    """Extract references from an operator-supplied, permitted HTML snapshot."""
    url=source["url"]
    rows=parse_products(html,source,url)
    seen={i["url"] for i in rows}
    class Anchors(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.anchor=None
        def handle_starttag(self,tag,attrs):
            d=dict(attrs)
            if tag=="a":
                self.anchor={"href":d.get("href",""),"title":d.get("aria-label") or d.get("title") or "","text":[],"image":""}
            elif tag=="img" and self.anchor is not None:
                self.anchor["image"]=d.get("data-src") or d.get("src") or ""
                if not self.anchor["title"]: self.anchor["title"]=d.get("alt") or ""
        def handle_data(self,data):
            if self.anchor is not None: self.anchor["text"].append(data)
        def handle_endtag(self,tag):
            if tag!="a" or self.anchor is None: return
            a=self.anchor; self.anchor=None
            link=urllib.parse.urljoin(url,a["href"])
            p=urllib.parse.urlsplit(link)
            host=urllib.parse.urlsplit(url).hostname.removeprefix("www.")
            if p.scheme!="https" or (p.hostname or "").removeprefix("www.")!=host: return
            if not re.search(r"/(?:dp|gp/product|listing|t-shirt|i)/",p.path): return
            link=urllib.parse.urlunsplit((p.scheme,p.netloc,p.path,"",""))
            title=a["title"] or " ".join(a["text"])
            title=" ".join(title.split())[:500]
            if not is_apparel(title) or link in seen: return
            img=urllib.parse.urljoin(url,a["image"]) if a["image"] else ""
            seen.add(link)
            rows.append({"title":title,"url":link,"image":img if img.startswith("https://") else "","source":source["provider"],"favorites":None,"signal":"Saved page reference; sales unknown"})
    Anchors().feed(html)
    return rows[:500]
