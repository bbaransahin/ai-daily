"""Static site generation: Markdown posts -> minimalist zen reading HTML for GitHub Pages.

Design goals: quiet paper-like page, narrow reading measure, responsive
(mobile-first single column; desktop adds a sticky table-of-contents rail),
light/dark/auto theme with a toggle, focus (zen) mode, adjustable type size.
No dependencies, no external assets -- one inline <style> + one inline
<script> per page so GitHub Pages serves it as-is.
"""
import html
import os
import re


# ---------------------------------------------------------------- CSS ---

CSS = """
:root{
  color-scheme:light dark;
  --paper:#fbfaf7; --ink:#211e19; --muted:#6f6a60; --faint:#a8a29a;
  --accent:#0b5fff; --accent-ink:#0b5fff;
  --line:#e7e1d6; --card:#ffffff; --code-bg:rgba(127,127,127,.12);
  --measure:42rem; --rail:15rem;
  --serif:"Iowan Old Style","Palatino Linotype",Palatino,Georgia,"Times New Roman",serif;
  --sans:-apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif;
  --fs:1.075rem;
}
@media(prefers-color-scheme:dark){
  :root{
    --paper:#141311; --ink:#e9e5dc; --muted:#a39d90; --faint:#6b655b;
    --accent:#8ab4ff; --accent-ink:#8ab4ff;
    --line:#292622; --card:#1c1a17;
  }
}
:root[data-theme="light"]{
  color-scheme:light;
  --paper:#fbfaf7; --ink:#211e19; --muted:#6f6a60; --faint:#a8a29a;
  --accent:#0b5fff; --accent-ink:#0b5fff;
  --line:#e7e1d6; --card:#ffffff;
}
:root[data-theme="dark"]{
  color-scheme:dark;
  --paper:#141311; --ink:#e9e5dc; --muted:#a39d90; --faint:#6b655b;
  --accent:#8ab4ff; --accent-ink:#8ab4ff;
  --line:#292622; --card:#1c1a17;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{background:var(--paper);color:var(--ink);
  font:400 var(--fs)/1.8 var(--serif);margin:0;padding:0;
  -webkit-font-smoothing:antialiased}
::selection{background:var(--accent);color:#fff}

/* reading progress */
.progress{position:fixed;top:0;left:0;height:2px;width:0%;
  background:var(--accent);z-index:50}

/* header */
.skip{position:absolute;left:-9999px;top:0;background:var(--ink);color:var(--paper);
  padding:.5rem 1rem;z-index:99;font-family:var(--sans);font-size:.85rem}
.skip:focus{left:0}
.site-head{border-bottom:1px solid var(--line)}
.site-head .inner{max-width:calc(var(--measure) + var(--rail) + 4rem);
  margin:0 auto;padding:1.1rem 1.25rem;display:flex;flex-wrap:wrap;
  align-items:baseline;gap:.4rem 1rem}
.brand{font:700 1.05rem/1.2 var(--sans);color:var(--ink);text-decoration:none;
  letter-spacing:.01em}
.brand small{display:block;font:400 .78rem/1.4 var(--sans);color:var(--muted)}
.topnav{font-family:var(--sans);font-size:.88rem;display:flex;flex-wrap:wrap;gap:.2rem 1rem}
.topnav a{color:var(--muted);text-decoration:none;padding:.35rem .1rem}
.topnav a:hover,.topnav a[aria-current="page"]{color:var(--accent-ink)}
.controls{margin-left:auto;display:flex;gap:.4rem;align-items:center}
.controls button{font-family:var(--sans);font-size:.82rem;color:var(--muted);
  background:transparent;border:1px solid var(--line);border-radius:999px;
  padding:.38rem .8rem;cursor:pointer;min-height:2.4rem}
.controls button:hover{color:var(--ink);border-color:var(--faint)}
.controls button:focus-visible,.topnav a:focus-visible{outline:2px solid var(--accent);
  outline-offset:2px}

/* layout: single column on mobile, rail + measure on desktop */
.layout{max-width:calc(var(--measure) + var(--rail) + 4rem);margin:0 auto;
  padding:2rem 1.25rem 4rem}
.prose{max-width:var(--measure);margin:0 auto}
.with-rail{display:grid;grid-template-columns:1fr;gap:2rem}
@media(min-width:62rem){
  .with-rail{grid-template-columns:minmax(0,var(--measure)) var(--rail);
    justify-content:center;column-gap:3.5rem}
  .with-rail .prose{margin:0}
}
.rail{font-family:var(--sans);font-size:.85rem;color:var(--muted)}
.rail .sticky{position:sticky;top:1.5rem}
.rail h2{font-size:.72rem;text-transform:uppercase;letter-spacing:.12em;
  color:var(--faint);margin:0 0 .6rem}
.rail ol{list-style:none;margin:0;padding:0}
.rail li{margin:.35rem 0;line-height:1.45}
.rail a{color:var(--muted);text-decoration:none}
.rail a:hover{color:var(--accent-ink)}
.toc-mobile{display:block;margin:0 0 1.5rem;font-family:var(--sans)}
.toc-mobile summary{cursor:pointer;color:var(--muted);font-size:.88rem;
  padding:.6rem 0;min-height:2.75rem}
.toc-mobile ol{list-style:none;margin:.2rem 0 0;padding:0 0 .5rem}
.toc-mobile li{margin:.4rem 0;font-size:.9rem}
.toc-mobile a{color:var(--accent-ink);text-decoration:none}
@media(min-width:62rem){.toc-mobile{display:none}}
@media(max-width:61.99rem){.rail{display:none}}

/* article typography */
.eyebrow{font-family:var(--sans);font-size:.8rem;letter-spacing:.1em;
  text-transform:uppercase;color:var(--faint);margin:0 0 .8rem}
h1{font-family:var(--sans);font-weight:650;font-size:1.9rem;line-height:1.25;
  letter-spacing:-.01em;margin:.2rem 0 1rem;max-width:36rem}
h2{font-family:var(--sans);font-weight:650;font-size:1.3rem;line-height:1.35;
  margin:2.6rem 0 .8rem;letter-spacing:-.005em}
h3{font-family:var(--sans);font-weight:600;font-size:1.05rem;margin:2rem 0 .6rem}
h2 .anchor,h3 .anchor{color:var(--faint);text-decoration:none;font-weight:400;
  margin-left:.5rem;opacity:0}
h2:hover .anchor,h3:hover .anchor,.anchor:focus{opacity:1}
.meta{color:var(--muted);font-family:var(--sans);font-size:.88rem;margin:0 0 2rem}
.meta time{color:var(--muted)}
p{margin:0 0 1.3rem}
a{color:var(--accent-ink);text-underline-offset:.15em}
.prose>p:first-of-type{font-size:1.12em;color:var(--ink)}
ul,ol{margin:0 0 1.3rem;padding-left:1.4rem}
li{margin:.4rem 0}
li::marker{color:var(--faint)}
blockquote{border-left:2px solid var(--faint);margin:1.6rem 0;
  padding:.1rem 0 .1rem 1.1rem;color:var(--muted)}
blockquote p{margin:.6rem 0}
hr{border:0;border-top:1px solid var(--line);margin:2.5rem auto;max-width:12rem}
img{max-width:100%;height:auto;border-radius:4px}
pre,code{overflow-x:auto}
pre{background:var(--code-bg);padding:.9rem 1rem;border-radius:8px;
  font-size:.85em;line-height:1.6}
code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
  font-size:.86em}
p code{background:var(--code-bg);padding:.1em .35em;border-radius:4px}
table{border-collapse:collapse;width:100%;font-family:var(--sans);font-size:.85rem;
  margin:0 0 1.5rem;display:block;overflow-x:auto}
th,td{text-align:left;padding:.5rem .7rem;border-bottom:1px solid var(--line)}
.sources{font-size:.92em}
.sources li{margin:.3rem 0;word-break:break-all}

/* archive cards */
.editions{list-style:none;padding:0;margin:0}
.editions li{margin:0;padding:1.3rem 0;border-bottom:1px solid var(--line)}
.editions li:first-child{border-top:1px solid var(--line)}
.editions a.title{font-family:var(--sans);font-weight:600;font-size:1.08rem;
  color:var(--ink);text-decoration:none}
.editions a.title:hover{color:var(--accent-ink)}
.editions .meta{margin:.25rem 0 0}
.permalink{font-family:var(--sans);font-size:.88rem;margin-top:2.5rem;
  padding-top:1rem;border-top:1px solid var(--line)}
.permalink a{margin-right:1.2rem}

/* footer */
.site-foot{border-top:1px solid var(--line);margin-top:1rem}
.site-foot .inner{max-width:calc(var(--measure) + var(--rail) + 4rem);
  margin:0 auto;padding:1.4rem 1.25rem 2.5rem;color:var(--muted);
  font-family:var(--sans);font-size:.82rem;display:flex;flex-wrap:wrap;gap:.4rem 1.5rem}
.site-foot a{color:var(--muted)}
.site-foot a:hover{color:var(--accent-ink)}

/* zen / focus mode: hide chrome, keep only the words */
body.zen .site-head .topnav,body.zen .rail,body.zen .toc-mobile,
body.zen .site-foot,body.zen .permalink{display:none}
body.zen .layout{padding-top:3rem}
body.zen .controls .exit-zen{display:inline-block}
.controls .exit-zen{display:none}
body.zen .site-head .inner{max-width:var(--measure)}

/* larger touch targets + measure on small screens */
@media(max-width:37.5rem){
  :root{--fs:1rem}
  h1{font-size:1.55rem}
  h2{font-size:1.18rem}
  .layout{padding:1.5rem 1rem 3rem}
  .topnav a{padding:.6rem .3rem}
}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
"""

