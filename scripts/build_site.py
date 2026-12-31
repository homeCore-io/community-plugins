#!/usr/bin/env python3
"""Build the site into public/ from the index.

    python scripts/build_site.py [--index public/index.json] [--status public/status.json]
                                 [--out public] [--docs .] [--icons public/icons]

Writes index.html (browse), plugin/<name>/index.html (one per plugin),
list-your-plugin/index.html (the steps, then CONTRIBUTING.md), rules/index.html
(RULES.md) and status/index.html (why a release was not listed).

Everything shown comes from the index: discover.py copies each registration's
details into it, so the site and homeCore read the same thing. A plugin's icon
is the file discover.py checked and kept in icons/ beside the index.

Every value that came from an author is escaped where it lands, in HTML and in
addresses, and a plugin's folder name is checked before it is used as a path.
The pages allow no script or style but the two built in here (see CSP below),
so even a value that slipped through could not run.
"""
import argparse
import base64
import hashlib
import html
import json
import os
import re
import shutil
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import store  # noqa: E402

DOCS_URL = "https://homecore.io/docs/plugins/developing-plugins"
FONTS = "https://fonts.googleapis.com/css2?family=Figtree:wght@400;500;600;700&family=IBM+Plex+Mono:wght@500;600&display=swap"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def e(value):
    """Escape for HTML text and for a quoted attribute."""
    return html.escape(str(value), quote=True)


