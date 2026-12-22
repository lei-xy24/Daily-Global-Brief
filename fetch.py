#!/usr/bin/env python3
"""Daily Brief - step 1: fetch raw news + market data (stdlib only).

Outputs (for date D, Asia/Shanghai):
  data/raw/D.json      full items with ids and links (used by render.py)
  data/raw/D.digest.md compact digest for the AI editor to read
"""
import concurrent.futures as cf
import email.utils
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CFG = json.loads((ROOT / "config" / "sources.json").read_text("utf-8"))
TZ = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
NOW = datetime.now(timezone.utc)
CUTOFF = NOW - timedelta(hours=CFG.get("lookback_hours", 30))


def get(url, timeout=20, ua=UA):
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "*/*"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def clean(text, limit=220):
    if not text:
        return ""
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit] + ("…" if len(text) > limit else "")


def parse_date(s):
    if not s:
        return None
    s = s.strip()
    try:
        d = email.utils.parsedate_to_datetime(s)
    except Exception:
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d


def local(tag):
    return tag.rsplit("}", 1)[-1]


def child_text(el, *names):
    for c in el:
        if local(c.tag) in names and (c.text or "").strip():
            return c.text.strip()
    return ""


def parse_feed(feed):
    raw = get(feed["url"])
    root = ET.fromstring(raw)
    out = []
    entries = [e for e in root.iter() if local(e.tag) in ("item", "entry")]
    for e in entries[: CFG.get("max_items_per_feed", 40)]:
        title = clean(child_text(e, "title"), 300)
        link = child_text(e, "link")
        if not link:  # Atom
            for c in e:
                if local(c.tag) == "link" and c.get("href"):
                    if c.get("rel") in (None, "alternate"):
                        link = c.get("href")
                        break
        pub = parse_date(child_text(e, "pubDate", "published", "updated", "date"))
        summary = clean(child_text(e, "description", "summary", "content", "encoded"))
        publisher = child_text(e, "source")  # Google News
        if publisher and title.endswith(" - " + publisher):
            title = title[: -len(publisher) - 3]
        if summary and title and summary.startswith(title[:40]):
            summary = ""  # Google News descriptions just repeat the title
        out.append({
            "title": title, "link": link, "summary": summary,
            "published": pub.isoformat() if pub else None,
            "source": feed["name"], "publisher": publisher or None, "cat": feed["cat"],
        })
    return out


def parse_wallstcn(feed):
    data = json.loads(get(feed["url"]))
    out = []
    for it in data.get("data", {}).get("items", []):
        text = clean(it.get("content_text") or it.get("content") or "", 260)
        title = clean(it.get("title") or "", 200) or text[:80]
        ts = it.get("display_time")
        pub = datetime.fromtimestamp(ts, timezone.utc) if ts else None
        out.append({
            "title": title, "link": it.get("uri") or "https://wallstreetcn.com/live/global",
            "summary": text if text != title else "", "published": pub.isoformat() if pub else None,
            "source": feed["name"], "publisher": "华尔街见闻", "cat": feed["cat"],
            "importance": it.get("score"),
        })
    return out


def norm_title(t):
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", t.lower())[:60]


def fetch_news():
    jobs = [(f, parse_feed) for f in CFG["feeds"]] + [(f, parse_wallstcn) for f in CFG.get("json_feeds", [])]
    items, status = [], {}
    with cf.ThreadPoolExecutor(max_workers=12) as ex:
        futs = {ex.submit(fn, f): f for f, fn in jobs}
        for fut in cf.as_completed(futs):
            f = futs[fut]
            try:
                got = fut.result()
                fresh = [i for i in got if not i["published"] or datetime.fromisoformat(i["published"]) >= CUTOFF]
                items.extend(fresh)
                status[f["name"]] = f"ok {len(fresh)}/{len(got)}"
            except Exception as e:  # keep going if one source fails
                status[f["name"]] = f"FAIL {type(e).__name__}: {str(e)[:80]}"
    # dedupe by normalised title, keep first seen
    seen, uniq = set(), []
    for i in sorted(items, key=lambda x: x["published"] or "", reverse=True):
        k = norm_title(i["title"])
        if not k or k in seen:
            continue
        seen.add(k)
        uniq.append(i)
    for n, i in enumerate(uniq, 1):
        i["id"] = n
    return uniq, status


def yahoo(symbol):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?range=5d&interval=1d"
    d = json.loads(get(url, ua="Mozilla/5.0"))["chart"]["result"][0]  # Yahoo rejects full browser UAs
    meta = d["meta"]
    closes = [c for c in d["indicators"]["quote"][0]["close"] if c is not None]
    price = meta.get("regularMarketPrice") or (closes[-1] if closes else None)
    prev = meta.get("chartPreviousClose") if len(closes) < 2 else closes[-2]
    if closes and price is not None and abs(closes[-1] - price) / price > 1e-6 and len(closes) >= 1:
        prev = closes[-1]  # market currently open: compare to last close
    chg = (price - prev) / prev * 100 if price and prev else None
    t = meta.get("regularMarketTime")
    return {"price": price, "change_pct": chg,
            "as_of": datetime.fromtimestamp(t, TZ).strftime("%m-%d %H:%M") if t else None}


