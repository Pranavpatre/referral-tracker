import re
src=open('test_bcast.py').read().split("# 1. delete account")[0].replace("8803","8811")
exec(src)
import json
rid,rs,rc=user("ravi@example.com",1,1,"ravi","Acme"); cid,cs,cc=user("cara@example.com",1,0)
def req(name,status,verdict,score,role="",state="done"):
    return store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,status,fit_state,fit_score,verdict,fit_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
      (rid,cid,time.time(),name,"x@example.com",status,state,score,verdict,json.dumps({"role":{"title":role}} if role else {})))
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
    n=get("/find",s).split("</header>")[0]; ok('href="/broadcasts"' in n and 'href="/find"' in n,w+" looking for a job: Find and Roles")
ok(send("/broadcasts",sid=cs)[0]==200,"signed-in broadcasts page opens"); ok('action="/find"' in get("/find",cs),"candidate opens on the search")
ok(">Inbox" not in get("/referrals") and "Requests" in get("/referrals"),"tab is called Requests")
sent=[]; mailer.send=lambda *a: sent.append(a)
server.mailer.send=mailer.send