CSS = """
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:#0a0d11;color:#e9edf2;font:500 15px/22px Figtree,system-ui,sans-serif;overflow-wrap:anywhere}
a{color:#f2b544;text-decoration:none}a:hover{color:#f7c866}
a:focus-visible,button:focus-visible,input:focus-visible,summary:focus-visible{outline:2px solid #f2b544;outline-offset:2px}
.wrap{max-width:1120px;margin:0 auto;padding:16px}
.shell{background:#161a21;border:1px solid #2a303b;border-radius:16px;overflow:hidden}
.top{display:flex;align-items:center;gap:6px 18px;padding:14px 20px;border-bottom:1px solid #2a303b;flex-wrap:wrap}
.brand{font-weight:700;font-size:16px;flex:1 1 200px;color:#e9edf2}.brand:hover{color:#e9edf2}.brand span{color:#f2b544}
.top nav{display:flex;gap:6px 18px;flex-wrap:wrap}
.top nav a{color:#c3cad4;font-weight:600;font-size:14px;padding:6px 0}.top nav a:hover,.top nav a[aria-current]{color:#e9edf2}
.hero{padding:28px 20px 8px;display:flex;flex-direction:column;gap:10px}
h1{margin:0;font-size:30px;line-height:36px;font-weight:700}
h2,.h2{margin:0;font-size:24px;line-height:30px;font-weight:700}
.lede{margin:0;color:#c3cad4;max-width:640px}
.cap{font:500 13px/18px Figtree,system-ui,sans-serif;color:#9aa4b2;margin:0}
.lab{font:600 11px/16px Figtree,system-ui,sans-serif;letter-spacing:.08em;text-transform:uppercase;color:#9aa4b2;margin:0}
.mono{font-family:'IBM Plex Mono',ui-monospace,monospace;font-size:13px}
.filters{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:6px}
.filters[hidden]{display:none}
.search{flex:1 1 240px;max-width:360px;min-width:0;height:36px;border-radius:10px;border:1px solid #353c49;background:#0d1015;color:#e9edf2;font:500 16px/20px Figtree,system-ui,sans-serif;padding:0 12px}
.search::placeholder{color:#6f7887}
.chip{font:600 13px/18px Figtree,system-ui,sans-serif;padding:6px 12px;border-radius:999px;border:1px solid #353c49;background:transparent;color:#e9edf2;cursor:pointer;white-space:nowrap}
.chip[aria-pressed=true]{background:#2e2410;border-color:#f2b544;color:#f7c866}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:12px;padding:16px 20px 20px;list-style:none;margin:0}
.card{display:flex;flex-direction:column;gap:8px;height:100%;padding:14px;background:#12161c;border:1px solid #2a303b;border-radius:16px;color:#e9edf2;min-width:0}
.card:hover{border-color:#353c49;color:#e9edf2}
.cards li[hidden]{display:none}
.head{display:flex;gap:10px;align-items:center;min-width:0}
.head>div{min-width:0}
.kind{width:32px;height:32px;border-radius:10px;background:#202630;color:#c3cad4;display:flex;align-items:center;justify-content:center;flex:none;font-weight:700}
.kind.big{width:48px;height:48px;font-size:20px}
.kind.step{background:#2e2410;color:#f7c866}
.kind.icon{background:#f1f3f6;padding:4px;overflow:hidden}
.kind.icon.big{padding:6px}
.kind.icon picture{display:block;width:100%;height:100%}
.kind.icon img{display:block;width:100%;height:100%;object-fit:contain}
@media (prefers-color-scheme:dark){.kind.icon.both{background:#202630}}
.name{font-weight:600;font-size:15px;line-height:20px}
.card p{margin:0;font-size:13px;line-height:19px;color:#c3cad4}
.foot{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:auto}
.foot .cap{margin-left:auto}
.tag{display:inline-flex;align-items:center;gap:6px;font:600 12px/16px Figtree,system-ui,sans-serif;padding:4px 10px;border-radius:999px;white-space:nowrap}
.tag.open{background:#16261c;color:#7fd6a0}.tag.closed{background:#262a33;color:#c3cad4}.tag.gone{background:#33191b;color:#ff9a9a}
.dot{width:8px;height:8px;border-radius:50%;background:#e5484d;flex:none}
.none{padding:8px 20px 24px;color:#c3cad4}.none[hidden]{display:none}
.use{margin:0 20px 20px;padding:14px 16px;border-radius:12px;background:#12161c;border:1px solid #2a303b;display:flex;gap:14px;align-items:center;flex-wrap:wrap}
.use>div{flex:1 1 240px;min-width:0}.use b{font-weight:600}
.btn{font:600 13px/20px Figtree,system-ui,sans-serif;min-height:36px;padding:8px 14px;border-radius:10px;border:1px solid #353c49;background:#202630;color:#e9edf2;display:inline-flex;align-items:center}
.btn:hover{color:#e9edf2;border-color:#4a5262}
.cols{display:flex;gap:24px;flex-wrap:wrap;padding:24px 20px}
.main{flex:2 1 360px;min-width:0;display:flex;flex-direction:column;gap:12px}
.side{flex:1 1 240px;min-width:0}
.half{flex:1 1 320px;min-width:0;display:flex;flex-direction:column;gap:16px}
.box{background:#12161c;border:1px solid #2a303b;border-radius:16px;min-width:0}
.notice{background:#2e2410;border:1px solid #5a4520;border-radius:12px;padding:12px 14px;color:#f7c866;font-size:13px;line-height:19px;margin:0}
.notice.gone{background:#33191b;border-color:#6b2a2e;color:#ff9a9a}
.ver{padding:10px 16px;border-top:1px solid #232934;font-size:14px;line-height:20px}
.ver:first-child{border-top:0}
.ver summary{display:flex;gap:6px 12px;align-items:center;flex-wrap:wrap;cursor:pointer;list-style:none}
.ver summary::-webkit-details-marker{display:none}
.ver .v{font-weight:600;min-width:52px}
.ver .cap{flex:1 1 200px}
.key{font:500 11px/16px 'IBM Plex Mono',ui-monospace,monospace;color:#6f7887}
.files{margin:10px 0 2px;padding:0;list-style:none;display:flex;flex-direction:column;gap:8px}
.files .key{display:block;color:#9aa4b2}
.facts{padding:6px 16px 10px}
.facts .badges{padding:10px 0;display:flex;gap:6px;flex-wrap:wrap}
.fact{display:flex;gap:12px;padding:8px 0;border-top:1px solid #232934;font-size:14px;line-height:20px}
.fact dt{width:96px;flex:none;color:#9aa4b2;font-size:13px}.fact dd{margin:0;min-width:0}
dl{margin:0}
.actions{margin-top:12px;display:flex;gap:8px;flex-wrap:wrap}
.stepl{display:flex;gap:14px;align-items:flex-start}
.stepl>div:last-child{flex:1;min-width:0}
pre{margin:0;background:#0d1015;border:1px solid #2a303b;border-radius:12px;padding:14px;font:500 12.5px/20px 'IBM Plex Mono',ui-monospace,monospace;color:#c3cad4;overflow-x:auto;overflow-wrap:normal;max-width:100%}
code{font:500 .9em 'IBM Plex Mono',ui-monospace,monospace;background:#0d1015;border:1px solid #2a303b;border-radius:6px;padding:1px 5px;color:#c3cad4}
pre code{background:none;border:0;padding:0;font-size:inherit}
.prose{padding:8px 20px 28px;max-width:760px;color:#c3cad4}
.prose h1{font-size:24px;line-height:30px;margin:20px 0 10px;color:#e9edf2}
.prose h2{font-size:18px;line-height:24px;margin:26px 0 8px;color:#e9edf2}
.prose h3{font-size:15px;line-height:22px;margin:18px 0 6px;color:#e9edf2}
.prose p{margin:10px 0}.prose ul,.prose ol{margin:10px 0;padding-left:22px}.prose li{margin:4px 0}
.prose pre{margin:12px 0}.prose strong{color:#e9edf2;font-weight:600}
.rule{border:0;border-top:1px solid #2a303b;margin:0}
.st{padding:12px 16px;border-top:1px solid #232934}.st:first-child{border-top:0}
.st ul{margin:8px 0 0;padding-left:18px;color:#c3cad4;font-size:13px;line-height:19px}
.st li{margin:6px 0}
.pad{padding:0 20px 20px}
footer{padding:16px 20px;border-top:1px solid #2a303b}
@media (max-width:520px){.wrap{padding:8px}h1{font-size:24px;line-height:30px}h2,.h2{font-size:20px;line-height:26px}.top,.hero,.cols{padding-left:14px;padding-right:14px}.cards{padding:14px}.use{margin:0 14px 14px}.prose,.pad{padding-left:14px;padding-right:14px}.fact dt{width:80px}}
""".strip()

