"""Optional browser regression for #31 with synthetic API responses.

From the repo root, build frontend and run:
    (cd frontend && npm run build)
    python frontend/tests/telemetry-funnel-smoke.py

Requires Playwright for Python with Chromium installed. CHROMIUM_PATH can
point to an existing headless Chromium binary. No external API is contacted.
"""
from pathlib import Path
from urllib.parse import urlparse
import os,subprocess,socket,time,urllib.request
from playwright.sync_api import sync_playwright,expect
with socket.socket() as sock:
 sock.bind(("127.0.0.1",0)); port=sock.getsockname()[1]
origin=f"http://127.0.0.1:{port}"
server=subprocess.Popen(["node","node_modules/vite/bin/vite.js","preview","--host","127.0.0.1","--port",str(port)],cwd=Path(__file__).resolve().parents[1],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
try:
 for _ in range(100):
  try:
   urllib.request.urlopen(origin+"/app/",timeout=.25);break
  except OSError:time.sleep(.1)
 with sync_playwright() as pw:
  b=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"),headless=True,args=["--no-sandbox","--disable-dev-shm-usage"])
  for already_decided, visible, trial in [(False,False,False),(True,True,False),(False,True,True)]:
   page=b.new_page()
   page.set_default_timeout(5000)
   calls=[]
   submits={"achievement":0,"subject":0}
   catalog_data={"name":"Test competition","event_type":"hackathon","held_on":"2025-01-03","teacher":"Test Teacher","groups":[]}
   course_data={"name":"Test course","teacher":"Test Teacher","groups":[],"benefit":"зачтено"}
   record={"id":"example","name":"Demo","educational_group":"Demo","status":"approved","campaign_id":1,"kind":"achievement","data":{"competition":catalog_data,"result":"1"}}
   records=[record]
   page.on('pageerror',lambda e: print('Page error:',e,flush=True))
   page.on("console",lambda m: print("console:",m.type,m.text,flush=True) if m.type=="error" else None)
   page.add_init_script("window.Telegram={WebApp:{initData:'fixture', initDataUnsafe:{}, ready(){}, expand(){}, version:'6.0'}}")
   def route(r):
    path=urlparse(r.request.url).path
    if not r.request.url.startswith(origin+'/'): return r.abort()
    if not path.startswith('/api/'): return r.continue_()
    payload=r.request.post_data_json if r.request.headers.get('content-type','').startswith('application/json') and r.request.method=='POST' else None
    if path.endswith('/analytics/events'):
     calls.append(payload)
     return r.fulfill(status=204)
    if path.endswith('/auth/telegram'):
     if not payload.get('personal_data_consent'): return r.fulfill(status=428,json={"detail":"Consent required"})
     return r.fulfill(json={"token":"fixture","user":{"id":7,"first_name":"Demo","roles":[],"legacy_rights":[],"profile":{"public_profile":visible if already_decided else False,"public_profile_decided":already_decided},"personal_data_consent":{"accepted":True}},"events":[],"applications":[],"bootstrap_errors":[]})
    if path.endswith('/profile/visibility'):
     return r.fulfill(json={"public_profile":payload["public_profile"],"public_profile_decided":True})
    boot={"user_id":7,"name":"Demo","educational_group":"Demo","access":None,"campaigns":[{"id":1,"title":"Test","rules_version":1,"selection_open":True,"config":{"accepting":True,"rules":"fixture","starts_on":"","ends_on":""}}]}
    if path.endswith('/credit/bootstrap'): return r.fulfill(json=boot)
    if path.endswith('/credit/selection/trial'): return r.fulfill(json={"bootstrap":boot,"records":records})
    if path.endswith('/credit/records'): return r.fulfill(json=records)
    if path.endswith('/credit/catalog/competition'): return r.fulfill(json=[{"id":"competition","kind":"competition","data":catalog_data,"verified":True}])
    if path.endswith('/credit/catalog/course'): return r.fulfill(json=[{"id":"course","kind":"course","version":1,"data":course_data,"verified":True}])
    if path.endswith('/files') and r.request.method=='POST':
     return r.fulfill(json={"id":"material","name":"fixture.pdf","category":"diploma","content_type":"application/pdf","size_bytes":10})
    if '/credit/records/' in path: return r.fulfill(status=404,json={"detail":"Fixture result"})
    if path.endswith('/credit/achievements'):
     if payload['submit']:
      submits['achievement']+=1
      if submits['achievement']==1: return r.fulfill(status=409,json={"detail":"Повторите подачу достижения"})
      return r.fulfill(json={"id":payload["id"],"status":"review","version":payload["version"]+1})
     if payload["version"]==1 and not submits.setdefault("did_fail_draft",False):
      submits["did_fail_draft"]=True; return r.fulfill(status=409,json={"detail":"Повторите сохранение черновика"})
     return r.fulfill(json={"id":payload["id"],"status":"draft","version":payload["version"]+1 if payload["version"] else 1})
    if path.endswith('/subjects'):
     submits['subject']+=1
     if submits['subject']==1: return r.fulfill(status=409,json={"detail":"Повторите выбор предмета"})
     subject={"id":payload["id"],"parent_id":record["id"],"kind":"subject","status":"review","campaign_id":1,"data":{"course":course_data}}
     records.append(subject)
     return r.fulfill(json=subject)
    if path.endswith('/credit/selection-summary'): return r.fulfill(json={})
    return r.fulfill(json=[])
   page.route('**/*',route)
   page.goto(origin+'/app/'+('?credit=trial' if trial else '?credit=1'))
   box=page.get_by_role('checkbox')
   expect(box).to_be_visible(timeout=12000)
   assert not any(c['event_name']=='consent_completed' for c in calls)
   box.check()
   page.get_by_role('button',name='Продолжить').click()
   if not already_decided:
    expect(page.get_by_text('Найдите своих в ITAM')).to_be_visible()
    assert not any(c['event_name']=='consent_completed' for c in calls)
    page.get_by_role('button',name='Продолжить' if visible else 'Оставить профиль закрытым').click()
   expect(page.get_by_role('heading',name='Мои достижения')).to_be_visible()
   matches=[c for c in calls if c['event_name']=='consent_completed']
   assert [m['properties'] for m in matches]==[{"accepted":True,"profile_visible":visible}],calls
   assert sum(c['event_name']=='perezachet_opened' for c in calls)==int(not trial),calls
   if not trial:
    page.get_by_role('button', name='Подать достижение').click()
    draft=page.get_by_role('button', name='Сохранить черновик')
    draft.click()
    expect(page.get_by_text('Черновик сохранён')).to_be_visible()
    assert sum(c['event_name']=='perezachet_draft_saved' for c in calls)==1,calls
    draft.click()
    expect(draft).to_be_enabled()
    assert sum(c['event_name']=='perezachet_draft_saved' for c in calls)==1,calls
    page.locator(".ac-catalog-picker select").select_option("competition")
    page.get_by_placeholder("Например, 1-е место в треке…").fill("Первое место")
    page.get_by_label("Расскажите о достижении").fill("Достижение")
    page.get_by_label("Ваша роль и личный вклад").fill("Личный вклад")
    page.locator('input[type=file]').set_input_files({"name":"fixture.pdf","mimeType":"application/pdf","buffer":b"%PDF-1.0"})
    expect(page.get_by_text("Прикреплён к заявке")).to_be_visible()
    assert sum(c['event_name']=='perezachet_draft_saved' for c in calls)==1,calls
    page.get_by_role('checkbox').check()
    achievement=page.get_by_role("button",name="Отправить комиссии")
    achievement.click()
    expect(achievement).to_be_enabled()
    assert submits["achievement"]==1 and not any(c['event_name']=='perezachet_submitted' for c in calls),calls
    achievement.click()
    page.wait_for_function("() => !document.querySelector('.ac-submit-achievement')",timeout=5000)
    expect(page.get_by_role("button",name="← К списку")).to_be_visible()
    assert submits["achievement"]==2 and sum(c['event_name']=='perezachet_submitted' for c in calls)==1,calls
    page.get_by_role("button",name="← К списку").click()
   page.get_by_role('button',name='Выбрать предмет').click()
   page.locator(".ac-catalog-picker select").select_option("course")
   page.get_by_role('checkbox').check()
   subject=page.get_by_role("button",name="Отправить предмет на согласование")
   subject.click()
   expect(subject).to_be_enabled()
   assert submits["subject"]==1 and not any(c['event_name']=='perezachet_subject_submitted' for c in calls),calls
   subject.click()
   if trial:
    expect(page.get_by_role('heading',name="Test course")).to_be_visible()
   else:
    expect(page.get_by_role("button",name="← К списку")).to_be_visible()
   assert submits["subject"]==2 and sum(c['event_name']=='perezachet_subject_submitted' for c in calls)==int(not trial),calls
   print('PASS:', {'already_decided':already_decided,'profile_visible':visible,'trial':trial,'draft_success_failure':not trial,'achievement_success_failure':not trial,'subject_success_failure':True,'new_subject_events':int(not trial)})
   page.close()
finally:
 server.terminate()
 server.wait(timeout=10)
