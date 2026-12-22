#!/usr/bin/env python3
"""Daily Brief - step 3: validate brief.json, render Markdown + HTML, update history, push to WeChat / Email & GitHub.

usage: python3 render.py [YYYY-MM-DD] [--push] [--email-push] [--git-push]
"""
import html
import json
import os
import re
import smtplib
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TZ = timezone(timedelta(hours=8))
SECTIONS = [("ai", "🤖 AI 前沿"), ("bigtech", "💻 科技巨头"), ("macro", "📈 宏观与市场"), ("crypto", "₿ 加密货币"),
            ("geopolitics", "🌍 全球政治"), ("china", "🇨🇳 中国科技与商业"), ("science", "🔬 科学突破"), ("deals", "💰 融资并购")]
SEC_NAME = dict(SECTIONS)
WEEK = "一二三四五六日"
e = html.escape


# ---------------------------------------------------------------- validation
def validate(b, items_by_id):
    errs = []
    for k in ("date", "tldr", "headlines", "sections"):
        if k not in b:
            errs.append(f"missing top-level key: {k}")
    if errs:
        return errs
    if not 1 <= len(b["tldr"]) <= 5:
        errs.append("tldr should have 3 sentences")
    if not 1 <= len(b["headlines"]) <= 6:
        errs.append("headlines should have 3-5 items")
    for key, _ in SECTIONS:
        if key not in b["sections"]:
            errs.append(f"sections.{key} missing (use [] if empty)")
    extra = set(b["sections"]) - set(SEC_NAME)
    if extra:
        errs.append(f"unknown section keys: {sorted(extra)}")
    entries = [("headlines", i, it) for i, it in enumerate(b["headlines"])]
    entries += [(f"sections.{k}", i, it) for k, lst in b["sections"].items() for i, it in enumerate(lst or [])]
    for where, i, it in entries:
        tag = f"{where}[{i}]"
        for f in ("title", "summary", "why"):
            if not str(it.get(f, "")).strip():
                errs.append(f"{tag}: empty '{f}'")
        if where == "headlines" and it.get("section") not in SEC_NAME:
            errs.append(f"{tag}: section must be one of {list(SEC_NAME)}")
        bad = [r for r in it.get("refs", []) if r not in items_by_id]
        if bad:
            errs.append(f"{tag}: unknown refs {bad}")
        if not it.get("refs") and not it.get("links"):
            errs.append(f"{tag}: needs refs or links")
        for l in it.get("links", []):
            if not str(l.get("url", "")).startswith("http"):
                errs.append(f"{tag}: bad link {l}")
    return errs


def resolve_links(it, items_by_id):
    out = []
    for r in it.get("refs", []):
        src = items_by_id[r]
        out.append({"title": src.get("publisher") or src["source"], "url": src["link"]})
    out += it.get("links", [])
    seen, uniq = set(), []
    for l in out:
        if l["url"] not in seen:
            seen.add(l["url"])
            uniq.append(l)
    return uniq


# ---------------------------------------------------------------- formatting helpers
def fmt_price(x):
    if x is None:
        return "—"
    return f"{x:,.0f}" if x >= 10000 else f"{x:,.2f}"


def pct_md(x):
    if x is None:
        return "—"
    arrow = "🔺" if x > 0.005 else ("🔻" if x < -0.005 else "▪️")
    return f"{arrow}{x:+.2f}%"


def pct_html(x):
    if x is None:
        return '<span class="flat">—</span>'
    cls = "up" if x > 0.005 else ("down" if x < -0.005 else "flat")
    return f'<span class="{cls}">{x:+.2f}%</span>'


def date_label(d):
    dt = datetime.fromisoformat(d)
    return f"{dt.year}年{dt.month}月{dt.day}日 周{WEEK[dt.weekday()]}"


MARKET_GROUPS = [("indices", "指数"), ("stocks", "关注个股"), ("macro", "利率·汇率·商品"), ("crypto", "加密货币 (24h)")]


