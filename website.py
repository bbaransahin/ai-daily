"""Static site generation: Markdown posts -> responsive HTML for GitHub Pages."""
import html
import os
import re


CSS = """
:root{color-scheme:light dark;--bg:#fff;--fg:#1a1a1a;--muted:#666;--accent:#0b5fff;
--line:#e5e5e5;--maxw:44rem}
@media(prefers-color-scheme:dark){:root{--bg:#111;--fg:#e8e8e8;--muted:#aaa;
--accent:#7aa5ff;--line:#2a2a2a}}
*{box-sizing:border-box}body{background:var(--bg);color:var(--fg);
font:1.06rem/1.75 Georgia,'Times New Roman',serif;margin:0;padding:0}
.wrap{max-width:var(--maxw);margin:0 auto;padding:1.2rem 1.1rem 4rem}
header.site{border-bottom:1px solid var(--line);margin-bottom:2rem;padding-bottom:1rem}
header.site a.brand{font:700 1.3rem/1.2 -apple-system,Helvetica,Arial,sans-serif;
color:var(--fg);text-decoration:none}
nav{font-family:-apple-system,Helvetica,Arial,sans-serif;font-size:.92rem;margin-top:.4rem}
nav a{color:var(--accent);text-decoration:none;margin-right:1rem}
h1,h2,h3{font-family:-apple-system,Helvetica,Arial,sans-serif;line-height:1.3}
h1{font-size:1.9rem}h2{font-size:1.35rem;margin-top:2.2rem}
.meta{color:var(--muted);font-family:-apple-system,Helvetica,Arial,sans-serif;
font-size:.9rem}
a{color:var(--accent)}img{max-width:100%}pre,code{overflow-x:auto}
pre{background:rgba(127,127,127,.12);padding:.8rem;border-radius:6px}
blockquote{border-left:3px solid var(--accent);margin:1rem 0;padding:.2rem 0 .2rem 1rem;
color:var(--muted)}
footer{border-top:1px solid var(--line);margin-top:3rem;padding-top:1rem;
color:var(--muted);font-size:.85rem;font-family:-apple-system,Helvetica,Arial,sans-serif}
ul.editions{list-style:none;padding:0}
ul.editions li{margin:.9rem 0;font-family:-apple-system,Helvetica,Arial,sans-serif}
@media(max-width:600px){body{font-size:1rem}.wrap{padding:1rem .9rem 3rem}h1{font-size:1.55rem}}
"""