JS = """
(function(){
var bar=document.querySelector('.filters');if(!bar)return;
var items=[].slice.call(document.querySelectorAll('.cards li'));
var q=bar.querySelector('.search'),none=document.querySelector('.none');
var cat='',open=false;
function show(){var t=q.value.trim().toLowerCase(),n=0;
items.forEach(function(li){var ok=(!t||li.getAttribute('data-search').indexOf(t)>=0)&&(!cat||li.getAttribute('data-category')===cat)&&(!open||li.getAttribute('data-source')==='open');li.hidden=!ok;if(ok)n++;});
if(none)none.hidden=n>0||!items.length;}
bar.addEventListener('click',function(ev){var b=ev.target.closest('button');if(!b)return;
if(b.hasAttribute('data-open')){open=!open;b.setAttribute('aria-pressed',open);}
else{cat=b.getAttribute('data-cat');[].forEach.call(bar.querySelectorAll('[data-cat]'),function(c){c.setAttribute('aria-pressed',c===b);});}
show();});
q.addEventListener('input',show);bar.hidden=false;
var now=Date.now();
[].forEach.call(document.querySelectorAll('time[data-rel]'),function(el){
var d=Math.floor((now-Date.parse(el.getAttribute('datetime')))/864e5);if(isNaN(d)||d<0)return;
el.textContent=d<1?'today':d<2?'yesterday':d<7?d+' days ago':d<14?'last week':d<31?Math.floor(d/7)+' weeks ago':d<61?'last month':d<365?Math.floor(d/30.4)+' months ago':el.textContent;});
})();
""".strip()


def _hash(text):
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode() + "'"


# The page may load the two fonts' stylesheet and files, and run or apply only
# the script and style above, named by their hashes.
CSP = (
    "default-src 'none'; "
    f"style-src {_hash(CSS)} https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; "
    f"script-src {_hash(JS)}; "
    "img-src 'self'; base-uri 'none'; form-action 'none'"
)

NAV = (("Plugins", "index.html"), ("List your plugin", "list-your-plugin/index.html"), ("Rules", "rules/index.html"))


def page(title, body, root, current="", script=False, description=""):
    """One whole page. `root` is the way back to the site's top: '' or '../'."""
    nav = "".join(
        f'<a href="{e(root + href)}"{" aria-current=\"page\"" if href == current else ""}>{e(label)}</a>'
        for label, href in NAV
    ) + '<a href="https://homecore.io">homecore.io</a>'
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<meta http-equiv="Content-Security-Policy" content="{e(CSP)}">'
        f"<title>{e(title)}</title>"
        f'<meta name="description" content="{e(description or "Plugins for homeCore, made and listed by their authors. Not reviewed by homeCore.")}">'
        '<meta name="referrer" content="no-referrer">'
        f'<link href="{e(FONTS)}" rel="stylesheet">'
        f"<style>{CSS}</style></head><body><div class=\"wrap\"><div class=\"shell\">"
        f'<header class="top"><a class="brand" href="{e(root)}index.html">homeCore <span>community plugins</span></a><nav>{nav}</nav></header>'
        f"<main>{body}</main>"
        '<footer><p class="cap">Plugins here are made and listed by their authors. '
        "homeCore hosts this list but does not review, test or vouch for what is on it.</p></footer>"
        "</div></div>"
        + (f"<script>{JS}</script>" if script else "")
        + "</body></html>\n"
    )