# ---------------------------------------------------------------- markdown
def item_md(it, links, n=None, section_tag=False):
    head = f"**{n}. " if n else "**"
    tag = f"`{SEC_NAME[it['section']]}` " if section_tag else ""
    fu = "🔄 后续 · " if it.get("followup") else ""
    src = " · ".join(f"[{l['title']}]({l['url']})" for l in links)
    return (f"{head}{fu}{it['title']}**  \n{tag}{it['summary']}  \n"
            f"> 💡 {it['why']}  \n> 🔗 {src}\n")


def render_md(b, raw, L):
    out = [f"# 🌐 每日全球简报 · {date_label(b['date'])}", ""]
    out += ["## 📌 今日三句话", ""] + [f"- {s}" for s in b["tldr"]] + [""]
    out += ["## 🔥 头条", ""]
    for n, it in enumerate(b["headlines"], 1):
        out.append(item_md(it, L(it), n, section_tag=True))
    out += ["## 📊 市场面板", ""]
    if b.get("market_comment"):
        out += [f"> {b['market_comment']}", ""]
    m = raw["market"]
    for g, label in MARKET_GROUPS:
        if m.get(g):
            out.append(f"**{label}**：" + " ｜ ".join(f"{x['name']} {fmt_price(x['price'])} {pct_md(x['change_pct'])}" for x in m[g]))
            out.append("")
    for key, name in SECTIONS:
        lst = b["sections"].get(key) or []
        if lst:
            out += [f"## {name}", ""]
            for it in lst:
                out.append(item_md(it, L(it)))
    if b.get("calendar"):
        out += ["## 📅 未来几天值得关注", ""] + [f"- **{c['when']}** {c['event']}" for c in b["calendar"]] + [""]
    out.append(f"---\n*自动生成于 {datetime.now(TZ).strftime('%Y-%m-%d %H:%M')} · 信源 {len(raw['status'])} 个 · 原始条目 {len(raw['items'])} 条*")
    return "\n".join(out)


# ---------------------------------------------------------------- html
CSS = """
:root{--bg:#f7f7f5;--card:#fff;--fg:#1d1d1f;--mut:#6e6e73;--line:#e5e5ea;--acc:#2f6fed;--up:#d93025;--down:#188038}
@media(prefers-color-scheme:dark){:root{--bg:#111214;--card:#1c1d20;--fg:#ececf1;--mut:#9a9aa3;--line:#2c2d31;--acc:#6ea0ff;--up:#ff6b5e;--down:#3ccf7a}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC","Helvetica Neue",sans-serif}
.wrap{max-width:820px;margin:0 auto;padding:28px 18px 60px}
header h1{font-size:26px;margin:0}header .sub{color:var(--mut);font-size:14px;margin-top:4px}
nav{position:sticky;top:0;background:var(--bg);padding:10px 0;margin:14px 0 6px;border-bottom:1px solid var(--line);display:flex;gap:6px;flex-wrap:wrap;z-index:2}
nav a{font-size:13px;padding:3px 10px;border-radius:99px;background:var(--card);border:1px solid var(--line);color:var(--fg);text-decoration:none}
h2{font-size:19px;margin:30px 0 12px}
.tldr{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--acc);border-radius:10px;padding:12px 18px}
.tldr li{margin:4px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 18px;margin:10px 0}
.card.hl{border-left:4px solid #f5a623}
.card h3{font-size:16.5px;margin:0 0 6px;line-height:1.45}
.card p{margin:0 0 8px}.why{color:var(--fg);background:rgba(47,111,237,.08);border-radius:8px;padding:6px 10px;font-size:15px}
.meta{font-size:13px;color:var(--mut);margin-top:8px}.meta a{color:var(--acc);text-decoration:none;margin-right:10px}
.tag{display:inline-block;font-size:12px;padding:1px 8px;border-radius:99px;background:var(--bg);border:1px solid var(--line);color:var(--mut);margin-right:6px;vertical-align:2px}
.fu{color:#f5a623;font-weight:600}
.mkt{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:8px}
.mkt div{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 12px;font-size:14px;display:flex;justify-content:space-between;gap:8px}
.mkt b{font-weight:500}.mkt .v{text-align:right;white-space:nowrap}
.mlabel{font-size:13px;color:var(--mut);margin:12px 0 6px}
.comment{color:var(--mut);font-size:15px;margin-bottom:6px}
.up{color:var(--up)}.down{color:var(--down)}.flat{color:var(--mut)}
.cal li{margin:4px 0}footer{color:var(--mut);font-size:12px;margin-top:40px;text-align:center}
footer a{color:var(--acc)}
"""


