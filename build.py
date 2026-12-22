#!/usr/bin/env python3
"""Build dist/ from site/index.template.html + data/*.json.  Run: python3 build.py

What it does
- wraps the single-file site in a proper <html lang="he" dir="rtl"> document
- moves inline base64 posters out to dist/assets/*.jpg (page weight 4MB -> ~300KB)
- injects events / banners / articles / schedule
- prerenders a real HTML page per article (/news/<slug>/) and per event (/event/<slug>/)
  with its own <title>, meta description, canonical, Open Graph and JSON-LD, so search
  engines index each page on its own; the JS app takes over after load
- writes sitemap.xml, robots.txt, _redirects
"""
import json, os, re, shutil, datetime, pathlib, hashlib, base64, html as H

ROOT = pathlib.Path(__file__).parent
SITE_URL = os.environ.get("SITE_URL", "https://nofilteril.com").rstrip("/")
IL_TODAY = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=2)).date()
TODAY = IL_TODAY.isoformat()
BRAND = "בְּלִי פִילְטֵרִים"

def load(name): return json.loads((ROOT / "data" / name).read_text(encoding="utf-8"))
def save(name, obj): (ROOT / "data" / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
def esc(s): return H.escape(str(s or ""), quote=True)

events, banners, articles = load("events.json"), load("banners.json"), load("articles.json")

# ---- auto-removal of past events / expired banners
keep = [e for e in events if datetime.date.fromisoformat(e["date"]) >= IL_TODAY - datetime.timedelta(days=1)]
if len(keep) != len(events):
    print(f"removed {len(events)-len(keep)} past events"); events = keep; save("events.json", events)
bk = [b for b in banners if datetime.date.fromisoformat(b["show_until"]) >= IL_TODAY - datetime.timedelta(days=1)]
if len(bk) != len(banners): banners = bk; save("banners.json", banners)

live = [a for a in articles if a.get("published", "2000-01-01") <= TODAY]
topics = json.loads((ROOT / "seo" / "topics.json").read_text(encoding="utf-8"))
done = {a["slug"] for a in live}
sched = [[t["publish"], t["title"]] for t in topics if t["slug"] not in done and t["publish"] > TODAY][:12]

# ---- dist skeleton
dist = ROOT / "dist"
if dist.exists(): shutil.rmtree(dist)
(dist / "assets").mkdir(parents=True)
if (ROOT / "data" / "posters").exists(): shutil.copytree(ROOT / "data" / "posters", dist / "posters")
for f in ["favicon.png", "apple-touch-icon.png", "og.jpg", "logo.png", "google775a7364d70e24bc.html"]:
    if (ROOT / "data" / f).exists(): shutil.copy(ROOT / "data" / f, dist / f)

# ---- template: split head/body, externalize big base64 images
tpl = (ROOT / "site" / "index.template.html").read_text(encoding="utf-8")
def ext_img(m):
    kind, b64 = m.group(1), m.group(2)
    if len(b64) < 30000: return m.group(0)
    raw = base64.b64decode(b64); ext = {"jpeg": "jpg", "png": "png", "webp": "webp"}[kind]
    name = hashlib.sha1(raw).hexdigest()[:12] + "." + ext
    (dist / "assets" / name).write_bytes(raw)
    return "/assets/" + name
tpl = re.sub(r'data:image/(jpeg|png|webp);base64,([A-Za-z0-9+/=]+)', ext_img, tpl)
lines = tpl.split("\n"); cut = lines.index("</style>") + 1
HEAD0, BODY0 = "\n".join(lines[:cut]), "\n".join(lines[cut:])
HEAD0 = HEAD0.replace('content="/og.jpg"', f'content="{SITE_URL}/og.jpg"')

def inj(s, key, obj):
    marker = f"/*@@{key}@@*/[]"; assert marker in s, key
    return s.replace(marker, json.dumps(obj, ensure_ascii=False), 1)
for k, v in [("EVENTS", events), ("BANNERS", banners), ("ARTICLES", live), ("SCHED", sched)]:
    BODY0 = inj(BODY0, k, v)

HOME_TITLE = re.search(r"<title>(.*?)</title>", HEAD0).group(1)
HOME_DESC = re.search(r'<meta name="description" content="([^"]*)"', HEAD0).group(1)

def page(title, desc, path, ld=None, pre=None, body_extra=None, og_type="website", og_image=None):
    head = HEAD0.replace(f"<title>{HOME_TITLE}</title>", f"<title>{esc(title)}</title>", 1)
    head = head.replace(f'<meta name="description" content="{HOME_DESC}">', f'<meta name="description" content="{esc(desc)}">', 1)
    url = SITE_URL + path
    extra = [f'<link rel="canonical" href="{url}">', f'<meta property="og:url" content="{url}">', f'<meta property="og:title" content="{esc(title)}">',
             f'<meta property="og:description" content="{esc(desc)}">', f'<meta property="og:type" content="{og_type}">', '<meta property="og:locale" content="he_IL">',
             '<meta name="twitter:card" content="summary_large_image">', f'<link rel="alternate" hreflang="he" href="{url}">']
    if og_image: extra.append(f'<meta property="og:image" content="{og_image}">')
    if ld: extra.append('<script type="application/ld+json" id="ldArticle">' + json.dumps(ld, ensure_ascii=False) + "</script>")
    if pre: extra.append("<script>window.__PRE=" + json.dumps(pre, ensure_ascii=False) + ";</script>")
    body = BODY0
    if body_extra:
        for sel, html in body_extra: body = body.replace(sel, sel + html, 1)
    return ('<!doctype html>\n<html lang="he" dir="rtl">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">\n'
            + head + "\n" + "\n".join(extra) + "\n</head>\n<body>\n" + body + "\n</body>\n</html>\n")

def write(path, content):
    # /news/<slug> -> dist/news/<slug>.html so Netlify serves the slash-less URL directly (no redirect); /news -> dist/news/index.html
    if path == "/": f = dist / "index.html"
    elif path.count("/") == 1: f = dist / path.strip("/") / "index.html"
    else: f = dist / (path.strip("/") + ".html")
    f.parent.mkdir(parents=True, exist_ok=True); f.write_text(content, encoding="utf-8")

ORG = {"@type": "Organization", "name": BRAND, "url": SITE_URL + "/", "logo": SITE_URL + "/logo.png"}
write("/", page(HOME_TITLE, HOME_DESC, "/", ld={"@context": "https://schema.org", "@type": "WebSite", "name": BRAND, "url": SITE_URL + "/", "inLanguage": "he", "publisher": ORG}))

# ---- /news
write("/news", page(f"חדשות ומדריכים למסיבות | {BRAND}", "מדריכים, טיפים וחדשות מעולם המסיבות והלילה בישראל: איך קונים כרטיס, מה לבחור בסופ״ש, ומדריכים לכל ז׳אנר.", "/news",
                    ld={"@context": "https://schema.org", "@type": "CollectionPage", "name": "חדשות ומדריכים", "url": SITE_URL + "/news", "inLanguage": "he", "isPartOf": {"@type": "WebSite", "url": SITE_URL + "/"}},
                    pre={"hash": "#news"}))

# ---- articles
def article_html(a):
    toc = "".join(f'<a href="#" data-i="{i}">{esc(s["h"])}</a>' for i, s in enumerate(a["sections"]))
    body = "".join(f'<section id="as-{i}"><h2>{esc(s["h"])}</h2>' + "".join(f"<p>{esc(p)}</p>" for p in s.get("p", [])) +
                   (("<ul>" + "".join(f"<li>{esc(x)}</li>" for x in s["list"]) + "</ul>") if s.get("list") else "") + "</section>" for i, s in enumerate(a["sections"]))
    faq = ('<section class="afaq"><h2>שאלות נפוצות</h2>' + "".join(f"<details><summary>{esc(q)}</summary><p>{esc(t)}</p></details>" for q, t in a["faq"]) + "</section>") if a.get("faq") else ""
    rel = [x for x in live if x["slug"] in (a.get("related") or [])]
    relh = ('<section class="arel"><h2>כתבות נוספות</h2><div class="agrid">' + "".join(f'<a class="acard" href="/news/{x["slug"]}"><span class="acat">{esc(x["cat"])}</span><b>{esc(x["title"])}</b><span class="adesc">{esc(x["desc"])}</span></a>' for x in rel) + "</div></section>") if rel else ""
    d = datetime.date.fromisoformat(a.get("published", TODAY)).strftime("%d.%m.%Y")
    return (f'<div class="crumb"><a href="/">{BRAND}</a> / <a href="/news">חדשות ומדריכים</a> / <span>{esc(a["cat"])}</span></div>'
            f'<article class="art"><span class="acat">{esc(a["cat"])}</span><h1>{esc(a["title"])}</h1><div class="ameta">מאת מערכת {BRAND} · עודכן {d} · {a.get("read",4)} דק׳ קריאה</div>'
            f'<p class="alead">{esc(a["intro"])}</p><nav class="atoc" aria-label="תוכן עניינים"><b>בכתבה</b>{toc}</nav>{body}{faq}{relh}</article>')

for a in live:
    path = f"/news/{a['slug']}"; url = SITE_URL + path; pub = a.get("published", TODAY)
    ld = [{"@context": "https://schema.org", "@type": "Article", "headline": a["title"], "description": a["desc"], "inLanguage": "he", "datePublished": pub, "dateModified": pub,
           "author": ORG, "publisher": ORG, "mainEntityOfPage": url, "image": SITE_URL + "/og.jpg"},
          {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n, "item": u} for i, (n, u) in enumerate([(BRAND, SITE_URL + "/"), ("חדשות ומדריכים", SITE_URL + "/news"), (a["title"], url)])]}]
    if a.get("faq"): ld.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": t}} for q, t in a["faq"]]})
    write(path, page(f"{a['title']} | {BRAND}", a["desc"], path, ld=ld, pre={"hash": "#article-" + a["slug"]}, og_type="article",
                     body_extra=[('<div class="inner" id="artBox">', article_html(a))]))

