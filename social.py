"""Bluesky publishing adapter. Explicit approval and dry run by default."""
import argparse, json, os, urllib.request, pathlib, datetime
def call(path, payload, token=None, mime="application/json"):
    headers={"Content-Type":mime}
    if token: headers["Authorization"]="Bearer "+token
    data=payload if isinstance(payload,bytes) else json.dumps(payload).encode()
    with urllib.request.urlopen(urllib.request.Request("https://bsky.social/xrpc/"+path,data=data,headers=headers),timeout=60) as r:
        return json.load(r)
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--image",required=True)
    p.add_argument("--caption",required=True)
    p.add_argument("--publish",action="store_true")
    args=p.parse_args()
    if len(args.caption)>300: raise ValueError("Caption exceeds 300 characters")
    from PIL import Image
    import io
    im=Image.open(args.image).convert("RGBA")
    im.thumbnail((1200,1200))
    bg=Image.new("RGB",im.size,"#202020");bg.paste(im,mask=im.getchannel("A"))
    out=io.BytesIO();bg.save(out,format="JPEG",quality=85)
    if len(out.getvalue())>1000000: raise ValueError("Preview exceeds 1 MB")
    if not args.publish:
        print("Dry run: preview validated; no post sent");return
    session=call("com.atproto.server.createSession",{"identifier":os.environ["BSKY_HANDLE"],"password":os.environ["BSKY_APP_PASSWORD"]})
    token=session["accessJwt"]
    blob=call("com.atproto.repo.uploadBlob",out.getvalue(),token,"image/jpeg")["blob"]
    result=call("com.atproto.repo.createRecord",{"repo":session["did"],"collection":"app.bsky.feed.post","record":{"$type":"app.bsky.feed.post","text":args.caption,"createdAt":datetime.datetime.now(datetime.timezone.utc).isoformat(),"embed":{"$type":"app.bsky.embed.images","images":[{"image":blob,"alt":"MerchNado apparel artwork preview"}]}}},token)
    print(result["uri"])
if __name__=="__main__":main()