def item_html(it, links, hl=False):
    tag = f'<span class="tag">{e(SEC_NAME[it["section"]])}</span>' if hl else ""
    fu = '<span class="fu">🔄 后续 · </span>' if it.get("followup") else ""
    src = "".join(f'<a href="{e(l["url"])}" target="_blank" rel="noopener">{e(l["title"])} ↗</a>' for l in links)
    return (f'<div class="card{" hl" if hl else ""}"><h3>{tag}{fu}{e(it["title"])}</h3>'
            f'<p>{e(it["summary"])}</p><div class="why">💡 {e(it["why"])}</div><div class="meta">{src}</div></div>')


def render_html(b, raw, L, archive_link=True):
    secs = [(k, n) for k, n in SECTIONS if b["sections"].get(k)]
    nav = '<a href="#top">🔥 头条</a><a href="#market">📊 市场</a>' + "".join(f'<a href="#{k}">{n}</a>' for k, n in secs)
    if b.get("calendar"):
        nav += '<a href="#cal">📅 日程</a>'
    h = [f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
         f'<title>每日全球简报 {b["date"]}</title><style>{CSS}</style></head><body><div class="wrap">',
         f'<header id="top"><h1>🌐 每日全球简报</h1><div class="sub">{date_label(b["date"])}'
         + (' · <a href="index.html">往期</a>' if archive_link else "") + '</div></header>',
         f"<nav>{nav}</nav>",
         '<h2>📌 今日三句话</h2><ul class="tldr">' + "".join(f"<li>{e(s)}</li>" for s in b["tldr"]) + "</ul>",
         "<h2>🔥 头条</h2>" + "".join(item_html(it, L(it), hl=True) for it in b["headlines"]),
         '<h2 id="market">📊 市场面板</h2>']
    if b.get("market_comment"):
        h.append(f'<div class="comment">{e(b["market_comment"])}</div>')
    m = raw["market"]
    for g, label in MARKET_GROUPS:
        if m.get(g):
            h.append(f'<div class="mlabel">{label}</div><div class="mkt">' + "".join(
                f'<div><b>{e(x["name"])}</b><span class="v">{fmt_price(x["price"])} {pct_html(x["change_pct"])}</span></div>'
                for x in m[g]) + "</div>")
    for k, n in secs:
        h.append(f'<h2 id="{k}">{n}</h2>' + "".join(item_html(it, L(it)) for it in b["sections"][k]))
    if b.get("calendar"):
        h.append('<h2 id="cal">📅 未来几天值得关注</h2><ul class="cal">' +
                 "".join(f"<li><b>{e(c['when'])}</b> {e(c['event'])}</li>" for c in b["calendar"]) + "</ul>")
    h.append(f'<footer>自动生成于 {datetime.now(TZ).strftime("%Y-%m-%d %H:%M")} · 信源 {len(raw["status"])} 个 · '
             f'原始条目 {len(raw["items"])} 条 · 行情数据截至抓取时刻</footer></div></body></html>')
    return "".join(h)


def render_index(out_dir):
    rows = []
    for p in sorted(out_dir.glob("20??-??-??.json"), reverse=True):
        b = json.loads(p.read_text("utf-8"))
        first = b["headlines"][0]["title"] if b.get("headlines") else ""
        rows.append(f'<div class="card"><h3><a href="{p.stem}.html" style="color:var(--fg);text-decoration:none">'
                    f'{date_label(p.stem)}</a></h3><p style="color:var(--mut)">{e(first)}</p></div>')
    (out_dir / "index.html").write_text(
        f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>每日全球简报 · 往期</title><style>{CSS}</style></head><body><div class="wrap"><header><h1>🌐 每日全球简报 · 往期</h1></header>'
        + "".join(rows) + "</div></body></html>", "utf-8")