# ---- events
def img_url(v):
    if not v: return None
    if v.startswith("/"): return SITE_URL + v
    if v.startswith("http"): return v
    return None
for e in events:
    if not e.get("slug"): continue
    path = f"/event/{e['slug']}"; url = SITE_URL + path
    when = datetime.date.fromisoformat(e["date"]).strftime("%d.%m")
    price = "הרשמה בחינם" if e.get("free") else (f"כרטיסים מ־₪{int(e['price'])}" if e.get("price") else "כרטיסים")
    title = f"{e['name']} – {when} · {e.get('venue') or e.get('city','')} | {BRAND}"
    desc = (e.get("desc") or f"{e['name']} ב{e.get('venue') or e.get('city','')} בתאריך {when}. {price}. כל הפרטים, הליינאפ והקישור לכרטיסים.")[:155]
    ld = {"@context": "https://schema.org", "@type": "Event", "name": e["name"], "startDate": f"{e['date']}T{e.get('start') or '23:00'}:00+02:00", "eventStatus": "https://schema.org/EventScheduled",
          "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode", "url": url, "description": desc, "inLanguage": "he",
          "location": {"@type": "Place", "name": e.get("venue") or e.get("city", ""), "address": {"@type": "PostalAddress", "addressLocality": e.get("city", ""), "streetAddress": e.get("address", ""), "addressCountry": "IL"}},
          "organizer": ORG}
    if img_url(e.get("img")): ld["image"] = img_url(e["img"])
    if e.get("lineup"): ld["performer"] = [{"@type": "MusicGroup", "name": n} for n in e["lineup"]]
    if e.get("ticket") and e["ticket"] != "#":
        ld["offers"] = {"@type": "Offer", "url": e["ticket"], "priceCurrency": "ILS", "price": 0 if e.get("free") else (e.get("price") or 0), "availability": "https://schema.org/InStock"}
    write(path, page(title, desc, path, ld=ld, pre={"hash": "#event-" + e["slug"]}, og_type="article", og_image=img_url(e.get("img"))))

