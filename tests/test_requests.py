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
ok(b.count('class="req"')==12,"to review: every new and reviewing ask is in a group once")
ok("Show 3 more" in b,"long group is folded after five")
ok(b.index("Strong fit<")<b.index("Needs info<")<b.index("No match<")<b.index("Checking fit<"),"groups in fit order")
ok("Wait" not in re.findall(r"<b>(\w+)",b) and "Done" not in re.findall(r"<b>(\w+)",b),"other stages kept out")
ok(b.count("<details class=\"group\"")==4 and len(re.findall(r'class="group"[^>]* open>',b))==1,"only the fitting group starts open")
b=get("/referrals?tab=requests&stage=waiting"); ok(b.count('class="req"')==1 and ">Wait<" in b,"waiting stage")
ok("You haven&#x27;t declined" in get("/referrals?tab=requests&stage=declined") or "You haven't declined" in get("/referrals?tab=requests&stage=declined"),"empty stage says so")
b=get("/referrals?tab=requests&by=role"); ok("Designer &lt;x&gt;" in b and "<x>" not in b and b.index("Engineer<")<b.index("No role named"),"by role, escaped, unnamed last")
ok(b.count('class="req"')==12,"by role keeps everyone")
ok(get("/referrals?tab=inbox").count('class="req"')==12,"old inbox links still work")
ok("Email me about" not in get("/referrals") and "Email me about" in get("/emails"),"email option off the page, kept behind the email link")
for s,w in ((rs,"referrer"),(cs,"candidate")):
    n=get("/",s).split("</header>")[0]; ok('href="/broadcasts"' in n and 'href="/find"' not in n,w+" menu: Broadcasts, no Find")
ok(send("/broadcasts",sid=cs)[0]==200,"signed-in broadcasts page opens"); ok('action="/find"' in get("/",cs),"candidate home has the search")
ok(">Inbox" not in get("/referrals") and "Requests" in get("/referrals"),"tab is called Requests")
sent=[]; mailer.send=lambda *a: sent.append(a)
server.mailer.send=mailer.send