# ---------------------------------------------------------------- push (Server酱 / PushPlus -> WeChat)
def serverchan_md(b, raw, L, compact=False, no_links=False):
    def best_link(it):  # one short link per item: prefer direct links over long Google News redirects
        links = sorted(L(it), key=lambda l: ("news.google.com" in l["url"], len(l["url"])))
        return f" · [{links[0]['title']}]({links[0]['url']})" if links and not no_links else ""

    def item(it, n=None, section_tag=False, short=False):
        a = best_link(it)
        fu = "🔄 后续 · " if it.get("followup") else ""
        if short:
            return f"- **{fu}{it['title']}**{a}"
        head = f"{n}. " if n else ""
        tag = f"`{SEC_NAME[it['section']]}` " if section_tag else ""
        return f"**{head}{fu}{it['title']}**  \n{tag}{it['summary']}  \n> 💡 {it['why']}{a}\n"

    out = ["## 📌 今日三句话", ""] + [f"- {s}" for s in b["tldr"]] + ["", "## 🔥 头条", ""]
    for n, it in enumerate(b["headlines"], 1):
        out.append(item(it, n=n, section_tag=True))
    out += ["## 📊 市场面板", ""]
    if b.get("market_comment"):
        out += [f"> {b['market_comment']}", ""]
    m = raw["market"]
    for g, label in MARKET_GROUPS:
        if m.get(g):
            out.append(f"**{label}**：" + " ｜ ".join(f"{x['name']} {fmt_price(x['price'])} {pct_md(x['change_pct'])}" for x in m[g]))
            out.append("")
    for k, name in SECTIONS:
        lst = b["sections"].get(key := k) or []
        if lst:
            out += [f"## {name}", ""]
            for it in lst:
                out.append(item(it, short=compact))
            if compact:
                out.append("")
    if b.get("calendar"):
        out += ["## 📅 未来几天值得关注", ""] + [f"- **{c['when']}** {c['event']}" for c in b["calendar"]] + [""]
    out.append("---\n[📂 GitHub 往期归档](https://github.com/lei-xy24/Daily-Global-Brief/tree/main/briefs)")
    return "\n".join(out)


