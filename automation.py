import os, json, base64, urllib.request, pathlib, argparse, datetime, hashlib

ROOT=pathlib.Path(__file__).resolve().parent
def request(url, data=None, token=None, content_type="application/json"):
    headers={"User-Agent":"MerchNado/0.1","Accept":"application/json"}
    if token: headers["Authorization"]="Bearer "+token
    if data is not None: headers["Content-Type"]=content_type
    with urllib.request.urlopen(urllib.request.Request(url,data=data,headers=headers),timeout=180) as r:
        return json.load(r)
def api(path, payload=None):
    return request("https://api.github.com/repos/"+os.environ["GITHUB_REPOSITORY"]+path, None if payload is None else json.dumps(payload).encode(),os.environ["GH_TOKEN"])
def generate():
    brief=os.environ.get("DESIGN_BRIEF","Original coastal wildlife apparel, no existing brands, characters or slogans. Invent a distinctive composition, transparent background.")
    key=os.environ["OPENAI_API_KEY"]
    result=request("https://api.openai.com/v1/images/generations",json.dumps({"model":os.environ.get("IMAGE_MODEL","gpt-image-1"),"prompt":brief,"size":"1024x1536","background":"transparent","n":1}).encode(),key)
    image=base64.b64decode(result["data"][0]["b64_json"])
    from PIL import Image
    import io
    im=Image.open(io.BytesIO(image)).convert("RGBA")
    if im.getchannel("A").getextrema()[0]==255: raise ValueError("No transparency")
    im.thumbnail((5000,5500),Image.Resampling.LANCZOS)
    canvas=Image.new("RGBA",(5000,5500))
    canvas.alpha_composite(im,((5000-im.width)//2,(5500-im.height)//2))
    folder=ROOT/"output";folder.mkdir(exist_ok=True)
    canvas.save(folder/"design.png")
    digest=hashlib.sha256((folder/"design.png").read_bytes()).hexdigest()
    (folder/"manifest.json").write_text(json.dumps({"brief":brief,"sha256":digest,"status":"pending","created":datetime.datetime.now(datetime.timezone.utc).isoformat()},indent=2))
    api("/issues",{"title":"Review design "+digest[:12],"body":"Review the private workflow artifact for run "+os.environ["GITHUB_RUN_ID"]+". No publishing is authorized by this issue.\n\nSHA256: "+digest+"\n\nBrief: "+brief})
if __name__=="__main__": generate()