def nice_date(stamp):
    """'Dec 28, 2026' from a date or a timestamp; '' for anything else."""
    m = re.match(r"([0-9]{4})-([0-9]{2})-([0-9]{2})", str(stamp or ""))
    if not m or not 1 <= int(m.group(2)) <= 12:
        return ""
    return f"{MONTHS[int(m.group(2)) - 1]} {int(m.group(3))}, {m.group(1)}"


def time_tag(stamp, relative=False):
    text = nice_date(stamp)
    if not text:
        return ""
    return f'<time datetime="{e(str(stamp)[:10])}"{" data-rel" if relative else ""}>{e(text)}</time>'


def short_name(plugin):
    """The plugin's folder name, or None when its id is not one this site
    could have written. Never trust it into a path otherwise."""
    pid = plugin.get("id")
    if not isinstance(pid, str) or not store.ID_RE.fullmatch(pid):
        return None
    return pid[len("plugin."):]


def author_of(plugin):
    parts = store.split_repo(plugin.get("repo"))
    return parts[0] if parts else ""


def repo_url(plugin):
    parts = store.split_repo(plugin.get("repo"))
    if not parts:
        return None
    return "https://github.com/" + urllib.parse.quote(parts[0], safe="") + "/" + urllib.parse.quote(parts[1], safe="")


def live_versions(plugin):
    return [v for v in plugin.get("versions", []) if isinstance(v, dict) and not v.get("withdrawn")]


def newest(versions):
    return max(versions, key=lambda v: store.version_key(str(v.get("version", "")))) if versions else None


def source_tag(plugin):
    if plugin.get("source") == "open":
        return '<span class="tag open">Open source</span>'
    return '<span class="tag closed">Closed source</span>'


GONE_TAG = '<span class="tag gone"><span class="dot"></span>Withdrawn</span>'


def initial(plugin):
    name = str(plugin.get("name") or "?").strip()
    return name[:1].upper() or "?"


ICON_TYPES = {"image/svg+xml": "svg", "image/png": "png"}


def icon_path(plugin, key):
    """`icons/<id>.<ext>` for the plugin's icon (`icon` or `icon_dark`), or
    None. Only the one path discover.py writes for this plugin is believed."""
    icon, name = plugin.get(key), short_name(plugin)
    if not isinstance(icon, dict) or name is None or icon.get("type") not in ICON_TYPES:
        return None
    path = f"icons/plugin.{name}{'-dark' if key == 'icon_dark' else ''}.{ICON_TYPES[icon['type']]}"
    return path if icon.get("path") == path else None


def tile(plugin, root, big=False):
    """The plugin's icon on a plain tile, or its initial when it has none.
    Always a picture file, never the SVG's own markup: nothing in an icon can
    reach the page. The tile is light, for an icon drawn for a light
    background, and dark in dark mode only when the author gave an icon for
    that."""
    size = 48 if big else 32
    path = icon_path(plugin, "icon")
    if path is None:
        return f'<div class="kind{" big" if big else ""}" aria-hidden="true">{e(initial(plugin))}</div>'
    dark = icon_path(plugin, "icon_dark")
    img = f'<img src="{e(root + path)}" alt="" width="{size}" height="{size}" loading="lazy" decoding="async">'
    if dark:
        img = f'<picture><source srcset="{e(root + dark)}" media="(prefers-color-scheme: dark)">{img}</picture>'
    return f'<div class="kind icon{" both" if dark else ""}{" big" if big else ""}" aria-hidden="true">{img}</div>'


def byline(plugin):
    author = author_of(plugin)
    bits = ([f"by {author}"] if author else []) + ([str(plugin["category"])] if plugin.get("category") else [])
    return " · ".join(bits)


# --- browse -------------------------------------------------------------------

