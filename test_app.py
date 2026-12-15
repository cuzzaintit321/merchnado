import os, tempfile, unittest, io, re
from PIL import Image
tmp=tempfile.TemporaryDirectory()
os.chdir(tmp.name)
from app import app, db
class StudioTest(unittest.TestCase):
    def test_workflow(self):
        c=app.test_client()
        self.assertEqual(c.get("/").status_code,200)
        with c.session_transaction() as s: token=s["csrf"]
        self.assertEqual(c.post("/design",data={"title":"Invalid"}).status_code,403)
        im=io.BytesIO()
        Image.new("RGBA",(100,100),(0,0,0,0)).save(im,"PNG")
        im.seek(0)
        self.assertEqual(c.post("/design",data={"csrf":token,"title":"Test artwork","niche":"Coastal","artwork":(im,"test.png")}).status_code,302)
        with db() as conn: ident=conn.execute("SELECT id FROM designs WHERE title='Test artwork'").fetchone()[0]
        self.assertEqual(c.post("/design/"+ident+"/review",data={"csrf":token,"status":"Approved","notes":"Ready"}).status_code,302)
        self.assertIn(b"Test artwork",c.get("/?status=Approved").data)
        self.assertNotIn(b"Test artwork",c.get("/?status=Rejected").data)
        response=c.get("/art/"+ident+"?download=1")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.mimetype,"image/png")
        response.close()
if __name__=="__main__": unittest.main()

class StudioAccess(unittest.TestCase):
    def test_private_access(self):
        from unittest.mock import patch
        c = app.test_client()
        with patch.dict(os.environ, {"STUDIO_PASSWORD":""}):
            self.assertEqual(c.get("/", environ_overrides={"REMOTE_ADDR":"192.0.2.1"}).status_code, 403)
            self.assertEqual(c.post("/design", data={"csrf":"missing"}).status_code, 403)
        with patch.dict(os.environ, {"STUDIO_PASSWORD":"test-only"}):
            self.assertEqual(c.get("/").status_code, 401)
            self.assertEqual(c.get("/",auth=("admin","test-only")).status_code, 200)
