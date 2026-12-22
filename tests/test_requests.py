import re
src=open('test_bcast.py').read().split("# 1. delete account")[0].replace("8803","8811")
exec(src)
import json
rid,rs,rc=user("ravi@example.com",1,1,"ravi","Acme"); cid,cs,cc=user("cara@example.com",1,0)
def req(name,status,verdict,score,role="",state="done"):
    return store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,status,fit_state,fit_score,verdict,fit_json,linkedin_url) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
      (rid,cid,time.time(),name,"x@example.com",status,state,score,verdict,json.dumps({"role":{"title":role}} if role else {}),"https://www.linkedin.com/in/"+name.replace(" ","-")))
b=txt(send("/referrals",sid=rs)); ok("No one has asked you yet" in b and "stagebar" not in b.split("</style>")[1],"empty state")
for i in range(8): req(f"Strong {i}","new","strong",80+i,"Designer <x>" if i%2 else "Engineer")
req("Info","reviewing","needs_info",0); req("Nope","new","no_match",10); req("Wait","waiting","possible",60,"Engineer"); req("Done","referred","strong",90,"Engineer"); req("Pend","new","",0,state="pending"); req("Odd","new","",None)
get=lambda p,s=rs: txt(send(p,sid=s)).split("</style>")[1]
b=get("/referrals?tab=requests")
names=lambda b: re.findall(r'<h3><a [^>]*>([^<]+)',b)
ok(len(names(b))==12,"to review: every new and reviewing ask once")
ok("Show 2 more" in b,"long list is folded after ten")
ok(names(b)[0]=="Strong 7" and names(b).index("Strong 0")<names(b).index("Nope")<names(b).index("Pend") and names(b)[-1]=="Pend","best fit first, still checking last")
ok("8 people here fit an open role." in b and "Show only fits" in b,"points at the ones who fit")
ok(b.count("Asked for <b>")==8 and "No role named" in b and ">Review</a>" in b,"says what each asked for")
ok("Wait" not in names(b) and "Done" not in names(b),"other stages kept out")
f=get("/referrals?tab=requests&fits=1"); ok(len(names(f))==8 and "Nope" not in f and "Show only fits" not in f,"only fits")
f=get("/referrals?tab=requests&stage=waiting&fits=1"); ok(names(f)==["Wait"] and "fits=1" in f,"only fits works inside a stage")
f=get("/referrals?tab=requests&q=WAIT"); ok(names(f)==["Wait"] and "1 person matches" in f and "Waiting on candidate" in f,"search covers every stage and says where they are")
f=get("/referrals?tab=requests&q=designer"); ok(len(names(f))==4,"search by role")
f=get("/referrals?tab=requests&q=%3Cscript%3Ezz"); ok("<script>zz" not in f and "No one here." in f,"search is escaped")
b=get("/referrals?tab=requests&stage=waiting"); ok(names(b)==["Wait"],"waiting stage")
ok("You haven&#x27;t declined" in get("/referrals?tab=requests&stage=declined") or "You haven't declined" in get("/referrals?tab=requests&stage=declined"),"empty stage says so")
b=get("/referrals?tab=requests&by=role"); ok("Designer &lt;x&gt;" in b and "<x>" not in b and b.index("<h2>Engineer<")<b.index("<h2>No role named"),"by role, escaped, unnamed last")
ok(b.count('class="req"')==12,"by role keeps everyone")
ok(get("/referrals?tab=inbox").count('class="req"')==12,"old inbox links still work")
ok("Email me about" not in get("/referrals") and "Email me about" in get("/emails"),"email option off the page, kept behind the email link")
for s,w in ((rs,"referrer"),(cs,"candidate")):
    n=get("/referrals?tab=sent",s).split("</header>")[0]; ok('href="/broadcasts"' not in n and 'href="/find"' not in n and "My requests" in n,w+" looking for a job: My requests, nothing to browse")