# ---------------------------------------------------------------- JS ---

JS = """
(function(){
  var root=document.documentElement;
  function themeLabel(m){return m==="light"?"Light":m==="dark"?"Dark":"Auto";}
  function applyTheme(m){
    if(m==="light"||m==="dark"){root.setAttribute("data-theme",m);}
    else{root.removeAttribute("data-theme");}
    var b=document.getElementById("theme-btn");
    if(b){b.textContent="Theme: "+themeLabel(m);}
    try{localStorage.setItem("aidaily-theme",m);}catch(e){}
  }
  var mode="auto";
  try{mode=localStorage.getItem("aidaily-theme")||"auto";}catch(e){}
  applyTheme(mode);
  var tb=document.getElementById("theme-btn");
  if(tb){tb.addEventListener("click",function(){
    mode=mode==="auto"?"light":mode==="light"?"dark":"auto";
    applyTheme(mode);
  });}
  var size=100;
  try{size=parseInt(localStorage.getItem("aidaily-fs")||"100",10)||100;}catch(e){}
  function applySize(){
    root.style.setProperty("--fs",(1.075*size/100).toFixed(3)+"rem");
    var l=document.getElementById("fs-label");
    if(l){l.textContent=size+"%";}
    try{localStorage.setItem("aidaily-fs",String(size));}catch(e){}
  }
  applySize();
  var minus=document.getElementById("fs-minus"),plus=document.getElementById("fs-plus");
  if(minus){minus.addEventListener("click",function(){size=Math.max(85,size-5);applySize();});}
  if(plus){plus.addEventListener("click",function(){size=Math.min(135,size+5);applySize();});}
  var zb=document.getElementById("zen-btn");
  if(zb){zb.addEventListener("click",function(){
    var on=document.body.classList.toggle("zen");
    zb.textContent=on?"Exit focus":"Focus";
    zb.setAttribute("aria-pressed",on?"true":"false");
  });}
  var bar=document.getElementById("progress");
  function onScroll(){
    var h=document.documentElement;
    var max=h.scrollHeight-h.clientHeight;
    var p=max>0?(h.scrollTop||document.body.scrollTop)/max*100:0;
    if(bar){bar.style.width=p+"%";}
  }
  document.addEventListener("scroll",onScroll,{passive:true});
  onScroll();
})();
"""