def browse_page(plugins):
    cards = []
    for p, name in plugins:
        latest = newest(live_versions(p)) or newest([v for v in p.get("versions", []) if isinstance(v, dict)])
        gone = bool(p.get("withdrawn")) or not live_versions(p)
        when = ""
        if latest:
            when = e(latest.get("version", ""))
            if not gone and time_tag(latest.get("published")):
                when += " · " + time_tag(latest.get("published"), relative=True)
        search = " ".join(str(p.get(k, "")) for k in ("name", "description", "id", "category")) + " " + author_of(p)
        cards.append(
            f'<li data-category="{e(p.get("category", ""))}" data-source="{e(p.get("source", ""))}" data-search="{e(search.lower())}">'
            f'<a class="card" href="plugin/{e(name)}/index.html">'
            f'<div class="head">{tile(p, "")}'
            f'<div><div class="name">{e(p.get("name", ""))}</div><div class="cap">{e(byline(p))}</div></div></div>'
            f'<p>{e(p.get("description", ""))}</p>'
            f'<div class="foot">{source_tag(p)}{GONE_TAG if gone else ""}<span class="cap">{when}</span></div>'
            "</a></li>"
        )
    cats = [c for c in store.CATEGORIES if any(p.get("category") == c for p, _ in plugins)]
    chips = '<button class="chip" type="button" data-cat="" aria-pressed="true">All</button>' + "".join(
        f'<button class="chip" type="button" data-cat="{e(c)}" aria-pressed="false">{e(c)}</button>' for c in cats
    ) + '<button class="chip" type="button" data-open aria-pressed="false">Open source only</button>'
    count = len(plugins)
    label = f"Search {count} plugin{'' if count == 1 else 's'}"
    if cards:
        listing = f'<ul class="cards">{"".join(cards)}</ul><p class="none" hidden>No plugin matches. Try fewer words or another category.</p>'
    else:
        listing = ('<p class="none">Nothing is listed yet. If you have made a plugin, '
                   '<a href="list-your-plugin/index.html">list it here</a>.</p>')
    body = (
        '<div class="hero"><h1>Plugins from the community</h1>'
        '<p class="lede">Made and listed by their authors. homeCore hosts this list but does not review, test or vouch for what is on it.</p>'
        f'<div class="filters" hidden><input class="search" type="search" placeholder="{e(label)}" aria-label="{e(label)}">{chips}</div></div>'
        f"{listing}"
        '<div class="use"><div><b>Use this site in homeCore</b>'
        '<p class="cap">Settings, Plugins, Sources, then add homeCore community plugins. '
        "Plugins are installed from inside homeCore, not from this site.</p></div>"
        '<a class="btn" href="rules/index.html#how-this-site-works">How it works</a></div>'
    )
    return page("homeCore community plugins", body, "", current="index.html", script=True)


# --- one plugin -----------------------------------------------------------------

def asks_text(version):
    asks = (version or {}).get("asks") or {}
    devices = [str(d) for d in asks.get("devices") or [] if isinstance(d, str)]
    listen = [str(p) for p in asks.get("listen") or [] if type(p) is int]
    if not devices and not listen:
        return "Nothing beyond the network"
    parts = []
    if devices:
        parts.append("Devices: " + ", ".join(f'<span class="mono">{e(d)}</span>' for d in devices))
    if listen:
        parts.append(("Listens on port " if len(listen) == 1 else "Listens on ports ") + e(", ".join(listen)))
    return "<br>".join(parts) + "<br>The network, as every plugin"


def contact_html(contact):
    kind = store.contact_kind(contact)
    if kind == "url":
        return f'<a href="{e(contact)}" rel="nofollow noopener">{e(contact[len("https://"):])}</a>'
    if kind == "email":
        return f'<a href="mailto:{e(urllib.parse.quote(contact, safe="@"))}">{e(contact)}</a>'
    return e(contact or "Not given")


def report_url(plugin):
    query = urllib.parse.urlencode({
        "template": "report.yml",
        "title": f"Report: {plugin.get('id', '')}",
        "plugin": str(plugin.get("id", "")),
    })
    return f"https://github.com/{store.STORE_REPO}/issues/new?{query}"


