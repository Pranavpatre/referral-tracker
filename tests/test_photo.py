src=open("test_linkedin.py").read().split('s, body, h = get("/login")')[0].replace("8797","8799")
src=src.replace('''def fake(req, *a, **k):
    url = req.full_url if hasattr(req, "full_url") else req''','''PICS = {}
def fake(req, *a, **k):
    url = req.full_url if hasattr(req, "full_url") else req
    if url in PICS:
        got.append(url); x = R(PICS[url]); x.geturl = lambda: REDIR.get(url, url); return x''').replace("INFO = {}","INFO = {}; got = []; REDIR = {}")
exec(src)
import re, uuid, http.client
from PIL import Image
def pic(w=900,h=1200,fmt="JPEG",exif=False,color=(200,80,40)):
    im=Image.new("RGB",(w,h),color); b=io.BytesIO(); kw={}
    if exif:
        ex=Image.Exif(); ex[0x010F]="SECRETCAM"; ex[0x0112]=6; kw["exif"]=ex
    im.save(b,fmt,**kw); return b.getvalue()
def post(path, sid, fields, files={}):
    bd=uuid.uuid4().hex; out=b""
    for k,v in fields.items(): out+=f'--{bd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    for k,(n,d) in files.items(): out+=f'--{bd}\r\nContent-Disposition: form-data; name="{k}"; filename="{n}"\r\nContent-Type: x/y\r\n\r\n'.encode()+d+b"\r\n"
    out+=f"--{bd}--\r\n".encode()
    rq=urllib.request.Request(B+path,out,headers={"Cookie":f"sid={sid}","Content-Type":f"multipart/form-data; boundary={bd}"})
    try: r=urllib.request.build_opener(NoRedir).open(rq); return r.status,r.read().decode(),r.headers
    except urllib.error.HTTPError as ex: return ex.code,ex.read().decode(),ex.headers
def raw(path, sid=""):
    c=http.client.HTTPConnection("127.0.0.1",8799); c.request("GET",path,headers={"Cookie":f"sid={sid}"}); r=c.getresponse(); return r.status,r.read(),r.getheader("Content-Type")
row=lambda e_: store.q("SELECT * FROM users WHERE email=?",(e_,),one=True)
def signin(sub,email,url):
    _,_,h=get("/auth/linkedin"); ck=h["Set-Cookie"].split(";")[0]; st=urllib.parse.parse_qs(urllib.parse.urlparse(h["Location"]).query)["state"][0]
    INFO.clear(); INFO.update(sub=sub,email=email,email_verified=True,name="Lin Kedin",picture=url)
    s,_,h=get(f"/auth/linkedin/callback?code=a&state={st}",ck); return h.get_all("Set-Cookie")[0].split(";")[0][4:] if h.get_all("Set-Cookie") else None
OK="https://media.licdn.com/dms/a.jpg"; PICS[OK]=pic(exif=True)
sid=signin("l1","lin@gmail.com",OK); u=row("lin@gmail.com"); f1=u["photo_file"]
ok(bool(f1), "LinkedIn sign-up fills the photo")
p=store.data_dir()/"photos"/f1; im=Image.open(p); ok(im.size==(480,480) and im.format=="JPEG" and b"SECRETCAM" not in p.read_bytes() and not im.getexif(), "small square JPEG, hidden details gone")
ok(raw("/photos/"+f1)[0]==404 and raw("/photos/"+f1,sid)[0]==200, "before the page is live only the owner sees it")
b=get("/profile?as=referrer",f"sid={sid}")[1]; ok(f1 in b and "Remove my photo" in b and "Use my LinkedIn photo" in b, "shown on the referrer form")
csrf=store.session(sid)["csrf"]; base=dict(csrf=csrf,name="Lin Kedin",linkedin_url="https://www.linkedin.com/in/lin",company="Acme",**{"as":"referrer"})
s,_,h=post("/profile",sid,base); ok(s==303 and row("lin@gmail.com")["photo_file"]==f1,"kept on save")
b=get("/@lin")[1]; ok(f'src="/photos/{f1}"' in b and raw("/photos/"+f1)[0]==200 and raw("/photos/"+f1)[2]=="image/jpeg", "public page shows it")
ok(f1 in get("/find?type=people",f"sid={sid}")[1], "shown in the referrer list")
store.run("INSERT INTO broadcasts (user_id,title,job_url,created_at,closed) VALUES (?,?,?,?,0)",(u["id"],"Role X","https://x.com/j",time.time())); ok(f1 in get("/broadcasts",f"sid={sid}")[1], "shown on broadcasts")
s,b,_=post("/profile",sid,base,{"photo":("x.png",pic(300,200,"PNG"))}); f2=row("lin@gmail.com")["photo_file"]
ok(s==200 and f2!=f1 and not p.exists() and raw("/photos/"+f1)[0]==404 and f2 in b,"upload replaces it and deletes the old file")
for nm,d in (("gif",pic(50,50,"GIF")),("html",b"<script>alert(1)</script>"),("svg",b"<svg xmlns='http://www.w3.org/2000/svg'/>"),("cut",pic()[:200])):
    s,b,_=post("/profile",sid,base,{"photo":("x.jpg",d)}); ok(s==400 and "couldn" in b and row("lin@gmail.com")["photo_file"]==f2, f"bad file refused: {nm}")