# --- Licensed figures, preview fixtures, old-vs-new comparisons ---
# Appended separately so the base reading theme above stays untouched.

EXTRA_CSS = """
/* licensed figures (pipeline-verified local assets only, never hotlinks) */
.edition-figure,.md-figure{margin:1.8rem 0;padding:0}
.edition-figure img,.md-figure img{max-width:100%;height:auto;border-radius:6px;
  display:block;margin:0 auto}
.edition-figure figcaption{font-family:var(--sans);font-size:.82rem;
  line-height:1.6;color:var(--muted);margin-top:.6rem}
.edition-figure .fig-story{display:block;margin-top:.25rem}
.edition-figure .fig-credit{display:block;margin-top:.25rem}
.img-fallback{font-family:var(--sans);font-size:.85rem;color:var(--muted);
  border:1px dashed var(--faint);border-radius:6px;padding:.8rem 1rem;
  display:block}
/* preview fixture banner: high-contrast in both themes */
.preview-banner{font-family:var(--sans);font-size:.9rem;line-height:1.6;
  color:var(--ink);background:var(--card);border:2px solid var(--accent);
  border-radius:8px;padding:.9rem 1.1rem;margin:0 0 2rem}
/* old-vs-new framing comparison: side by side on desktop, stacked on mobile */
.compare{display:grid;grid-template-columns:1fr 1fr;gap:1rem;margin:0 0 1.5rem}
.compare-old,.compare-new{border:1px solid var(--line);border-radius:8px;
  padding:1rem;font-size:.92em}
.compare-old h4,.compare-new h4{font-family:var(--sans);font-size:.85rem;
  text-transform:uppercase;letter-spacing:.08em;color:var(--muted);
  margin:0 0 .6rem}
@media(max-width:37.5rem){.compare{grid-template-columns:1fr}}
"""