ok(send("/broadcasts",sid=cs)[0]==303 and send("/find",sid=cs)[0]==303,"no directory to browse")
ok(">Inbox" not in get("/referrals") and "Requests" in get("/referrals"),"tab is called Requests")
sent=[]; mailer.send=lambda *a: sent.append(a)
server.mailer.send=mailer.send

# --- one card per person
import fitcheck, imports
nid,ns_,nc=user("nest@example.com",1,1,"nest","Acme"); g2=lambda p: get(p,ns_)
def brought(name,url,ext,text,when): return store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,linkedin_url,cover_letter,source,external_id,status,fit_state,fit_score,verdict,fit_json) VALUES (?,0,?,?,'',?,?,'linkedin',?,'new','done',0,'needs_info','{}')",(nid,when,name,url,text,ext))
T=time.time(); li="https://www.linkedin.com/in/sam"
a=brought("Sam Roy",li,"c1","[13 Nov 2026] Could you refer me? <b>\n\n[14 Nov 2026] Any news?",T); z=brought("Sam Roy","http://linkedin.com/in/Sam/","inv-1","[02 Nov 2026] Could you refer me?",T-9e5); o=brought("Lee Tan","https://www.linkedin.com/in/lee","c2","[01 Nov 2026] Refer me please",T)
b=g2("/referrals"); ok(sorted(names(b))==["Lee Tan","Sam Roy"] and "2 people asked you" in b and "To review <i>2</i>" in b and "Requests <i>2</i>" in b,"same person twice: one card, counted once")
ok("<summary>3 messages</summary>" in b and b.index("02 Nov 2026")<b.index("13 Nov 2026")<b.index("Any news?") and "&lt;b&gt;" in b and b.count('class="thread"')==1,"their messages nested inside, oldest first, escaped")
b=g2(f"/dashboard/r/{a}"); ok("Their messages" in b and all(d in b for d in ("02 Nov 2026","13 Nov 2026","14 Nov 2026")),"their page shows every message")
send(f"/dashboard/r/{a}/status",{"csrf":nc,"status":"declined","note":"n"},ns_)
ok([store.q("SELECT status FROM requests WHERE id=?",(x,),one=True)[0] for x in (a,z,o)]==["declined","declined","new"] and names(g2("/referrals"))==["Lee Tan"],"decided together, others untouched")
send(f"/dashboard/r/{z}/referred",{"csrf":nc},ns_); ok(store.q("SELECT COUNT(*) FROM requests WHERE status='referred' AND referred_at IS NOT NULL AND referrer_id=?",(nid,),one=True)[0]==2,"referred together")
def asked(role,score): return store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,status,fit_state,fit_score,verdict,fit_json,linkedin_url) VALUES (?,?,?,'Cara','c@example.com','new','done',?,'strong',?,'')",(nid,cid,T,score,json.dumps({"role":{"title":role,"url":"","team":"","location":""}})))
p1=asked("Designer",80); p2=asked("Engineer",90); b=g2("/referrals")
ok(names(b).count("Cara")==1 and "Asked for <b>Engineer" in b and "1 more request<" in b and f'/dashboard/r/{p1}">Designer' in b and "1 fits a role" in b,"two requests for two roles: best in front, the other inside")
b=g2(f"/dashboard/r/{p2}"); ok("Also from Cara" in b and "Designer" in b,"and linked from their page")
send(f"/dashboard/r/{p2}/status",{"csrf":nc,"status":"declined"},ns_); ok(store.q("SELECT status FROM requests WHERE id=?",(p1,),one=True)[0]=="new","separate roles are decided separately")
x=store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email) VALUES (?,0,?,'No Link','')",(nid,T)); y=store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email) VALUES (?,0,?,'No Link','')",(nid,T)); ok(names(g2("/referrals")).count("No Link")==2,"nothing to tell them apart by: never merged on a name")
ok(imports.split_messages("half a line\n\n[02 Nov 2026] hi\n\nbye")==[("","half a line"),("02 Nov 2026","hi\n\nbye")] and imports.split_messages("")==[],"threads split by date")
# --- roles loaded after the requests came in
import importlib; importlib.reload(fitcheck)  # the shared set-up swaps run() for a stand-in
fitcheck._claude_available=lambda: False
store.run("UPDATE requests SET current_title='Product Manager', cover_letter='[01 Nov 2026] Refer me for a product manager role. I have 6 years as a product manager.', years_exp='6' WHERE id=?",(o,)); fitcheck.run(o)
v=lambda i: store.q("SELECT verdict,fit_at,fit_score FROM requests WHERE id=?",(i,),one=True)
ok(v(o)["verdict"]=="needs_info","no roles yet: needs info")
job=dict(id="1",title="Product Manager",team="Product",location="Remote",url="https://x.test/1",description="Product manager with 5 years of product management experience. Roadmaps, launches.")
server.fetch_jobs.detect=lambda u: ("greenhouse","acme"); server.fetch_jobs.FETCHERS["greenhouse"]=lambda t: [job]; store.run("UPDATE users SET careers_url='https://x.test' WHERE id=?",(nid,))
send("/profile/roles",{"csrf":nc,"back":"requests"},ns_)
for _ in range(50):
    if v(o)["fit_score"]: break
    time.sleep(.1)
