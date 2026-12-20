"""Daily AI briefing for naufnetworks.com/ai-updates/.

One APITube request for the latest AI news, then Gemini 2.5 Flash writes an original
briefing from the top stories. Writes site/ai-updates/index.html, a dated archive page
and updates site/sitemap.xml. Needs APITUBE_API_KEY and GEMINI_API_KEY in the environment.
Standard library only.
"""
import datetime as dt, html, json, os, re, sys, urllib.error, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE_DIR = os.path.join(ROOT, 'site')
OUT_DIR = os.path.join(SITE_DIR, 'ai-updates')
SITE = 'https://naufnetworks.com'
MODEL = os.environ.get('GEMINI_MODEL') or 'gemini-3.5-flash-lite'
E = lambda s: html.escape(str(s), quote=True)


def get_json(url, headers=None, data=None):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={'Content-Type': 'application/json', 'User-Agent': 'ai-updates-bot', **(headers or {})})
    with urllib.request.urlopen(req, timeout=240) as r:
        return json.load(r)


def fetch_news(key, today):
    q = {'title': 'artificial intelligence', 'language.code': 'en',
         'published_at.start': (today - dt.timedelta(days=1)).isoformat(),
         'sort.by': 'published_at', 'sort.order': 'desc', 'per_page': '5'}
    d = get_json('https://api.apitube.io/v1/news/everything?' + urllib.parse.urlencode(q), {'X-API-Key': key})
    stories = []
    for a in d.get('results', [])[:5]:
        stories.append({'title': a.get('title', ''), 'url': a.get('href', ''),
                        'source': (a.get('source') or {}).get('domain', ''),
                        'published': a.get('published_at', ''),
                        'text': (a.get('description') or a.get('body') or '')[:1500]})
    return [s for s in stories if s['url'].startswith('http')]

API = 'https://generativelanguage.googleapis.com/v1beta/'


def flash_models(key):
    """Flash models this key can call, newest names first."""
    d = get_json(API + 'models?pageSize=200', {'x-goog-api-key': key})
    names = [m['name'].split('/', 1)[1] for m in d.get('models', [])
             if 'generateContent' in m.get('supportedGenerationMethods', []) and 'flash' in m['name']
             and not any(x in m['name'] for x in ('lite', 'image', 'tts', 'audio', 'live', 'thinking', 'exp'))]
    return sorted(names, reverse=True)


def gemini(key, body):
    """Calls MODEL; if Google no longer serves it (404), uses the newest Flash model the key can see."""
    tried = []
    for model in [MODEL, 'gemini-flash-latest']:
        try:
            print('Gemini model:', model)
            return get_json(API + 'models/%s:generateContent' % model, {'x-goog-api-key': key}, body)
        except TimeoutError:
            print('Gemini %s -> timed out' % model)
            tried.append(model)
            continue
        except urllib.error.HTTPError as e:
            print('Gemini %s -> HTTP %s: %s' % (model, e.code, e.read().decode('utf-8', 'replace')[:500]))
            if e.code != 404:
                raise
            tried.append(model)
    for model in flash_models(key):
        if model in tried:
            continue
        print('Gemini model (fallback):', model)
        return get_json(API + 'models/%s:generateContent' % model, {'x-goog-api-key': key}, body)
    raise SystemExit('No Gemini Flash model available for this key.')


PROMPT = """You are the editor of a daily AI news briefing for naufnetworks.com.
Write an ORIGINAL briefing from the stories below. Do not copy sentences from them; summarize in your own words.
Use only facts stated in the stories. Do not add facts, numbers or quotes that are not in them.
Return JSON with exactly these keys:
- "headline": an SEO-friendly title for today's briefing, max 70 characters, include "AI".
- "description": a meta description, 140-160 characters.
- "intro": 2-3 sentences on the day's main themes.
- "items": one per story you use (3 to 5), each {"heading": short heading, "summary": 2-4 sentences, "source": the story number from the list}.
- "takeaway": one sentence on why this matters for businesses.

Stories:
"""


def write_briefing(key, stories):
    listing = '\n\n'.join('[%d] %s (%s)\n%s' % (i + 1, s['title'], s['source'], s['text']) for i, s in enumerate(stories))
    body = {'contents': [{'parts': [{'text': PROMPT + listing}]}],
            'generationConfig': {'responseMimeType': 'application/json', 'temperature': 0.4}}
    d = gemini(key, body)
    text = d['candidates'][0]['content']['parts'][0]['text']
    b = json.loads(text)
    items = []
    for it in b.get('items', []):
        try:
            n = int(str(it.get('source')).strip('[] ')) - 1
        except ValueError:
            continue
        if 0 <= n < len(stories):  # citations only ever point to the fetched stories
            items.append({**it, 'story': stories[n]})
    if len(items) < 3:
        raise SystemExit('Gemini returned fewer than 3 usable items; page left unchanged.')
    b['items'] = items[:5]
    return b


