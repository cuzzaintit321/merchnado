import os, sqlite3, uuid, pathlib, secrets
from flask import Flask, request, redirect, render_template, send_from_directory, abort, session
from PIL import Image
app=Flask(__name__)
app.secret_key=os.environ.get("SESSION_SECRET") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"]=32*1024*1024
root=pathlib.Path("data").resolve()
root.mkdir(exist_ok=True)
def db():
    c=sqlite3.connect(root/"studio.db");c.row_factory=sqlite3.Row;return c
with db() as c:
    c.execute("CREATE TABLE IF NOT EXISTS designs(id TEXT PRIMARY KEY,title TEXT,niche TEXT,brief TEXT,status TEXT DEFAULT 'Pending',notes TEXT DEFAULT '',image TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP)")
@app.before_request
def protect():
    password = os.getenv("STUDIO_PASSWORD")
    if password:
        auth = request.authorization
        if not (auth and auth.type == "basic" and auth.username == "admin"
                and secrets.compare_digest((auth.password or "").encode(), password.encode())):
            return "Sign in required", 401, {"WWW-Authenticate": 'Basic realm="MerchNado"'}
    elif request.remote_addr not in ("127.0.0.1", "::1"):
        abort(403)
    if request.method == "POST":
        token = session.get("csrf")
        if not token or not secrets.compare_digest(token.encode(), request.form.get("csrf", "").encode()):
            abort(403)
@app.get("/")
def home():
    session.setdefault("csrf",secrets.token_hex(32))
    status=request.args.get("status","All");q=request.args.get("q","")
    with db() as c:
        rows=c.execute("SELECT * FROM designs WHERE (?='All' OR status=?) AND (title LIKE ? OR niche LIKE ?) ORDER BY created DESC",(status,status,"%"+q+"%","%"+q+"%")).fetchall()
        counts=dict(c.execute("SELECT status,count(*) FROM designs GROUP BY status").fetchall())
    return render_template("dashboard.html",rows=rows,counts=counts,status=status,q=q,csrf=session["csrf"])
@app.post("/design")
def create():
    title=request.form.get("title","").strip()
    if not title: abort(400)
    ident=uuid.uuid4().hex; filename=None
    f=request.files.get("artwork")
    if f and f.filename:
        try:
            im=Image.open(f.stream)
            if im.width*im.height>40_000_000: abort(400)
            filename=ident+".png";im.convert("RGBA").save(root/filename)
        except (OSError,ValueError): abort(400)
    with db() as c:
        c.execute("INSERT INTO designs(id,title,niche,brief,image) VALUES(?,?,?,?,?)",(ident,title,request.form.get("niche",""),request.form.get("brief",""),filename))
    return redirect("/")
@app.post("/design/<ident>/review")
def review(ident):
    status=request.form.get("status")
    if status not in ("Pending","Approved","Revise","Rejected"):abort(400)
    with db() as c:
        row=c.execute("SELECT image FROM designs WHERE id=?",(ident,)).fetchone()
        if not row:abort(404)
        if status=="Approved" and not row["image"]:abort(400,"Upload artwork before approval")
        c.execute("UPDATE designs SET status=?,notes=? WHERE id=?",(status,request.form.get("notes",""),ident))
    return redirect("/")
@app.get("/art/<ident>")
def art(ident):
    with db() as c: row=c.execute("SELECT image FROM designs WHERE id=?",(ident,)).fetchone()
    if not row or not row["image"]:abort(404)
    return send_from_directory(root,row["image"],as_attachment=request.args.get("download")=="1")