def version_row(v):
    version = str(v.get("version", ""))
    gone = v.get("withdrawn") if isinstance(v.get("withdrawn"), dict) else None
    arts = [a for a in store.listed_artifacts(v) if isinstance(a, dict)]
    bits = [nice_date(v.get("published"))]
    if v.get("min_core"):
        bits.append(f"needs homeCore {v['min_core']}")
    arches = sorted({str(a.get("arch", "")) for a in arts}, reverse=True)
    if arches:
        bits.append(", ".join(arches))
    runtime = next((a.get("runtime") for a in arts if a.get("runtime") in ("node", "python")), None)
    if runtime:
        bits.append("runs on a Node.js plugin runtime" if runtime == "node" else "runs on a Python plugin runtime")
    sha = str(arts[0].get("sha256", "")) if arts else ""
    short = f"sha256 {sha[:4]}…{sha[-4:]}" if len(sha) == 64 else ""
    files, seen = [], set()
    for a in arts:
        url = str(a.get("url", ""))
        if url in seen:
            continue
        seen.add(url)
        file_name = urllib.parse.unquote(url.rsplit("/", 1)[-1])
        size = a.get("size") if type(a.get("size")) is int else 0
        files.append(
            f'<li><span>{e(file_name)}{f" · {size / 1048576:.1f} MB" if size else ""}</span>'
            f'<span class="key">sha256 {e(a.get("sha256", ""))}</span></li>'
        )
    note = ""
    if gone:
        note = (f'<p class="notice gone"><b>Withdrawn {e(nice_date(gone.get("date")))}.</b> {e(gone.get("reason", ""))} '
                "homeCore no longer installs this version.</p>")
    return (
        f'<details class="ver"><summary><span class="v">{e(version)}</span>'
        f'{GONE_TAG if gone else ""}'
        f'<span class="cap">{e(" · ".join(b for b in bits if b))}</span>'
        f'<span class="key">{e(short)}</span></summary>'
        f'{note}<ul class="files">{"".join(files)}</ul></details>'
    )


def plugin_page(p):
    versions = sorted(
        (v for v in p.get("versions", []) if isinstance(v, dict)),
        key=lambda v: store.version_key(str(v.get("version", ""))), reverse=True,
    )
    latest = newest(live_versions(p)) or newest(versions)
    gone = p.get("withdrawn") if isinstance(p.get("withdrawn"), dict) else None
    url = repo_url(p)
    repo_link = f'<a href="{e(url)}" rel="nofollow noopener">{e(url[len("https://"):])}</a>' if url else "Not given"
    facts = [("Source", repo_link) if p.get("source") == "open" else ("Releases", repo_link)]
    facts.append(("License", e(p.get("license") or ("Not stated" if p.get("source") == "open" else "Closed source"))))
    facts.append(("Plugin id", f'<span class="mono">{e(p.get("id", ""))}</span>'))
    facts.append(("Listed", e(nice_date(p.get("listed")) or "Not known")))
    facts.append(("Asks for", asks_text(latest)))
    facts.append(("Contact", contact_html(p.get("contact"))))
    facts_html = "".join(f'<div class="fact"><dt>{e(k)}</dt><dd>{v}</dd></div>' for k, v in facts)
    banner = ""
    if gone:
        banner = (f'<p class="notice gone"><b>Withdrawn {e(nice_date(gone.get("date")))}.</b> {e(gone.get("reason", ""))} '
                  "homeCore no longer installs it and tells the houses that have it.</p>")
    body = (
        '<div class="cols"><div class="main">'
        f'<div class="head">{tile(p, "../../", big=True)}'
        f'<div><h1 class="h2">{e(p.get("name", ""))}</h1><div class="cap">{e(byline(p))}</div></div></div>'
        f'<p class="lede">{e(p.get("description", ""))}</p>'
        f"{banner}"
        '<p class="notice"><b>Listed by its author, not reviewed, tested or vouched for by homeCore.</b> Read the source or trust the author before you install it. '
        "By default homeCore keeps it to its own folder.</p>"
        '<p class="lab">Versions</p>'
        f'<div class="box">{"".join(version_row(v) for v in versions) or "<p class=\"ver cap\">No version is listed yet.</p>"}</div>'
        '<p class="cap">Open a version to see its files and their full sha256. Install it from inside homeCore: '
        "Settings, Plugins, Sources.</p>"
        '</div><div class="side">'
        f'<div class="box facts"><div class="badges">{source_tag(p)}{GONE_TAG if gone else ""}</div><dl>{facts_html}</dl></div>'
        f'<div class="actions"><a class="btn" href="{e(report_url(p))}" rel="nofollow noopener">Report this plugin</a></div>'
        "</div></div>"
    )
    return page(f"{p.get('name', '')}: homeCore community plugins", body, "../../",
                description=f"{p.get('description', '')} Listed by its author, not reviewed by homeCore.")


# --- prose pages ------------------------------------------------------------------

LINK_HOME = {"RULES.md": "rules/index.html", "CONTRIBUTING.md": "list-your-plugin/index.html"}