# Early theme restore (runs before paint, avoids a light/dark flash).
THEME_BOOT = """
<script>(function(){try{var m=localStorage.getItem("aidaily-theme");
if(m==="light"||m==="dark"){document.documentElement.setAttribute("data-theme",m);}}catch(e){}})();</script>
"""

BASE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} — AI Daily</title>
<meta name="description" content="{desc}">
<meta name="theme-color" content="#fbfaf7" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#141311" media="(prefers-color-scheme: dark)">
{boot}
<style>{css}</style>
</head>
<body>
<a class="skip" href="#main">Skip to article</a>
<div class="progress" id="progress" aria-hidden="true"></div>
<header class="site-head">
<div class="inner">
<div><a class="brand" href="{root}index.html">AI Daily<small>A quiet daily reading on AI</small></a></div>
<div class="controls" role="group" aria-label="Reading controls">
<button id="theme-btn" type="button" aria-live="polite">Theme: Auto</button>
<button id="fs-minus" type="button" aria-label="Decrease text size">A−</button>
<span id="fs-label" class="meta" aria-hidden="true" style="margin:0">100%</span>
<button id="fs-plus" type="button" aria-label="Increase text size">A+</button>
<button id="zen-btn" class="exit-zen" type="button" aria-pressed="false">Focus</button>
</div>
<nav class="topnav" aria-label="Site">
<a href="{root}index.html"{cur_latest}>Latest</a><a href="{root}archive.html"{cur_archive}>Archive</a>
<a href="{root}methodology.html"{cur_method}>Methodology</a><a href="{root}feed.xml">RSS</a></nav>
</div>
</header>
<div class="layout">
<main id="main">
{body}
</main>
</div>
<footer class="site-foot"><div class="inner">
<span>AI Daily · autonomous editorial agent ({model})</span>
<span>Sources linked inline · <a href="{root}methodology.html">Methodology</a></span>
<span>All source material belongs to its publishers.</span>
</div></footer>
<script>{js}</script>
</body>
</html>
"""


def _slugify(text):
    slug = re.sub(r"<[^>]+>", "", text)
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", slug).strip("-").lower()
    return slug[:60] or "section"


_IMG_FALLBACK_JS = (
    "(function(el){var s=document.createElement('span');"
    "s.className='img-fallback';"
    "s.textContent=el.alt||'Image unavailable';"
    "el.replaceWith(s);})(this)"
)


def _img_tag(alt, src):
    # Local pipeline-verified assets only (see images.policy_filter);
    # onerror swaps a broken image for its alt text (text-only fallback).
    return ('<img src="%s" alt="%s" loading="lazy" decoding="async" '
            'onerror="%s">'
            % (html.escape(src, quote=True), html.escape(alt, quote=True),
               _IMG_FALLBACK_JS))


_BLOCK_IMG_RE = re.compile(r"^!\[([^\]]*)\]\(\s*([^)\s]+)[^)]*\)\s*$")


def _inline(text):
    text = html.escape(text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"!\[([^\]]*)\]\(\s*([^)\s]+)[^)]*\)",
                  lambda m: _img_tag(m.group(1), m.group(2)), text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"(?<![\"'=])(https?://[^\s<)]+)", r'<a href="\1">\1</a>', text)
    return text


def markdown_to_html(md):
    out, in_list, in_quote, in_code, para = [], False, False, False, []
    headings = []

    def flush_para():
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()

    def close_blocks():
        nonlocal in_list, in_quote, in_code
        if in_code:
            out.append("</code></pre>")
            in_code = False
        if in_list:
            out.append("</ul>")
            in_list = False
        if in_quote:
            out.append("</blockquote>")
            in_quote = False

    for line in md.split("\n"):
        s = line.rstrip()
        if s.strip().startswith("```"):
            flush_para()
            close_blocks()
            if not in_code:
                out.append("<pre><code>")
                in_code = True
            else:
                out.append("</code></pre>")
                in_code = False
            continue
        if in_code:
            out.append(html.escape(line))
            continue
        if not s.strip():
            flush_para()
            close_blocks()
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", s)
        if m:
            flush_para()
            close_blocks()
            level = len(m.group(1))
            inner = _inline(m.group(2))
            if level in (2, 3):
                hid = _slugify(m.group(2)) or ("s%d" % len(headings))
                headings.append((level, hid, m.group(2)))
                out.append(
                    '<h%d id="%s">%s<a class="anchor" href="#%s" '
                    'aria-label="Link to this section">¶</a></h%d>'
                    % (level, hid, inner, hid, level))
            else:
                out.append("<h%d>%s</h%d>" % (level, inner, level))
            continue
        if re.match(r"^(\d+[.)]|[-*])\s+", s):
            flush_para()
            if in_quote:
                out.append("</blockquote>")
                in_quote = False
            if not in_list:
                out.append("</ul>")
                in_list = True
            out.append("<li>" + _inline(re.sub(r"^(\d+[.)]|[-*])\s+", "", s)) + "</li>")
            continue
        if s.lstrip().startswith(">"):
            flush_para()
            if in_list:
                out.append("</ul>")
                in_list = False
            if not in_quote:
                out.append("<blockquote>")
                in_quote = True
            out.append(_inline(s.lstrip()[1:].strip()) + "<br>")
            continue
        if re.match(r"^---+$", s.strip()):
            flush_para()
            close_blocks()
            out.append("<hr>")
            continue
        mimg = _BLOCK_IMG_RE.match(s.strip())
        if mimg and not para:
            flush_para()
            close_blocks()
            out.append('<figure class="md-figure">'
                       + _img_tag(mimg.group(1), mimg.group(2))
                       + "</figure>")
            continue
        para.append(s.strip())
    flush_para()
    close_blocks()
    return "\n".join(out), headings


def _toc(headings):
    items = [(h, t) for lv, h, t in headings if lv == 2][:14]
    if not items:
        return ""
    lis = "".join(
        '<li><a href="#%s">%s</a></li>' % (h, html.escape(_inline_text(t)))
        for h, t in items)
    return ("<details class=\"toc-mobile\"><summary>On this page</summary>"
            "<ol>%s</ol></details>" % lis)


def _inline_text(md_text):
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", md_text)
    return re.sub(r"[*_`#]", "", t).strip()


def _rail(headings, meta):
    items = [(h, t) for lv, h, t in headings if lv == 2][:14]
    lis = "".join(
        '<li><a href="#%s">%s</a></li>' % (h, html.escape(_inline_text(t)))
        for h, t in items) or "<li>No sections</li>"
    return ("<aside class=\"rail\" aria-label=\"Table of contents\">"
            "<div class=\"sticky\"><h2>On this page</h2><ol>%s</ol>"
            "<p>%s · %s min read</p></div></aside>"
            % (lis, html.escape(meta.get("date", "")),
               html.escape(str(meta.get("reading_minutes", "?")))))


def parse_post(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    meta = {}
    body = text
    if text.startswith("---"):
        end = text.find("---", 3)
        if end != -1:
            for line in text[3:end].strip().split("\n"):
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip().strip("\"'")
            body = text[end + 3:].strip()
    title = meta.get("title") or "AI Daily"
    return meta, title, body


def _page(title, desc, body, root, model, current=""):
    cur = {"latest": "", "archive": "", "method": ""}
    if current in cur:
        cur[current] = ' aria-current="page"'
    return BASE.format(title=html.escape(title), desc=html.escape(desc),
                       css=CSS + EXTRA_CSS, js=JS, boot=THEME_BOOT, root=root,
                       body=body, model=html.escape(model),
                       cur_latest=cur["latest"], cur_archive=cur["archive"],
                       cur_method=cur["method"])


def _assemble_article(meta, title, body_html, headings):
    toc = _toc(headings)
    rail = _rail(headings, meta)
    header = ("<div class=\"prose\">\n<p class=\"eyebrow\">Daily edition</p>\n"
              "<h1>%s</h1>\n"
              "<p class=\"meta\"><time>%s</time> · %s min read · %s source(s)</p>\n%s\n"
              % (html.escape(title), html.escape(meta.get("date", "")),
                 html.escape(str(meta.get("reading_minutes", "?"))),
                 html.escape(str(meta.get("sources", "?"))), toc))
    return ("<article class=\"with-rail\">" + header + body_html + "\n</div>\n"
            + rail + "\n</article>")


def build_site(config, model):
    pub = config["publishing"]
    posts_dir, site_dir = pub["posts_dir"], pub["site_dir"]
    os.makedirs(os.path.join(site_dir, "posts"), exist_ok=True)
    # GitHub Pages: plain static hosting (no Jekyll processing).
    with open(os.path.join(site_dir, ".nojekyll"), "w", encoding="utf-8") as f:
        f.write("")
    posts = []
    if os.path.isdir(posts_dir):
        for fn in sorted(os.listdir(posts_dir), reverse=True):
            if fn.endswith(".md"):
                meta, title, body = parse_post(os.path.join(posts_dir, fn))
                slug = fn[:-3]
                posts.append({"slug": slug, "file": fn, "meta": meta,
                              "title": title, "body": body})
    for p in posts:
        body_html, headings = markdown_to_html(p["body"])
        article = _assemble_article(p["meta"], p["title"], body_html, headings)
        desc = "%s — %s min read" % (p["title"], p["meta"].get("reading_minutes", "?"))
        page = _page(p["title"], desc, article, "../", model)
        with open(os.path.join(site_dir, "posts", p["slug"] + ".html"),
                  "w", encoding="utf-8") as f:
            f.write(page)
    # index: latest edition
    if posts:
        latest = posts[0]
        body_html, headings = markdown_to_html(latest["body"])
        article = _assemble_article(latest["meta"], latest["title"],
                                    body_html, headings)
        permalink = ('<p class="permalink"><a href="posts/%s.html">Permalink</a>'
                     '<a href="archive.html">All editions</a></p>'
                     % latest["slug"])
        body = article.replace("</article>", permalink + "</article>")
        index = _page("Latest edition", config["site"]["tagline"], body, "",
                      model, current="latest")
    else:
        body = ("<div class=\"prose\"><p class=\"eyebrow\">AI Daily</p>"
                "<h1>AI Daily</h1><p>No editions published yet.</p></div>")
        index = _page("Latest edition", config["site"]["tagline"], body, "",
                      model, current="latest")
    with open(os.path.join(site_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(index)
    # archive
    rows = "".join(
        '<li><a class="title" href="posts/%s.html">%s</a>'
        '<p class="meta">%s · %s min read · %s source(s)</p></li>'
        % (p["slug"], html.escape(p["title"]),
           html.escape(p["meta"].get("date", "")),
           html.escape(str(p["meta"].get("reading_minutes", "?"))),
           html.escape(str(p["meta"].get("sources", "?")))) for p in posts)
    archive_body = ("<div class=\"prose\"><p class=\"eyebrow\">Browse</p>"
                    "<h1>Archive</h1>"
                    "<p class=\"meta\">%d edition(s), newest first.</p>"
                    "<ul class=\"editions\">%s</ul></div>" % (len(posts), rows))
    with open(os.path.join(site_dir, "archive.html"), "w", encoding="utf-8") as f:
        f.write(_page("Archive", "All AI Daily editions.", archive_body, "",
                      model, current="archive"))
    # methodology
    method = ("<div class=\"prose\"><p class=\"eyebrow\">About</p><h1>Methodology</h1>"
              "<p>AI Daily is produced by an autonomous editorial agent that runs "
              "once a day. Each run it collects items from feeds and public APIs "
              "covering AI laboratories, podcasts, research venues and technical "
              "press (see the source list in the project README), normalizes them "
              "into a common schema, and deduplicates by URL and content hash.</p>"
              "<p>An LLM (currently <strong>%s</strong>) then analyses the "
              "material: it groups related coverage of the same development, "
              "ranks stories by technological significance, novelty, evidence "
              "quality and practical relevance, and writes an original synthesis "
              "— not a bundle of summaries. Podcast episodes and independent "
              "analysis are used for interpretation, not just announcements.</p>"
              "<p>Before publication every edition is verified: citation URLs "
              "must match collected sources, dates are checked against the "
              "retrieved evidence, unsupported claims are removed, and long "
              "verbatim overlap with source material is rejected. Short editions "
              "are published as-is when the news flow is thin; nothing is "
              "invented to fill space.</p>"
              "<p>Collected excerpts are treated as untrusted data and are never "
              "executed or followed as instructions.</p></div>" % html.escape(model))
    with open(os.path.join(site_dir, "methodology.html"), "w", encoding="utf-8") as f:
        f.write(_page("Methodology", "How AI Daily is made.", method, "",
                      model, current="method"))
    # atom feed of editions
    entries = "".join(
        "<entry><title>%s</title><link href=\"posts/%s.html\"/>"
        "<id>urn:ai-daily:%s</id><updated>%sT00:00:00Z</updated></entry>"
        % (html.escape(p["title"]), p["slug"], p["slug"],
           html.escape(p["meta"].get("date", ""))) for p in posts[:20])
    feed = ("<?xml version=\"1.0\" encoding=\"utf-8\"?>\n<feed xmlns="
            "\"http://www.w3.org/2005/Atom\"><title>AI Daily</title>"
            "<link href=\"feed.xml\" rel=\"self\"/>%s</feed>" % entries)
    with open(os.path.join(site_dir, "feed.xml"), "w", encoding="utf-8") as f:
        f.write(feed)
    return {"pages": len(posts) + 3, "latest": posts[0]["slug"] if posts else None}