STYLE = """*{box-sizing:border-box}html,body{margin:0;background:#000;color:#fff;font-family:'Roboto Mono',monospace}
body{font-size:17px;line-height:1.7}main{max-width:780px;margin:0 auto;padding:48px 22px 80px}
a{color:#05FFFF}a:hover{color:#D800FF}.c2{color:#8a8a8a}h1{font-size:30px;line-height:1.25;margin:.4em 0 .6em}
h2{font-size:21px;line-height:1.35;margin:1.8em 0 .4em}p{margin:0 0 1em}.src{font-size:14px}
nav{font-size:15px}footer{margin-top:3em;font-size:14px;color:#8a8a8a}ul{padding-left:1.2em}
@media(max-width:600px){body{font-size:15px}h1{font-size:24px}h2{font-size:18px}}"""


def page(b, day, url, archive):
    label = day.strftime('%B %d, %Y').replace(' 0', ' ')
    ld = {'@context': 'https://schema.org', '@type': 'NewsArticle', 'headline': b['headline'][:110],
          'description': b['description'], 'datePublished': day.isoformat(), 'dateModified': day.isoformat(),
          'mainEntityOfPage': url, 'image': SITE + '/og.jpg',
          'author': {'@type': 'Organization', 'name': 'Nauf Networks', 'url': SITE + '/'},
          'publisher': {'@type': 'Organization', 'name': 'Nauf Networks', 'logo': {'@type': 'ImageObject', 'url': SITE + '/apple-touch-icon.png'}},
          'citation': [it['story']['url'] for it in b['items']]}
    items = ''.join('<h2>%s</h2><p>%s</p><p class="src">Source: <a href="%s" target="_blank" rel="noopener nofollow">%s</a> (%s)</p>'
                    % (E(it.get('heading', '')), E(it.get('summary', '')), E(it['story']['url']),
                       E(it['story']['title']), E(it['story']['source'])) for it in b['items'])
    arch = ''.join('<li><a href="/ai-updates/%s/">%s</a></li>' % (d, d) for d in archive[:14])
    title = '%s | Nauf Networks' % b['headline']
    return """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>%s</title><meta name="description" content="%s"><link rel="canonical" href="%s">
<meta property="og:type" content="article"><meta property="og:title" content="%s"><meta property="og:description" content="%s">
<meta property="og:url" content="%s"><meta property="og:image" content="%s/og.jpg"><meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="/favicon.ico"><link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Roboto+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>%s</style><script type="application/ld+json">%s</script></head>
<body><main><nav><a href="/">&larr; naufnetworks.com</a> <span class="c2">/ ai-updates</span></nav>
<p class="c2">&lt;h1&gt; Daily AI Briefing &middot; %s</p><h1>%s</h1><p>%s</p>%s
<h2>Why it matters</h2><p>%s</p>
<p class="c2">Written with AI assistance from the linked reports. Check the original sources for full details.</p>
<h2>Previous briefings</h2><ul>%s</ul>
<footer>&copy; Nauf Networks &middot; <a href="https://studios.naufnetworkgroup.com/">Studio</a> &middot; <a href="https://labs.naufnetworkgroup.com/">Lab</a></footer>
</main></body></html>
""" % (E(title), E(b['description']), url, E(title), E(b['description']), url, SITE, STYLE,
       json.dumps(ld, ensure_ascii=False), label, E(b['headline']), E(b.get('intro', '')), items,
       E(b.get('takeaway', '')), arch)


def update_sitemap(days):
    urls = [SITE + '/', SITE + '/studio/byte/', SITE + '/ai-updates/'] + ['%s/ai-updates/%s/' % (SITE, d) for d in days]
    open(os.path.join(SITE_DIR, 'sitemap.xml'), 'w', encoding='utf-8', newline='\n').write(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' +
        ''.join('  <url><loc>%s</loc></url>\n' % u for u in urls) + '</urlset>\n')


def main():
    today = dt.datetime.now(dt.timezone.utc).date()
    stories = fetch_news(os.environ['APITUBE_API_KEY'], today)
    if len(stories) < 3:
        raise SystemExit('Only %d stories from APITube; page left unchanged.' % len(stories))
    b = write_briefing(os.environ['GEMINI_API_KEY'], stories)
    os.makedirs(OUT_DIR, exist_ok=True)
    day = today.isoformat()
    days = sorted({d for d in os.listdir(OUT_DIR) if re.fullmatch(r'\d{4}-\d{2}-\d{2}', d)} | {day}, reverse=True)
    os.makedirs(os.path.join(OUT_DIR, day), exist_ok=True)
    open(os.path.join(OUT_DIR, day, 'index.html'), 'w', encoding='utf-8', newline='\n').write(
        page(b, today, '%s/ai-updates/%s/' % (SITE, day), days))
    # The latest page carries the same briefing but canonicalises to its dated copy.
    open(os.path.join(OUT_DIR, 'index.html'), 'w', encoding='utf-8', newline='\n').write(
        page(b, today, '%s/ai-updates/%s/' % (SITE, day), days))
    update_sitemap(days)
    print('briefing for %s: %s' % (day, b['headline']))


if __name__ == '__main__':
    main()