# ---- extra pages: data/pages/*.json -> /<path>  (template named in the json)
import urllib.parse
WA_SVG = '<svg viewBox="0 0 32 32" aria-hidden="true"><path d="M16 3C9 3 3.3 8.7 3.3 15.7c0 2.5.7 4.9 2 7L3 29l6.5-2.1a12.6 12.6 0 0 0 6.5 1.8c7 0 12.7-5.7 12.7-12.7S23 3 16 3zm0 23.2c-2 0-4-.6-5.7-1.6l-.4-.2-3.9 1.2 1.3-3.7-.3-.4a10.4 10.4 0 1 1 9 5.2zm5.8-7.8c-.3-.2-1.9-.9-2.2-1-.3-.1-.5-.2-.7.2l-1 1.2c-.2.2-.4.2-.7.1-.3-.2-1.3-.5-2.6-1.6a9.4 9.4 0 0 1-1.8-2.2c-.2-.3 0-.5.1-.7l.5-.6.3-.5v-.6l-1-2.4c-.3-.6-.5-.5-.7-.5h-.6c-.2 0-.6.1-.9.4-.3.3-1.2 1.1-1.2 2.8s1.2 3.3 1.4 3.5c.2.2 2.4 3.6 5.8 5 .8.4 1.4.6 1.9.7.8.3 1.5.2 2.1.1.7-.1 1.9-.8 2.2-1.6.3-.8.3-1.4.2-1.6l-.6-.3z"/></svg>'
logo_m = re.search(r'const LOGO="(data:image/png;base64,[^"]+)"', tpl)
LOGO = logo_m.group(1) if logo_m else "/logo.png"
urls_extra = []
if (ROOT / "data" / "euforia").exists(): shutil.copytree(ROOT / "data" / "euforia", dist / "euforia")
def fill(t, rep):
    for k, v in rep.items(): t = t.replace("{{" + k + "}}", v)
    return t