ok(v(o)["verdict"] in ("strong","possible"),f"loading roles checks them again ({v(o)['verdict']} {v(o)['fit_score']})")
n=[0]; run=fitcheck.run; fitcheck.run=lambda i: n.__setitem__(0,n[0]+1); time.sleep(.5); n[0]=0
store.run("UPDATE requests SET fit_at=? WHERE referrer_id=?",(time.time()+9,nid)); fitcheck.refresh_all(); ok(n[0]==0,"up to date: nothing to redo on start")
store.run("UPDATE requests SET fit_at=NULL WHERE id=?",(o,)); fitcheck.refresh_all(); ok(n[0]==1,"older than the roles: redone on start")
fitcheck._claude_available=lambda: True; fitcheck.refresh_all(); ok(n[0]==1,"never sent to Claude on its own"); fitcheck.run=run
# --- a careers page that isn't a board: its links, then Firecrawl reading it (both stubbed: no network, no credits)
server.fetch_jobs.detect=lambda u: (None,None); server.careers.board_in_page=lambda u: None
page_job=dict(job, id="pg-1", title="Growth Lead", url="https://x.test/careers/growth")
server.careers.read_page=lambda u: ("page",[page_job])
b=txt(send("/profile/roles",{"csrf":nc,"back":"requests"},ns_)); ok("Loaded 1 open role from your careers page" in b and [r["title"] for r in store.roles(nid)]==["Growth Lead"],"roles read off the page")
server.careers.read_page=lambda u: ("board","lever","acme"); server.fetch_jobs.FETCHERS["lever"]=lambda t: [job]
b=txt(send("/profile/roles",{"csrf":nc,"back":"requests"},ns_)); ok("from Lever" in b and [r["title"] for r in store.roles(nid)]==["Product Manager"],"the page's scripts lead to a board")
server.careers.read_page=lambda u: None; server.careers.find=lambda c,m="": None
b=txt(send("/profile/roles",{"csrf":nc,"back":"requests"},ns_)); ok("read roles from that page" in b and [r["title"] for r in store.roles(nid)]==["Product Manager"],"nothing found: says so, and adds nothing")
ok(len(store.roles(nid))==1,"a failed read keeps the roles already loaded")
b=txt(send("/profile/roles",{"csrf":nc,"back":"requests"},ns_)); ok("3 times today" in b,"page reading is limited to 3 a day")
# --- broadcasting a role
b=g2("/referrals?tab=posts"); m=b.split("<main>")[1]; ok("<h1>Broadcast a role</h1>" in b and "Broadcast role</span>" in b and "My page" not in b and "page-link" not in m and "Your public page" not in m and 'name="job_url"' in m,"Broadcast role replaces My page, without the page link")
b=txt(send("/broadcasts",{"csrf":nc,"title":""},ns_)); ok("Broadcast a role</h1>" in b and "job post link" in b,"a mistake stays on the form")
ok("page-link" in g2("/referrals"),"the page link stays beside Requests")
