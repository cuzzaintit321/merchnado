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
    if request.method=="POST" and not secrets.compare_digest(session.get("csrf","missing"),request.form.get("csrf","")): abort(403)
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
if __name__=="__main__":app.run(host="127.0.0.1",port=8085)