@app.post("/design/<ident>/generate")
def generate_art(ident):
    import json, base64, io, urllib.request
    key=os.environ.get("OPENAI_API_KEY")
    if not key: abort(503,"Set OPENAI_API_KEY before starting the studio")
    with db() as c: row=c.execute("SELECT * FROM designs WHERE id=?",(ident,)).fetchone()
    if not row: abort(404)
    prompt="Create original apparel artwork, transparent background, no existing brands or characters. "+row["title"]+" "+row["brief"]+" Revision feedback: "+row["notes"]
    req=urllib.request.Request("https://api.openai.com/v1/images/generations",data=json.dumps({"model":os.environ.get("IMAGE_MODEL","gpt-image-1"),"prompt":prompt,"size":"1024x1536","background":"transparent","n":1}).encode(),headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(req,timeout=180) as r: result=json.load(r)
        im=Image.open(io.BytesIO(base64.b64decode(result["data"][0]["b64_json"]))).convert("RGBA")
        lo,hi=im.getchannel("A").getextrema()
        if lo==255 or hi==0: raise ValueError("Invalid transparency")
        scale=min(5000/im.width,5500/im.height)
        im=im.resize((round(im.width*scale),round(im.height*scale)),Image.Resampling.LANCZOS)
        canvas=Image.new("RGBA",(5000,5500));canvas.alpha_composite(im,((5000-im.width)//2,(5500-im.height)//2))
        filename=uuid.uuid4().hex+".png";canvas.save(root/filename)
    except Exception:
        app.logger.warning("Artwork generation failed")
        abort(502,"Generation failed; check API configuration and billing")
    with db() as c: c.execute("UPDATE designs SET image=?,status='Pending' WHERE id=?",(filename,ident))
    return redirect("/")
@app.get("/export")
def export():
    import io, zipfile, json
    from flask import send_file
    with db() as c: rows=c.execute("SELECT * FROM designs WHERE status='Approved' AND image IS NOT NULL").fetchall()
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as z:
        z.writestr("catalog.json",json.dumps([dict(r) for r in rows],indent=2))
        for r in rows: z.write(root/r["image"],"artwork/"+r["id"]+".png")
    buf.seek(0)
    return send_file(buf,mimetype="application/zip",as_attachment=True,download_name="merchnado-approved.zip")
@app.get("/discovery")
def discovery():
    from discovery import discover, marketplace_links, sources
    session.setdefault("csrf",secrets.token_hex(32))
    q=request.args.get("q","").strip()[:150]
    rows=[];message=""
    selected=request.args.get("source","")
    if q or selected or request.args.get("scan"):
        try: rows,message=discover(q,selected)
        except Exception: message="Marketplace request failed; check API access. Search links remain available."
    if request.args.get("imported") or q:
        import json
        with db() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS research_listings(url TEXT PRIMARY KEY,payload TEXT)")
            saved=[json.loads(r[0]) for r in conn.execute("SELECT payload FROM research_listings LIMIT 500")]
        known={i["url"] for i in rows}
        rows.extend(i for i in saved if i["url"] not in known and all(t in i["title"].casefold() for t in q.casefold().split()))
        if request.args.get("imported"): message=f"Saved references: {len(rows)}; sales unknown."
    return render_template("discovery.html",q=q,rows=rows,message=message,sources=sources(),links=marketplace_links(q) if q else {},csrf=session["csrf"])
@app.post("/discovery/import")
def import_discovery():
    import json
    from urllib.parse import urlsplit
    from discovery import is_apparel
    upload=request.files.get("snapshot")
    if upload and upload.filename:
        from discovery import sources, parse_saved_page
        source=next((s for s in sources() if s["url"]==request.form.get("source")),None)
        if not source: abort(400,"Select a saved source")
        raw=upload.read(8000001)
        if len(raw)>8000000: abort(400,"HTML exceeds 8 MB")
        items=parse_saved_page(raw.decode("utf-8","replace"),source)
    else:
        try: items=json.loads(request.form.get("listings",""))
        except ValueError: abort(400,"Invalid JSON")
    if not isinstance(items,list) or len(items)>500: abort(400,"Expected up to 500 listings")
    rows=[]
    for item in items:
        if not isinstance(item,dict): continue
        title=str(item.get("title",""))[:500]
        url=str(item.get("url",""))
        p=urlsplit(url)
        host=(p.hostname or "").removeprefix("www.")
        if p.scheme!="https" or host not in ("amazon.com","etsy.com","teepublic.com","redbubble.com") or not is_apparel(title): continue
        image=str(item.get("image",""))
        if not image.startswith("https://"): image=""
        rows.append({"title":title,"url":url,"image":image,"source":host,"favorites":None,"signal":"Imported reference; sales unknown"})
    with db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS research_listings(url TEXT PRIMARY KEY,payload TEXT)")
        conn.executemany("INSERT OR REPLACE INTO research_listings VALUES(?,?)",[(i["url"],json.dumps(i)) for i in rows])
    return redirect("/discovery?imported=1")
if __name__=="__main__":app.run(host="127.0.0.1",port=8085)