for pj in sorted((ROOT / "data" / "pages").glob("*.json")):
    L = json.loads(pj.read_text(encoding="utf-8"))
    t = (ROOT / "site" / L["template"]).read_text(encoding="utf-8")
    url = f"{SITE_URL}/{L['path']}"
    if L["template"].startswith("villas"):  # standalone ad landing page (no links to the main site)
        rep = {"TITLE": esc(L["title"]), "DESC": esc(L["desc"]), "URL": url, "OG": SITE_URL + L.get("og", "/og.jpg"), "LOGO": LOGO,
               "GROUP_LINK": L["group_link"], "WA_SVG": WA_SVG, "MEMBERS": esc(L.get("members", ""))}
    elif L["template"].startswith("landing"):
        ev = L["event"]; g = L["group"]
        rep = {"TITLE": esc(L["title"]), "SUBTITLE": esc(L["subtitle"]), "URL": url, "OG": SITE_URL + (ev.get("img") or "/og.jpg"), "LOGO": LOGO,
               "PHONE": L["phone"], "PHONE_DISPLAY": L.get("phone_display", ""), "WA_TEXT": urllib.parse.quote(L["wa_text"]), "WA_SVG": WA_SVG,
               "GROUP_LINK": g["link"] or "#", "GROUP_IMG": g.get("img") or "/logo.png", "GROUP_LABEL": esc(g["label"]), "GROUP_SUB": esc(g["sub"]),
               "EVENT_LINK": ev["link"] or "#", "EVENT_LABEL": esc(ev["label"]), "EVENT_SUB": esc(ev["sub"]), "EVENT_EMOJI": ev.get("emoji", ""),
               "EVENT_IMG": f'<img src="{ev["img"]}" alt="">' if ev.get("img") else ""}
    else:  # euforia
        yr = L.get("year", 2027)
        def iso(e):
            dd, mm = e["d"].split("."); return f"{yr}-{mm}-{dd}"
        def ev_html(e):
            return (f'<a class="ev" data-date="{iso(e)}" href="{e["link"]}" target="_blank" rel="noopener"><div class="ev-top"><div class="date"><b>{e["d"]}</b><span>{esc(e["dow"])}</span></div><div class="name">{esc(e["name"])}</div></div>'
                    f'<div class="bot"><div class="meta"><span>{esc(e["where"])}</span>' + (f'<span>{esc(e["sub"])}</span>' if e.get("sub") else "") + f'</div><span class="go">כרטיסים ›</span></div></a>')
        evs = ""
        for gi, (gname, gsub, gtag, gimg) in enumerate(L.get("groups", [])):
            items = [e for e in L["events"] if e["tag"] == gtag]
            if not items: continue
            n = len(items)
            evs += (f'<div class="grp"><div class="gb" style="background-image:url({gimg})"><div class="gb-fade"></div><div class="gb-t"><span class="gb-sub">{esc(gsub)}</span><b class="en">{esc(gname)}</b></div>'
                    f'<button type="button" class="gb-btn" aria-expanded="false" aria-controls="gl{gi}" aria-label="{gname}"><i>⌄</i></button></div>'
                    f'<div class="glist" id="gl{gi}" hidden>' + "".join(ev_html(e) for e in items) + "</div></div>")
        pm_lists = "".join('<div class="pm-list" data-for="%s">%s</div>' % (esc(p["name"]), "".join((f'<a class="pm-ev{" has-img" if e.get("img") else ""}" data-date="{iso(e)}" href="{e["link"]}" target="_blank" rel="noopener">' if not e.get("soon") else f'<div class="pm-ev soon{" has-img" if e.get("img") else ""}" aria-disabled="true"><span class="soon-tag">SOON</span>') + (f'<img class="th" src="{e["img"]}" alt="" loading="lazy" onerror="if(this.dataset.alt){{this.src=this.dataset.alt;this.dataset.alt=\'\'}}else{{this.remove()}}" data-alt="{e.get("img_alt","")}">' if e.get("img") else "") + f'<span class="d">{e["d"]}</span><span class="n">{esc(e["name"])}</span><span class="p">{(("מ־"+e["price"]+" ›") if e.get("price") else "בקרוב") if L.get("show_prices", True) else "›"}</span>{"</div>" if e.get("soon") else "</a>"}' for e in L["events"] if e["tag"]==p.get("tag"))) for p in L["places"])
        places = pm_lists + "".join(f'<div class="pl" style="--i:{i}" role="button" tabindex="0" data-ar="{p.get("ar","port")}" data-name="{esc(p["name"])}" data-img="{p["img"]}" data-video="{p.get("video","")}" data-pop="{esc(p.get("pop",""))}" data-kicker="{esc(p.get("kicker","הלוקיישן"))}"><img src="{p["img"]}" alt=""><span class="play" aria-hidden="true"><i></i><em>TAP TO WATCH</em></span><b>{esc(p["name"])}</b><p>{esc(p["text"])}</p></div>' for i, p in enumerate(L["places"]))
        faq = "".join(f'<details><summary>{esc(q)}</summary><p>{esc(a)}</p></details>' for q, a in L["faq"])
        gl = L.get("group_link")
        grp = (f'<a class="btn grp" href="{gl}" target="_blank" rel="noopener">{WA_SVG}הקבוצה הרשמית</a>' if gl else
               f'<a class="btn grp soon" href="https://wa.me/{L["phone"]}?text={urllib.parse.quote("היי, אשמח להצטרף לקבוצה הרשמית של אופוריה ברזיל 2027")}" target="_blank" rel="noopener"><span>הקבוצה הרשמית<b>בקרוב · כתבו לנו</b></span></a>')
        grp_en = (f'<a class="btn grp en" href="{gl}" target="_blank" rel="noopener">{WA_SVG}Official group</a>' if gl else
               f'<a class="btn grp soon en" href="https://wa.me/{L["phone"]}?text={urllib.parse.quote("היי, אשמח להצטרף לקבוצה הרשמית של אופוריה ברזיל 2027")}" target="_blank" rel="noopener"><span>Official group<b>SOON · TEXT US</b></span></a>')
        rep = {"GROUP_BTN_EN": grp_en, "TITLE": esc(L["title"]), "DESC": esc(L["desc"]), "URL": url, "OG": SITE_URL + "/euforia/hero-poster.jpg", "LOGO": LOGO, "SEASON": esc(L["season"]), "DATES": esc(L["dates"]),
               "PHONE": L["phone"], "WA_TEXT": urllib.parse.quote(L["wa_text"]), "WA_SVG": WA_SVG, "GROUP_BTN": grp, "GROUP_URL": gl or f"https://wa.me/{L['phone']}?text={urllib.parse.quote('היי, אשמח להצטרף לקבוצה הרשמית של אופוריה ברזיל 2027')}", "GROUP_SOON_LABEL": "לקבוצה", "INTRO": esc(L["intro"]), "PILLARS": "".join(f'<div class="pillar"><b>{esc(x)}</b><span>{esc(y)}</span></div>' for x, y in L.get("pillars", [])), "EVENTS": evs, "PLACES": places, "FAQ": faq}
    html_out = fill(t, rep)
    if 'id="redbtn"' not in html_out:  # /sea has its own red-button counter; every other landing page counts clicks automatically
        html_out = html_out.replace("</body>", f'<script defer src="https://vamos-trip.com/sea-clicks/c.js" data-p="{L["path"]}"></script>\n</body>')
    write("/" + L["path"], html_out)
    if L.get("sitemap", True): urls_extra.append((f"/{L['path']}", TODAY, "weekly", "0.8"))