def push_serverchan(b, raw, L, sendkey):
    desp = serverchan_md(b, raw, L)
    for kw in ({"compact": True}, {"compact": True, "no_links": True}):
        if len(desp.encode("utf-8")) <= 30000:
            break
        desp = serverchan_md(b, raw, L, **kw)
        print(f"[push] ServerChan payload too large, falling back to {kw} ({len(desp.encode('utf-8'))} bytes)")
    title = f"🌐简报 {b['date'][5:]}｜{b['headlines'][0]['title']}"[:32]
    short = (" ｜ ".join(b["tldr"]))[:64]
    m_sc3 = re.match(r"^sctp(\d+)t", sendkey, re.I)
    url = f"https://{m_sc3.group(1)}.push.ft07.com/send/{sendkey}.send" if m_sc3 else f"https://sctapi.ftqq.com/{sendkey}.send"
    body = json.dumps({"title": title, "desp": desp, "short": short}).encode("utf-8")
    req = urllib.request.Request(
        url, data=body,
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "Mozilla/5.0 (DailyGlobalBrief)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            res = json.loads(r.read())
    except urllib.error.HTTPError as ex:
        detail = ex.read().decode("utf-8", "replace")[:200]
        print(f"[push] ServerChan FAILED: HTTP {ex.code}: {detail}")
        return False
    except Exception as ex:
        print(f"[push] ServerChan FAILED: {type(ex).__name__}: {ex}")
        return False
    if res.get("code") == 0:
        data = res.get("data") or {}
        print(f"[push] ok, ServerChan pushid {data.get('pushid', 'sent')}")
        return True
    print(f"[push] ServerChan FAILED: {res}")
    return False


PUSH_CSS = ("<style>.c{border-left:3px solid #f5a623;padding-left:8px}.s{border-left:3px solid #ddd;padding-left:8px}"
            "i{color:#2f6fed;font-style:normal}a{color:#888;font-size:13px}.up{color:#d93025}.down{color:#188038}.flat{color:#888}"
            "h3{margin:16px 0 4px}</style>")


def push_html(b, raw, L, compact=False, no_links=False):
    def best_link(it):  # one short link per item: prefer direct links over long Google News redirects
        links = sorted(L(it), key=lambda l: ("news.google.com" in l["url"], len(l["url"])))
        return f' <a href="{e(links[0]["url"])}">{e(links[0]["title"])}</a>' if links and not no_links else ""

    def item(it, cls, short=False):
        a = best_link(it)
        fu = "🔄 " if it.get("followup") else ""
        if short:  # compact mode: title + link only
            return f'<p class="{cls}"><b>{fu}{e(it["title"])}</b>{a}</p>'
        return (f'<p class="{cls}"><b>{fu}{e(it["title"])}</b><br>{e(it["summary"])}<br>'
                f'<i>💡 {e(it["why"])}</i>{a}</p>')

    p = [PUSH_CSS, "<h3>📌 今日三句话</h3>" + "".join(f"<div>• {e(s)}</div>" for s in b["tldr"]), "<h3>🔥 头条</h3>"]
    p += [item(it, "c") for it in b["headlines"]]  # headlines always in full
    m = raw["market"]
    p.append("<h3>📊 市场</h3>")
    if b.get("market_comment"):
        p.append(f'<div class="m">{e(b["market_comment"])}</div>')
    for g, _ in MARKET_GROUPS:
        if m.get(g):
            p.append("<div>" + " ｜ ".join(f'{e(x["name"])} {fmt_price(x["price"])} {pct_html(x["change_pct"])}' for x in m[g]) + "</div>")
    for k, n in SECTIONS:
        lst = b["sections"].get(k) or []
        if lst:
            p.append(f"<h3>{n}</h3>" + "".join(item(it, "s", short=compact) for it in lst))
    if b.get("calendar"):
        p.append("<h3>📅 未来几天</h3>" + "".join(f"<div><b>{e(c['when'])}</b> {e(c['event'])}</div>" for c in b["calendar"]))
    return "".join(p)


def push_pushplus(b, raw, L, token):
    content = push_html(b, raw, L)
    for kw in ({"compact": True}, {"compact": True, "no_links": True}):
        if len(content) <= 19500:
            break
        content = push_html(b, raw, L, **kw)
        print(f"[push] too long, falling back to {kw} ({len(content)} chars)")
    title = f"🌐 每日简报 {b['date'][5:]}｜{b['headlines'][0]['title']}"[:100]
    body = json.dumps({"token": token, "title": title, "content": content, "template": "html"}).encode("utf-8")
    req = urllib.request.Request("https://www.pushplus.plus/send", data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            res = json.loads(r.read())
    except Exception as ex:
        print(f"[push] PushPlus FAILED: {type(ex).__name__}: {ex}")
        return False
    if res.get("code") == 200:
        print(f"[push] ok, PushPlus message id {res.get('data')}")
        return True
    print(f"[push] PushPlus FAILED: {res}")
    return False


# ---------------------------------------------------------------- email push (SMTP HTML)
SMTP_PRESETS = {
    "qq.com": ("smtp.qq.com", 465),
    "foxmail.com": ("smtp.qq.com", 465),
    "163.com": ("smtp.163.com", 465),
    "126.com": ("smtp.126.com", 465),
    "yeah.net": ("smtp.yeah.net", 465),
    "gmail.com": ("smtp.gmail.com", 465),
    "icloud.com": ("smtp.mail.me.com", 587),
    "me.com": ("smtp.mail.me.com", 587),
    "outlook.com": ("smtp-mail.outlook.com", 587),
    "hotmail.com": ("smtp-mail.outlook.com", 587),
}


def email_html(b, raw, L):
    def pct_inline(x):
        if x is None:
            return '<span style="color:#888888">—</span>'
        if x > 0.005:
            return f'<span style="color:#d93025;font-weight:600">{x:+.2f}%</span>'
        if x < -0.005:
            return f'<span style="color:#188038;font-weight:600">{x:+.2f}%</span>'
        return f'<span style="color:#888888">{x:+.2f}%</span>'

    def card(it, hl=False):
        border = "border:1px solid #e5e5ea;border-left:4px solid #f5a623;" if hl else "border:1px solid #e5e5ea;"
        tag = (f'<span style="display:inline-block;font-size:12px;padding:1px 8px;border-radius:99px;'
               f'background:#f2f2f7;color:#6e6e73;margin-right:6px">{e(SEC_NAME[it["section"]])}</span>') if hl else ""
        fu = '<span style="color:#f5a623;font-weight:600">🔄 后续 · </span>' if it.get("followup") else ""
        links = "".join(
            f'<a href="{e(l["url"])}" style="color:#2f6fed;text-decoration:none;margin-right:10px">{e(l["title"])} ↗</a>'
            for l in L(it)
        )
        return (
            f'<div style="background:#ffffff;{border}border-radius:10px;padding:13px 16px;margin:10px 0">'
            f'<div style="font-size:16px;font-weight:600;line-height:1.45;margin-bottom:6px;color:#1d1d1f">{tag}{fu}{e(it["title"])}</div>'
            f'<div style="font-size:15px;line-height:1.65;color:#2c2c2e;margin-bottom:8px">{e(it["summary"])}</div>'
            f'<div style="background:#eef3fd;border-radius:7px;padding:6px 10px;font-size:14px;line-height:1.55;color:#1d1d1f">💡 {e(it["why"])}</div>'
            f'<div style="font-size:12.5px;color:#6e6e73;margin-top:8px">{links}</div>'
            f'</div>'
        )

    out = [
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"></head>'
        '<body style="margin:0;padding:0;background:#f7f7f5;color:#1d1d1f;'
        'font-family:-apple-system,BlinkMacSystemFont,\'PingFang SC\',\'Helvetica Neue\',Arial,sans-serif">'
        '<div style="max-width:760px;margin:0 auto;padding:24px 16px 48px">',
        f'<h1 style="font-size:24px;margin:0;color:#1d1d1f">🌐 每日全球简报</h1>'
        f'<div style="color:#6e6e73;font-size:13.5px;margin-top:4px">{date_label(b["date"])} · '
        f'<a href="https://github.com/lei-xy24/Daily-Global-Brief/tree/main/briefs" style="color:#2f6fed;text-decoration:none">GitHub 往期归档</a></div>',
        '<h2 style="font-size:18px;margin:24px 0 10px;color:#1d1d1f">📌 今日三句话</h2>'
        '<ul style="background:#ffffff;border:1px solid #e5e5ea;border-left:4px solid #2f6fed;border-radius:10px;'
        'padding:12px 18px 12px 32px;margin:0;line-height:1.65;font-size:15px">'
        + "".join(f'<li style="margin:4px 0">{e(s)}</li>' for s in b["tldr"]) + '</ul>',
        '<h2 style="font-size:18px;margin:26px 0 10px;color:#1d1d1f">🔥 头条</h2>'
        + "".join(card(it, hl=True) for it in b["headlines"]),
        '<h2 style="font-size:18px;margin:26px 0 10px;color:#1d1d1f">📊 市场面板</h2>',
    ]
    if b.get("market_comment"):
        out.append(f'<div style="color:#6e6e73;font-size:14.5px;margin-bottom:8px;line-height:1.6">{e(b["market_comment"])}</div>')
    m = raw["market"]
    for g, label in MARKET_GROUPS:
        if m.get(g):
            pills = "".join(
                f'<span style="display:inline-block;background:#ffffff;border:1px solid #e5e5ea;border-radius:8px;'
                f'padding:6px 10px;margin:0 6px 6px 0;font-size:13.5px">'
                f'<b style="font-weight:500;color:#1d1d1f">{e(x["name"])}</b> '
                f'<span style="color:#3a3a3c">{fmt_price(x["price"])}</span> {pct_inline(x["change_pct"])}</span>'
                for x in m[g]
            )
            out.append(f'<div style="font-size:12.5px;color:#6e6e73;margin:10px 0 5px">{e(label)}</div><div>{pills}</div>')
    for k, name in SECTIONS:
        lst = b["sections"].get(k) or []
        if lst:
            out.append(f'<h2 style="font-size:18px;margin:26px 0 10px;color:#1d1d1f">{e(name)}</h2>' + "".join(card(it) for it in lst))
    if b.get("calendar"):
        out.append(
            '<h2 style="font-size:18px;margin:26px 0 10px;color:#1d1d1f">📅 未来几天值得关注</h2>'
            '<ul style="background:#ffffff;border:1px solid #e5e5ea;border-radius:10px;padding:12px 18px 12px 32px;'
            'margin:0;font-size:14.5px;line-height:1.65">'
            + "".join(f'<li style="margin:4px 0"><b>{e(c["when"])}</b> {e(c["event"])}</li>' for c in b["calendar"])
            + '</ul>'
        )
    out.append(
        f'<div style="color:#8e8e93;font-size:12px;margin-top:34px;text-align:center">'
        f'自动生成于 {datetime.now(TZ).strftime("%Y-%m-%d %H:%M")} · 信源 {len(raw["status"])} 个 · 原始条目 {len(raw["items"])} 条</div>'
        '</div></body></html>'
    )
    return "".join(out)


def push_email(b, raw, L, cfg):
    sender = (cfg.get("sender") or "").strip()
    password = (cfg.get("password") or "").strip()
    if re.fullmatch(r"[a-zA-Z]{4}(?: [a-zA-Z]{4}){3}", password):
        password = password.replace(" ", "")  # handle grouped 16-char app passwords
    raw_to = cfg.get("to") or sender
    if isinstance(raw_to, str):
        recipients = [x.strip() for x in re.split(r"[,;]", raw_to) if x.strip()]
    else:
        recipients = [str(x).strip() for x in raw_to if str(x).strip()]
    if not recipients:
        recipients = [sender]
    domain = sender.rsplit("@", 1)[-1].lower() if "@" in sender else ""
    default_host, default_port = SMTP_PRESETS.get(domain, ("", 465))
    host = (cfg.get("smtp_host") or default_host).strip()
    port = int(cfg.get("smtp_port") or default_port)
    if not host:
        print(f"[push] Email FAILED: unknown domain '{domain}', please set email.smtp_host in config/secrets.json")
        return False

    msg = EmailMessage()
    msg["Subject"] = f"🌐 每日全球简报 {b['date']}｜{b['headlines'][0]['title']}"
    msg["From"] = formataddr(("每日全球简报", sender))
    msg["To"] = ", ".join(recipients)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=domain or "dailybrief.local")
    msg.set_content(render_md(b, raw, L))
    msg.add_alternative(email_html(b, raw, L), subtype="html")

    ctx = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=30, context=ctx) as s:
                s.login(sender, password)
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=30) as s:
                s.ehlo()
                s.starttls(context=ctx)
                s.ehlo()
                s.login(sender, password)
                s.send_message(msg)
        print(f"[push] ok, Email sent to {', '.join(recipients)} via {host}:{port}")
        return True
    except Exception as ex:
        print(f"[push] Email FAILED ({host}:{port}): {type(ex).__name__}: {ex}")
        return False