def fetch_market():
    m = CFG["market"]
    out = {"indices": [], "stocks": [], "macro": [], "crypto": [], "errors": []}
    syms = [(g, s, n) for g in ("indices", "stocks", "macro") for s, n in m[g]]
    with cf.ThreadPoolExecutor(max_workers=4) as ex:
        res = {ex.submit(yahoo, s): (g, s, n) for g, s, n in syms}
        tmp = {}
        for fut in cf.as_completed(res):
            g, s, n = res[fut]
            try:
                tmp[s] = {"symbol": s, "name": n, **fut.result()}
            except Exception as e:
                out["errors"].append(f"{s}: {type(e).__name__}")
    for g, s, n in syms:
        if s in tmp:
            out[g].append(tmp[s])
    try:
        ids = ",".join(i for i, _ in m["crypto"])
        cg = json.loads(get(f"https://api.coingecko.com/api/v3/simple/price?ids={ids}&vs_currencies=usd&include_24hr_change=true"))
        for i, n in m["crypto"]:
            if i in cg:
                out["crypto"].append({"symbol": n, "name": n, "price": cg[i]["usd"],
                                      "change_pct": cg[i].get("usd_24h_change"), "as_of": "24h"})
    except Exception as e:
        out["errors"].append(f"coingecko: {type(e).__name__}")
    return out


def load_history(today):
    p = ROOT / "data" / "history.json"
    if not p.exists():
        return []
    hist = json.loads(p.read_text("utf-8"))
    start = (datetime.fromisoformat(today) - timedelta(days=7)).date().isoformat()
    return [h for h in hist if start <= h["date"] < today]


def fmt_pct(x):
    return "n/a" if x is None else f"{x:+.2f}%"


def write_digest(today, items, market, status, history):
    L = [f"# Raw digest for {today} (Beijing time; items from last {CFG.get('lookback_hours', 30)}h)", ""]
    L.append("## Market data (authoritative numbers - render.py prints the panel automatically)")
    for g in ("indices", "stocks", "macro", "crypto"):
        L.append(f"- {g}: " + "; ".join(f"{x['name']} {x['price']:.2f} ({fmt_pct(x['change_pct'])})" for x in market[g] if x.get("price")))
    if market["errors"]:
        L.append(f"- errors: {market['errors']}")
    L += ["", "## Stories already covered in the last 7 days (only include again if there is a genuinely NEW development; mark followup=true)"]
    L += [f"- {h['date']} [{h['section']}] {h['title']}" for h in history] or ["- (none yet)"]
    L += ["", "## Source status", "- " + "; ".join(f"{k}: {v}" for k, v in sorted(status.items())), ""]
    L.append("## Items  (format: [id] (category|publisher|HH:MM) title — summary)  cite by id in refs")
    by_cat = {}
    for i in items:
        by_cat.setdefault(i["cat"], []).append(i)
    for cat, lst in by_cat.items():
        L += ["", f"### {cat} ({len(lst)})"]
        for i in lst:
            t = datetime.fromisoformat(i["published"]).astimezone(TZ).strftime("%d %H:%M") if i["published"] else "?"
            pub = i.get("publisher") or i["source"]
            line = f"[{i['id']}] ({pub}|{t}) {i['title']}"
            if i.get("summary"):
                line += f" — {i['summary'][:160]}"
            L.append(line)
    (ROOT / "data" / "raw" / f"{today}.digest.md").write_text("\n".join(L), "utf-8")


def main():
    today = sys.argv[1] if len(sys.argv) > 1 else datetime.now(TZ).date().isoformat()
    (ROOT / "data" / "raw").mkdir(parents=True, exist_ok=True)
    with cf.ThreadPoolExecutor(max_workers=2) as ex:
        fn, fm = ex.submit(fetch_news), ex.submit(fetch_market)
        (items, status), market = fn.result(), fm.result()
    raw = {"date": today, "fetched_at": datetime.now(TZ).isoformat(), "status": status, "market": market, "items": items}
    (ROOT / "data" / "raw" / f"{today}.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1), "utf-8")
    write_digest(today, items, market, status, load_history(today))
    fails = [k for k, v in status.items() if v.startswith("FAIL")]
    print(f"[fetch] {today}: {len(items)} unique items from {len(status) - len(fails)}/{len(status)} sources; "
          f"market errors={len(market['errors'])}")
    if fails:
        print("[fetch] failed sources: " + ", ".join(f"{k} ({status[k]})" for k in fails))
    print(f"[fetch] digest: {ROOT / 'data' / 'raw' / (today + '.digest.md')}")


if __name__ == "__main__":
    main()
