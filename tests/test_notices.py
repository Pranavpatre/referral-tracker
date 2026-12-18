"""The bell and its emails: referrers hear about new requests, candidates about what happened to theirs."""
import re
src=open('test_bcast.py').read().split("# 1. delete account")[0].replace("8803","8837")
exec(src)
mails=[]; server.mailer.send=lambda to,s,t: mails.append((to,s,t))
rid,rs,rc=user("ravi@example.com",1,1,"ravi","Acme"); cid,cs,cc=user("cara@example.com",1,0); oid,os_,oc=user("other@example.com",1,0)
store.run("UPDATE users SET name='Ravi Rao' WHERE id=?",(rid,)); store.run("UPDATE users SET name='Cara <Cole>' WHERE id=?",(cid,))
store.save_roles(rid,[dict(id="1",title="Backend Engineer",team="T",location="Pune",url="https://x.example.test/1",description="d")])
def ask(c=cid):
    q=store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,status,fit_state,role_id) VALUES (?,?,?,?,'x@example.com','new','done','1')",(rid,c,time.time(),'Cara <Cole>' if c==cid else 'Omar Other'))
    server.notice(rid,q,"asked",emailed=True); return q
get=lambda p,s: txt(send(p,sid=s)).split("</style>")[1]
def bell(s,p="/account"):
    b=get(p,s); b=b[b.index('<details class="bell"'):b.index("</details>")]
    m=re.search(r"<i>(\d+)</i>",b); return (int(m[1]) if m else 0), b
post=lambda p,s,c,**f: send(p,dict(f,csrf=c),sid=s)
n,b=bell(rs); ok(n==0 and "Nothing yet" in b,"empty bell")
did,ds,dc=user("dev@example.com",1,0)
store.run("UPDATE users SET li_name=name WHERE id=?",(did,)); x=send("/@ravi/ask",dict(csrf=dc,role_id="1",consent="1",job_desc="Builds things. "*20),ds,files={"resume":("r.pdf",PDF)}); n,b=bell(rs)
ok(n==1 and "Dev Person</b> asked you for a referral" in b and len(mails)==1 and mails[0][0]=="ravi@example.com" and "Dev Person" in mails[0][1],"sending the real form rings the referrer's bell and emails them once")
store.delete_user(did); mails.clear()
q=ask(); n,b=bell(rs)
ok(n==1 and "Cara &lt;Cole&gt;</b> asked you for a referral" in b and "Backend Engineer" in b and f'/dashboard/r/{q}"' in b,"referrer: who asked, for what, escaped, linked")
ok(bell(cs)[0]==0,"the candidate isn't told about their own request")
get(f"/dashboard/r/{q}",rs); ok(bell(rs)[0]==0,"opening the request marks it seen"); ok("asked you for a referral" in bell(rs)[1],"but it stays in the list")
q2=ask(); post("/notifications/seen",cs,cc); ok(bell(rs)[0]==1,"someone else can't mark it seen")
send("/notifications/seen",dict(csrf="wrong"),sid=rs); ok(bell(rs)[0]==1,"needs the form token")
post("/notifications/seen",rs,rc); ok(bell(rs)[0]==0,"opening the bell marks all seen")

post(f"/dashboard/r/{q}/status",rs,rc,status="declined",note=""); n,b=bell(cs)
ok(n==1 and "Ravi Rao</b> can't refer you this time" in b,"candidate: what the referrer did")
ok(not mails and server.send_status_emails()==0,"the email waits, so a wrong click can be undone")
post(f"/dashboard/r/{q}/status",rs,rc,status="waiting",note=""); n,b=bell(cs)
ok(n==1 and "needs more from you" in b and "can't refer" not in b,"changed in time: only the new status counts")
post(f"/dashboard/r/{q}/status",rs,rc,status="waiting",note="private note"); ok(bell(cs)[0]==1,"saving a note isn't news")
ok(server.send_status_emails(time.time()+601)==1 and mails[-1][0]=="cara@example.com" and mails[-1][1]=="Ravi Rao needs more from you" and "Backend Engineer" in mails[-1][2] and "private note" not in mails[-1][2] and "/unsubscribe?u=" in mails[-1][2],"then one email, without the private note")
ok(server.send_status_emails(time.time()+9999)==0,"sent once")
post(f"/dashboard/r/{q}/referred",rs,rc); ok(mails[-1][1]=="Ravi Rao referred you at Acme" and "referred you" in bell(cs)[1],"referred: bell and email at once")
ok(server.send_status_emails(time.time()+9999)==0,"and no second email for it")
get("/referrals?tab=sent",cs); ok(bell(cs)[0]==0,"opening My requests marks them seen")

post("/profile/notify",cs,cc,what="updates",back="/emails"); k=len(mails)
post(f"/dashboard/r/{q2}/status",rs,rc,status="declined",note=""); server.send_status_emails(time.time()+601)
q3=ask(); post(f"/dashboard/r/{q3}/referred",rs,rc)
ok(len(mails)==k and bell(cs)[0]==2,"emails off: the bell still works")
ok(store.q("SELECT notify_asks FROM users WHERE id=?",(cid,),one=True)["notify_asks"]==1 and "When you ask someone" in get("/emails",cs) and "When someone asks you" not in get("/emails",cs),"the switch is only for their own side")
ok("When someone asks you" in get("/emails",rs) and "When you ask someone" in get("/emails",rs),"a referrer can switch either")
q4=ask(oid); k=bell(os_)[0]; post(f"/dashboard/r/{q4}/block",rs,rc); ok(bell(os_)[0]==k,"blocking someone is silent")
i=store.run("INSERT INTO requests (referrer_id,candidate_id,created_at,name,email,source) VALUES (?,0,?,'Imp','i@example.com','linkedin')",(rid,time.time()))
k=store.q("SELECT COUNT(*) n FROM notices",one=True)["n"]; post(f"/dashboard/r/{i}/status",rs,rc,status="declined",note=""); ok(store.q("SELECT COUNT(*) n FROM notices",one=True)["n"]==k,"imported requests have no one to tell")
store.delete_user(cid); ok(store.q("SELECT COUNT(*) n FROM notices WHERE request_id IN (?,?,?) OR user_id=?",(q,q2,q3,cid),one=True)["n"]==0 and "Cara" not in bell(rs)[1],"a deleted account leaves no notices")
h=txt(send("/")); ok(all(x in h for x in ("/favicon.svg?v=","favicon-96.png?v=","apple-touch-icon")),"page links every icon")
for p,t in (("/favicon.svg?v=1","image/svg+xml"),("/favicon.ico","image/x-icon"),("/assets/favicon-96.png","image/png"),("/apple-touch-icon.png","image/png")):
    r=send(p); ok(r[0]==200 and r[2]["Content-Type"]==t and len(r[1])>100,f"{p} is {t}")
