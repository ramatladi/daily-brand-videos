"""Temporary probe (branch only)."""
import os, re, json
from collections import Counter
from playwright.sync_api import sync_playwright
from scripts.brand_video import commerce as c
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=os.environ.get("CHROME")); page=b.new_page(viewport={"width":1280,"height":720},locale="en-US")
    for path in c.DEVICE_DEPARTMENTS:
        page.goto(c.SITE+path,wait_until="domcontentloaded"); page.wait_for_timeout(3000)
        hrefs=page.locator("main a[href]").evaluate_all("l=>l.map(a=>a.getAttribute('href')+' | '+a.innerText.slice(0,40).replace(/\\n/g,' '))")
        print("PAGES",path,[h for h in hrefs if '?' in h or 'next' in h.lower() or '/page' in h][:40])
        print("BUTTONS",page.locator("main button").evaluate_all("l=>l.map(a=>a.innerText.slice(0,30))")[:30])
        print("SUBDEPTS",sorted({h for h in hrefs if '/d/' in h})[:40])
    for pg in ("?page=2","?page=3"):
        l=c.department_links(page,"/d/laptops-tablets/"+pg); print("PAGE",pg,len(l),l[:3])
    links=c.device_links(page); out=Counter(); shown=0
    for u in links:
        try:
            d=c.product_detail_at(page,u); out['ok']+=1; print("OK  ",u[-70:],[f['label'] for f in d['facts']],len(d['compares']),len(d['pairings']))
        except Exception as e:
            out[str(e)[:60]]+=1
            if shown<6:
                shown+=1
                try:
                    h=page.locator("main").first.get_by_role("heading",name=c.SPEC_HEADING).first
                    print("BAD ",u,"|",str(e)[:80],"|",json.dumps(c.section_data(h))[:900] if h.count() else "no heading")
                except Exception as x: print("BAD ",u,x)
            else: print("BAD ",u[-90:],str(e)[:60].replace("\n"," "))
    print(out)
    b.close()