b_=io.BytesIO(); Image.new("1",(9000,9000)).save(b_,"PNG"); s,b,_=post("/profile",sid,base,{"photo":("x.png",b_.getvalue())}); ok(s==400 and "too large" in b,"huge picture refused")
for pth in ("../referly.db","%2e%2e/referly.db","x.jpg",""): ok(raw("/photos/"+pth)[0]==404,"no other files: "+pth)
# button on account
def button(url, **kw):
    s,_,h=post("/profile/photo/linkedin",sid,{"csrf":csrf}); ck=h["Set-Cookie"].split(";")[0]; st=urllib.parse.parse_qs(urllib.parse.urlparse(h["Location"]).query)["state"][0]
    INFO.clear(); INFO.update(sub="other",email="someone@else.com",email_verified=True,name="Z",picture=url)
    s,_,h=get(f"/auth/linkedin/callback?{kw.get('q','code=a')}&state={st}",ck+f"; sid={kw.get('sid',sid)}"); return s,h
s,h=button(OK); f3=row("lin@gmail.com")["photo_file"]; ok(h["Location"]=="/account?photo=saved" and f3!=f2 and not h["Set-Cookie"] and not row("someone@else.com"),"button takes only the photo, same account")
ok("Your LinkedIn photo is added" in get("/account?photo=saved",f"sid={sid}")[1],"says so")
ok(button("")[1]["Location"].endswith("photo=none"),"no photo on LinkedIn")
got.clear(); bad=["https://evil.com/a.jpg","http://media.licdn.com/a.jpg","https://licdn.com.evil.com/a.jpg","http://169.254.169.254/x"]
for x in bad: PICS[x]=pic()
ok(all(button(x)[1]["Location"].endswith("photo=failed") for x in bad) and not got,"only LinkedIn's own picture host is fetched")
REDIR[OK]="https://evil.com/z"; ok(button(OK)[1]["Location"].endswith("photo=failed"),"redirect elsewhere refused"); REDIR.clear()
ok(button(OK,q="error=user_cancelled")[1]["Location"].endswith("photo=cancelled") and row("lin@gmail.com")["photo_file"]==f3,"cancel keeps the old photo")
ok(button(OK,sid="")[0]==303 and row("lin@gmail.com")["photo_file"]==f3,"signed out: nothing changes")
ok(post("/profile/photo/linkedin",sid,{"csrf":"bad"})[0]==403,"needs the form token")
post("/profile",sid,{**base,"photo_remove":"1"}); ok(row("lin@gmail.com")["photo_file"]=="" and not list((store.data_dir()/"photos").iterdir()),"remove deletes it")
ok("has-photo\"" not in get("/@lin")[1],"page fine without one")
# job seeker: optional, and only for the people they ask
sid2=signin("l2","cand@gmail.com",OK); ok(bool(row("cand@gmail.com")["photo_file"]),"filled while undecided")
cv=b"%PDF-1.4 x"; s,_,_=post("/profile",sid2,dict(csrf=store.session(sid2)["csrf"],name="C",linkedin_url="https://www.linkedin.com/in/c",seeking="Dev",**{"as":"candidate"}),{"resume":("a.pdf",cv)})
c=row("cand@gmail.com"); cf=c["photo_file"]; ok(c["profile_done"]==1 and bool(cf),"job seekers: photo kept")
b=get("/account",f"sid={sid2}")[1]; ok(cf in b and "Remove my photo" in b and "Only the people you ask" in b,"shown on their form, says who sees it")
ok(raw("/photos/"+cf,sid2)[0]==200 and raw("/photos/"+cf)[0]==404 and raw("/photos/"+cf,sid)[0]==404,"nobody else sees it before they ask")
rid=store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,status,fit_state,verdict,fit_score) VALUES (?,?,?,'C','c@example.test','new','done','strong',80)",(u["id"],c["id"],time.time()))
ok(raw("/photos/"+cf,sid)[0]==200 and raw("/photos/"+cf)[0]==404,"the person they asked sees it, the public doesn't")
ok(cf in get("/referrals",f"sid={sid}")[1] and cf in get(f"/dashboard/r/{rid}",f"sid={sid}")[1],"on the request and in the list")
csrf2=store.session(sid2)["csrf"]; sv=dict(csrf=csrf2,name="C",linkedin_url="https://www.linkedin.com/in/c",seeking="Dev",**{"as":"candidate"})
s,b,_=post("/profile",sid2,sv,{"photo":("x.png",pic(300,200,"PNG"))}); cf2=row("cand@gmail.com")["photo_file"]; ok(s==200 and cf2 not in ("",cf) and raw("/photos/"+cf,sid)[0]==404,"upload replaces it")
s,_,h=post("/profile/photo/linkedin",sid2,{"csrf":csrf2,"as":"candidate"}); ck=h["Set-Cookie"].split(";")[0]; st=urllib.parse.parse_qs(urllib.parse.urlparse(h["Location"]).query)["state"][0]
INFO.clear(); INFO.update(sub="z",email="z@else.com",email_verified=True,name="Z",picture=OK); h=get(f"/auth/linkedin/callback?code=a&state={st}",ck+f"; sid={sid2}")[2]; ok(h["Location"]=="/profile?as=candidate&photo=saved","LinkedIn photo button returns to their form")
post("/profile",sid2,{**sv,"photo_remove":"1"}); ok(row("cand@gmail.com")["photo_file"]=="" and not list((store.data_dir()/"photos").iterdir()),"remove deletes it")
# returning sign-in never adds a photo to a live page; delete account removes file
signin("l1","lin@gmail.com",OK); ok(row("lin@gmail.com")["photo_file"]=="","later sign-ins don't add one")
post("/profile",sid,base,{"photo":("x.webp",pic(400,400,"WEBP"))}); ok(len(list((store.data_dir()/"photos").iterdir()))==1,"WebP works")
store.delete_user(u["id"]); ok(not list((store.data_dir()/"photos").iterdir()),"deleting the account deletes it")