# ---- static files
(dist / "_redirects").write_text("/news/*  /index.html  200\n/event/*  /index.html  200\n/dj/*  /index.html  200\n/cat/*  /index.html  200\n")

# short links (GitHub Pages has no server redirects, so each is a tiny HTML page)
def count_js(slug):  # counts an opening of the short link, then the redirect goes on as usual
    return ('try{var q=new URLSearchParams(location.search),r=document.referrer+navigator.userAgent,s=q.get("from")||q.get("utm_source")||(/instagram/i.test(r)?"instagram":/facebook|FBAN|FBAV/i.test(r)?"facebook":/tiktok/i.test(r)?"tiktok":/whatsapp/i.test(r)?"whatsapp":""),v=localStorage.getItem("nf_v")||"";'
            'if(!v){v=Math.random().toString(36).slice(2)+Date.now().toString(36);localStorage.setItem("nf_v",v)}'
            'navigator.sendBeacon("https://vamos-trip.com/sea-clicks/hit.php",JSON.stringify({p:"' + slug + '",k:"פתיחת הקישור",v:v,s:s}))}catch(e){}')
for slug, target in {"200": "https://chat.whatsapp.com/CJdzw9VamcF0r1BF9LfNn9"}.items():
    (dist / slug).mkdir(parents=True, exist_ok=True)
    (dist / slug / "index.html").write_text(f'<!DOCTYPE html><html lang="he" dir="rtl"><head><meta charset="utf-8"><meta name="robots" content="noindex"><noscript><meta http-equiv="refresh" content="0;url={target}"></noscript><title>מעביר לקבוצה...</title><script>{count_js(slug)}location.replace("{target}")</script></head><body><a href="{target}">לחצו כאן אם לא הועברתם</a></body></html>', encoding="utf-8")
(dist / "CNAME").write_text(SITE_URL.split("//")[1] + "\n")
(dist / ".nojekyll").write_text("")
(dist / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n")
(dist / "404.html").write_text('<!doctype html><html lang="he"><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=/"></html>')
urls = [("/", TODAY, "daily", "1.0"), ("/news", TODAY, "daily", "0.8")] + urls_extra
urls += [(f"/news/{a['slug']}", a.get("published", TODAY), "weekly", "0.7") for a in live]
urls += [(f"/event/{e['slug']}", TODAY, "daily", "0.6") for e in events if e.get("slug")]
sm = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + \
     "".join(f"<url><loc>{SITE_URL}{u}</loc><lastmod>{d}</lastmod><changefreq>{c}</changefreq><priority>{p}</priority></url>\n" for u, d, c, p in urls) + "</urlset>\n"
(dist / "sitemap.xml").write_text(sm, encoding="utf-8")
kb = (dist / "index.html").stat().st_size // 1024
print(f"built dist/: {len(events)} events, {len(banners)} banners, {len(live)} articles, {len(sched)} scheduled; index.html {kb}KB; {len(list((dist/'assets').iterdir()))} assets")
