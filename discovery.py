import os, json, urllib.request, urllib.parse
def marketplace_links(q):
    q=urllib.parse.quote_plus(q)
    return {"Etsy":"https://www.etsy.com/search?q="+q,"Amazon":"https://www.amazon.com/s?k="+q,"TeePublic":"https://www.teepublic.com/t-shirts?query="+q,"Redbubble":"https://www.redbubble.com/shop/?query="+q,"Google Trends":"https://trends.google.com/trends/explore?geo=US&q="+q}
def discover(q):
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