def push(b, raw, L, email_only=False):
    sp = ROOT / "config" / "secrets.json"
    secrets = json.loads(sp.read_text("utf-8")) if sp.exists() else {}
    sc_key = "" if email_only else secrets.get("serverchan_sendkey", "").strip()
    pp_token = "" if email_only else secrets.get("pushplus_token", "").strip()
    em_cfg = secrets.get("email") if isinstance(secrets.get("email"), dict) else {}
    has_email = bool((em_cfg.get("sender") or "").strip() and (em_cfg.get("password") or "").strip())
    if email_only and not has_email:
        print("[push] skipped: email.sender / email.password not configured in config/secrets.json")
        return True
    if not sc_key and not pp_token and not has_email:
        print("[push] skipped: no push credentials configured in config/secrets.json")
        return True
    ok = True
    if sc_key:
        sc_ok = push_serverchan(b, raw, L, sc_key)
        ok = ok and sc_ok
    if has_email:
        em_ok = push_email(b, raw, L, em_cfg)
        ok = ok and em_ok
    if pp_token:
        pp_ok = push_pushplus(b, raw, L, pp_token)
        ok = ok and pp_ok
    return ok


# ---------------------------------------------------------------- git sync (GitHub archive)
def git_push(day):
    if not (ROOT / ".git").exists():
        print("[git] skipped: not a git repository")
        return True
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_SSH_COMMAND": os.environ.get("GIT_SSH_COMMAND", "ssh -o BatchMode=yes -o ConnectTimeout=15"),
    }

    def run_git(*args, timeout=30):
        return subprocess.run(["git", *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout)

    try:
        r = run_git("add", "--", "briefs/")
        if r.returncode != 0:
            print(f"[git] FAILED on git add: {r.stderr.strip()}")
            return False
        staged = [f.strip() for f in run_git("diff", "--cached", "--name-only").stdout.splitlines() if f.strip()]
        if any("secrets.json" in f for f in staged):
            run_git("reset")
            print("[git] ABORTED: secrets.json detected in staged files")
            return False
        if staged:
            c = run_git("commit", "-m", f"brief: {day}")
            if c.returncode != 0:
                print(f"[git] FAILED on git commit: {(c.stderr or c.stdout).strip()}")
                return False
            print(f"[git] committed {len(staged)} file(s) in briefs/ for {day}")
        else:
            print("[git] no new changes in briefs/ to commit")
        p = run_git("push", "-u", "origin", "HEAD", timeout=45)
        if p.returncode != 0:
            print(f"[git] FAILED on git push: {(p.stderr or p.stdout).strip()}")
            return False
        print("[git] ok, pushed to GitHub (origin)")
        return True
    except Exception as ex:
        print(f"[git] FAILED: {type(ex).__name__}: {ex}")
        return False


# ---------------------------------------------------------------- history
def update_history(b):
    p = ROOT / "data" / "history.json"
    hist = json.loads(p.read_text("utf-8")) if p.exists() else []
    hist = [h for h in hist if h["date"] != b["date"]]
    for it in b["headlines"]:
        hist.append({"date": b["date"], "section": it["section"], "title": it["title"]})
    for k, lst in b["sections"].items():
        for it in lst or []:
            hist.append({"date": b["date"], "section": k, "title": it["title"]})
    cutoff = (datetime.fromisoformat(b["date"]) - timedelta(days=30)).date().isoformat()
    hist = [h for h in hist if h["date"] >= cutoff]
    p.write_text(json.dumps(hist, ensure_ascii=False, indent=1), "utf-8")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    day = args[0] if args else datetime.now(TZ).date().isoformat()
    bp, rp = ROOT / "data" / "briefs" / f"{day}.brief.json", ROOT / "data" / "raw" / f"{day}.json"
    try:
        b = json.loads(bp.read_text("utf-8"))
    except FileNotFoundError:
        sys.exit(f"[render] ERROR: {bp} not found")
    except json.JSONDecodeError as ex:
        sys.exit(f"[render] ERROR: invalid JSON in {bp}: {ex}")
    raw = json.loads(rp.read_text("utf-8"))
    items_by_id = {i["id"]: i for i in raw["items"]}
    errs = validate(b, items_by_id)
    if errs:
        print("[render] VALIDATION ERRORS - fix brief.json and re-run:\n  - " + "\n  - ".join(errs))
        sys.exit(2)
    for it in b["headlines"]:
        it.setdefault("section", "ai")
    L = lambda it: resolve_links(it, items_by_id)  # noqa: E731
    out = ROOT / "briefs"
    out.mkdir(exist_ok=True)
    (out / f"{day}.md").write_text(render_md(b, raw, L), "utf-8")
    (out / f"{day}.html").write_text(render_html(b, raw, L), "utf-8")
    (out / f"{day}.json").write_text(json.dumps(b, ensure_ascii=False, indent=1), "utf-8")
    (out / "latest.html").write_text(render_html(b, raw, L), "utf-8")
    render_index(out)
    update_history(b)
    n = len(b["headlines"]) + sum(len(v or []) for v in b["sections"].values())
    print(f"[render] ok: {n} stories -> {out / (day + '.html')}")
    ok = True
    if "--push" in sys.argv:
        ok = push(b, raw, L) and ok
    elif "--email-push" in sys.argv:
        ok = push(b, raw, L, email_only=True) and ok
    if "--push" in sys.argv or "--git-push" in sys.argv:
        git_ok = git_push(day)
        ok = ok and git_ok
    if not ok:
        sys.exit(3)


if __name__ == "__main__":
    main()