def inline(text, root):
    """Bold, code and links of one line of Markdown, everything else escaped."""
    out, pos = [], 0
    for m in re.finditer(r"`([^`]+)`|\*\*([^*]+)\*\*|\[([^\]]+)\]\(([^)\s]+)\)", text):
        out.append(e(text[pos:m.start()]))
        pos = m.end()
        if m.group(1) is not None:
            out.append(f"<code>{e(m.group(1))}</code>")
        elif m.group(2) is not None:
            out.append(f"<strong>{e(m.group(2))}</strong>")
        else:
            target = m.group(4)
            if target in LINK_HOME:
                target = root + LINK_HOME[target]
            elif target.startswith(store.STORE_URL + "/"):
                target = root + target[len(store.STORE_URL) + 1:]
            elif not target.startswith("https://"):
                target = f"https://github.com/{store.STORE_REPO}/blob/main/" + urllib.parse.quote(target)
            out.append(f'<a href="{e(target)}">{e(m.group(3))}</a>')
    out.append(e(text[pos:]))
    return "".join(out)


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def markdown(text, root):
    """The small part of Markdown this repo's own documents use."""
    out, para, items, kind = [], [], [], None
    lines = text.split("\n")

    def flush():
        nonlocal para, items, kind
        if para:
            out.append(f"<p>{inline(' '.join(para), root)}</p>")
            para = []
        if items:
            out.append(f"<{kind}>" + "".join(f"<li>{inline(i, root)}</li>" for i in items) + f"</{kind}>")
            items, kind = [], None

    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            flush()
            block = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                block.append(lines[i])
                i += 1
            out.append(f"<pre><code>{e(chr(10).join(block))}</code></pre>")
        elif m := re.match(r"(#{1,3}) (.+)", line):
            flush()
            n = len(m.group(1))
            out.append(f'<h{n} id="{e(slug(m.group(2)))}">{inline(m.group(2), root)}</h{n}>')
        elif m := re.match(r"(?:- |([0-9]+)\. )(.+)", line):
            if para or (kind and kind != ("ol" if m.group(1) else "ul")):
                flush()
            kind = "ol" if m.group(1) else "ul"
            items.append(m.group(2))
        elif line.startswith("  ") and items and line.strip():
            items[-1] += " " + line.strip()
        elif not line.strip():
            flush()
        else:
            if items:
                flush()
            para.append(line.strip())
        i += 1
    flush()
    return "".join(out)


EXAMPLE = '''id          = "plugin.shelly"
name        = "Shelly Dimmer"
description = "Shelly Dimmer Gen3 on your network"
category    = "Lighting"
repo        = "dana/hc-shelly"
source      = "open"
license     = "MIT"
contact     = "https://github.com/dana/hc-shelly/issues"'''

STEPS = (
    ("Build it", "Start from the plugin template. Any language homeCore runs: Rust, Node.js or Python."),
    ("Release it on GitHub", "Add the shared release workflow to your repo. It builds the package in the shape homeCore installs."),
    ("Register once", "Open a pull request here adding one small file. Automatic checks run; a maintainer approves the listing, not your code."),
    ("Keep releasing", "Every new release in your repo is listed here by itself within the hour. No pull request per version."),
)


def list_page(contributing):
    steps = "".join(
        f'<div class="stepl"><div class="kind step" aria-hidden="true">{n}</div>'
        f'<div><div class="name">{e(title)}</div><p class="cap">{e(text)}</p></div></div>'
        for n, (title, text) in enumerate(STEPS, 1)
    )
    # The document's own title would repeat the page's.
    rest = re.sub(r"\A# .*\n", "", contributing)
    body = (
        '<div class="cols"><div class="half"><h1 class="h2">List your plugin</h1>'
        f"{steps}"
        '<p class="cap">Open source is preferred and shown on your listing. Closed source is allowed and labelled.</p></div>'
        f'<div class="half"><p class="lab">plugins/shelly.toml</p><pre>{e(EXAMPLE)}</pre>'
        '<p class="cap">The whole registration. Each step is written out below.</p></div></div>'
        f'<hr class="rule"><div class="prose">{markdown(rest, "../")}</div>'
    )
    return page("List your plugin: homeCore community plugins", body, "../", current="list-your-plugin/index.html",
                description="How to list a plugin in the homeCore community plugins: build, release on GitHub, register once.")


def rules_page(rules):
    body = f'<div class="prose">{markdown(rules, "../")}</div>'
    return page("Rules: homeCore community plugins", body, "../", current="rules/index.html",
                description="The rules of the homeCore community plugins: what may be listed, reports and withdrawal.")