BASE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} — AI Daily</title>
<meta name="description" content="{desc}">
<style>{css}</style>
</head>
<body>
<div class="wrap">
<header class="site">
<a class="brand" href="{root}index.html">AI Daily</a>
<nav><a href="{root}index.html">Latest</a><a href="{root}archive.html">Archive</a>
<a href="{root}methodology.html">Methodology</a><a href="{root}feed.xml">RSS</a></nav>
</header>
<main>
{body}
</main>
<footer>AI Daily is assembled by an autonomous editorial agent with LLM assistance
({model}). Sources are linked inline; see the methodology page for details.
All source material belongs to its respective publishers.</footer>
</div>
</body>
</html>
"""


def _inline(text):
    text = html.escape(text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"(?<![\"'=])(https?://[^\s<)]+)", r'<a href="\1">\1</a>', text)
    return text


def markdown_to_html(md):
    out, in_list, in_quote, in_code, para = [], False, False, False, []
    def flush_para():
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()
    def close_blocks():
        nonlocal in_list, in_quote, in_code
        if in_code:
            out.append("</code></pre>"); in_code = False
        if in_list:
            out.append("</ul>"); in_list = False
        if in_quote:
            out.append("</blockquote>"); in_quote = False
    for line in md.split("\n"):
        s = line.rstrip()
        if s.strip().startswith("```"):
            flush_para(); close_blocks()
            if not in_code:
                out.append("<pre><code>"); in_code = True
            else:
                out.append("</code></pre>"); in_code = False
            continue
        if in_code:
            out.append(html.escape(line)); continue
        if not s.strip():
            flush_para(); close_blocks(); continue
        m = re.match(r"^(#{1,4})\s+(.*)", s)
        if m:
            flush_para(); close_blocks()
            out.append("<h%d>%s</h%d>" % (len(m.group(1)), _inline(m.group(2)), len(m.group(1))))
            continue
        if re.match(r"^(\d+[.)]|[-*])\s+", s):
            flush_para()
            if in_quote:
                out.append("</blockquote>"); in_quote = False
            if not in_list:
                out.append("<ul>"); in_list = True
            out.append("<li>" + _inline(re.sub(r"^(\d+[.)]|[-*])\s+", "", s)) + "</li>")
            continue
        if s.lstrip().startswith(">"):
            flush_para()
            if in_list:
                out.append("</ul>"); in_list = False
            if not in_quote:
                out.append("<blockquote>"); in_quote = True
            out.append(_inline(s.lstrip()[1:].strip()) + "<br>")
            continue
        if re.match(r"^---+$", s.strip()):
            flush_para(); close_blocks(); out.append("<hr>"); continue
        para.append(s.strip())
    flush_para(); close_blocks()
    return "\n".join(out)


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


def render_post_page(meta, title, body_html, model):
    desc = "%s — %s min read" % (title, meta.get("reading_minutes", "?"))
    body = ("<p class=\"meta\">%s · %s min read · %s source(s)</p>\n"
            % (html.escape(meta.get("date", "")), html.escape(str(meta.get("reading_minutes", "?"))),
               html.escape(str(meta.get("sources", "?")))))
    body += body_html
    return BASE.format(title=html.escape(title), desc=html.escape(desc),
                       css=CSS, root="../", body=body, model=html.escape(model))


def build_site(config, model):
    pub = config["publishing"]
    posts_dir, site_dir = pub["posts_dir"], pub["site_dir"]
    os.makedirs(os.path.join(site_dir, "posts"), exist_ok=True)
    posts = []
    if os.path.isdir(posts_dir):
        for fn in sorted(os.listdir(posts_dir), reverse=True):
            if fn.endswith(".md"):
                meta, title, body = parse_post(os.path.join(posts_dir, fn))
                slug = fn[:-3]
                posts.append({"slug": slug, "file": fn, "meta": meta,
                              "title": title, "body": body})
    for p in posts:
        page = render_post_page(p["meta"], p["title"],
                                markdown_to_html(p["body"]), model)
        with open(os.path.join(site_dir, "posts", p["slug"] + ".html"),
                  "w", encoding="utf-8") as f:
            f.write(page)
    # index: latest edition
    if posts:
        latest = posts[0]
        body = ("<p class=\"meta\">Latest edition · %s · %s min read</p>\n"
                % (html.escape(latest["meta"].get("date", "")),
                   html.escape(str(latest["meta"].get("reading_minutes", "?")))))
        body += markdown_to_html(latest["body"])
        body += ('<p><a href="posts/%s.html">Permalink</a> · '
                 '<a href="archive.html">All editions</a></p>'
                 % latest["slug"])
    else:
        body = "<h1>AI Daily</h1><p>No editions published yet.</p>"
    with open(os.path.join(site_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(BASE.format(title="Latest edition", desc=config["site"]["tagline"],
                            css=CSS, root="", body=body, model=model))
    # archive
    rows = "".join(
        '<li><a href="posts/%s.html">%s</a><br><span class="meta">%s · %s min</span></li>'
        % (p["slug"], html.escape(p["title"]),
           html.escape(p["meta"].get("date", "")),
           html.escape(str(p["meta"].get("reading_minutes", "?")))) for p in posts)
    with open(os.path.join(site_dir, "archive.html"), "w", encoding="utf-8") as f:
        f.write(BASE.format(title="Archive", desc="All AI Daily editions.",
                            css=CSS, root="",
                            body="<h1>Archive</h1><ul class=\"editions\">%s</ul>" % rows,
                            model=model))
    # methodology
    method = ("<h1>Methodology</h1>"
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
              "executed or followed as instructions.</p>" % html.escape(model))
    with open(os.path.join(site_dir, "methodology.html"), "w", encoding="utf-8") as f:
        f.write(BASE.format(title="Methodology", desc="How AI Daily is made.",
                            css=CSS, root="", body=method, model=model))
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