def status_page(status):
    rows = []
    for pid, s in sorted((status.get("plugins") or {}).items()):
        if not isinstance(s, dict):
            continue
        problems = [p for p in s.get("problems") or [] if isinstance(p, dict)]
        versions = [str(v) for v in s.get("versions") or []]
        state = {"listed": "Listed", "withdrawn": "Withdrawn", "waiting": "Waiting for a first release"}.get(s.get("state"), "")
        line = state + (": " + ", ".join(versions) if versions else "")
        items = "".join(
            f"<li><b>{e(p.get('what', ''))}</b>: {e(store.sentence(p.get('why', '')))} {e(store.sentence(p.get('fix', '')))}</li>" for p in problems
        )
        rows.append(
            f'<div class="st"><div class="name"><span class="mono">{e(pid)}</span> <span class="cap">{e(s.get("repo", ""))}</span></div>'
            f'<p class="cap">{e(line)}{"" if problems else ". Nothing refused."}</p>'
            f'{f"<ul>{items}</ul>" if items else ""}</div>'
        )
    body = (
        '<div class="hero"><h1 class="h2">Status</h1>'
        '<p class="lede">For authors: what this site found in each registered repo the last time it looked, '
        "and why a release was not listed. The same as <a href=\"../status.json\">status.json</a>.</p></div>"
        f'<div class="pad"><div class="box">{"".join(rows) or "<p class=\"st cap\">No plugin is registered yet.</p>"}</div></div>'
    )
    return page("Status: homeCore community plugins", body, "../")


# --- building ---------------------------------------------------------------------

def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def copy_icons(plugins, icons, out, log):
    """Bring the listed plugins' icons along when the site is built somewhere
    other than beside the index."""
    target = os.path.join(out, "icons")
    if not icons or os.path.realpath(icons) == os.path.realpath(target):
        return
    for p, _ in plugins:
        for key in ("icon", "icon_dark"):
            path = icon_path(p, key)
            if path is None:
                continue
            source = os.path.join(icons, os.path.basename(path))
            if not os.path.isfile(source) or os.path.islink(source):
                log(f"skipped: the icon of {p['id']} is in the index and {source} is not a file, so its tile will be empty. "
                    "Run discover.py again, or take the icon out of the index")
                continue
            os.makedirs(target, exist_ok=True)
            shutil.copyfile(source, os.path.join(out, path))


def build(index, status, out, docs, log=print, icons=None):
    """Write the whole site under `out`. Returns the plugin names built.
    `icons` is the folder discover.py keeps icons in."""
    plugins, seen = [], set()
    for p in index.get("plugins", []):
        name = short_name(p) if isinstance(p, dict) else None
        if name is None or name in seen:
            log(f"skipped: an index entry with the id {store.clean(str((p or {}).get('id') if isinstance(p, dict) else p))[:80]!r} "
                "is not plugin.<name> or is listed twice, so it gets no page. Fix the index; discover.py never writes such an id")
            continue
        seen.add(name)
        plugins.append((p, name))
    plugins.sort(key=lambda pn: str(pn[0].get("name", "")).lower())

    # Only this folder is cleared: pages of plugins no longer in the index.
    shutil.rmtree(os.path.join(out, "plugin"), ignore_errors=True)
    write(os.path.join(out, "index.html"), browse_page(plugins))
    for p, name in plugins:
        write(os.path.join(out, "plugin", name, "index.html"), plugin_page(p))
    with open(os.path.join(docs, "CONTRIBUTING.md"), encoding="utf-8") as f:
        write(os.path.join(out, "list-your-plugin", "index.html"), list_page(f.read()))
    with open(os.path.join(docs, "RULES.md"), encoding="utf-8") as f:
        write(os.path.join(out, "rules", "index.html"), rules_page(f.read()))
    write(os.path.join(out, "status", "index.html"), status_page(status))
    copy_icons(plugins, icons, out, log)
    return [name for _, name in plugins]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build the site.")
    ap.add_argument("--index", default="public/index.json")
    ap.add_argument("--status", default="public/status.json")
    ap.add_argument("--out", default="public")
    ap.add_argument("--docs", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    ap.add_argument("--icons", help="where the icons are; default is icons/ beside the index")
    args = ap.parse_args(argv)
    index = store.load_index(args.index)
    status = {}
    if os.path.exists(args.status):
        with open(args.status, encoding="utf-8") as f:
            status = json.load(f)
    icons = args.icons or os.path.join(os.path.dirname(os.path.abspath(args.index)), "icons")
    names = build(index, status, args.out, args.docs, icons=icons)
    print(f"built the site in {args.out}: {len(names)} plugin page(s), and the browse, list, rules and status pages")
    return 0


if __name__ == "__main__":
    sys.exit(main())
