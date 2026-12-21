"""Monthly client report: what was posted, how it did, comments and leads handled, ads and refinement.

The HTML is printed to PDF by the same headless Chrome that renders posters, so nothing extra is installed.
"""

import base64
import html
import json
import subprocess
from datetime import datetime

from . import core, growth, media

PLATFORM_NAMES = {"instagram": "Instagram", "facebook": "Facebook", "linkedin": "LinkedIn", "google_business": "Google Business"}


def engagement(values):
    values = values or {}
    return sum(int(values.get(key) or 0) for key in ("likes", "reactions", "comments", "shares", "saves", "clicks"))


def gather(conn, business_id, month):
    """Everything the report shows for one calendar month (YYYY-MM) in the client's timezone."""
    business = conn.execute("SELECT name,timezone,pack FROM businesses WHERE id=%s", (business_id,)).fetchone()
    profile = conn.execute("SELECT details,logo_id FROM profiles WHERE business_id=%s", (business_id,)).fetchone()
    zone = business["timezone"]
    in_month = "to_char({} AT TIME ZONE %s,'YYYY-MM')=%s"
    posts = conn.execute(
        f"""SELECT p.id,p.platform,p.topic,p.category,p.published_at,p.media_ids,m.values FROM posts p
            LEFT JOIN metrics m ON m.post_id=p.id
            WHERE p.business_id=%s AND p.status='published' AND {in_month.format('p.published_at')}
            ORDER BY p.published_at""", (business_id, zone, month)).fetchall()
    for post in posts:
        post["engagement"] = engagement(post["values"])
        post["reach"] = int((post["values"] or {}).get("reach") or (post["values"] or {}).get("impressions") or 0)
    by_platform = {}
    for post in posts:
        item = by_platform.setdefault(post["platform"], {"posts": 0, "engagement": 0, "reach": 0})
        item["posts"] += 1
        item["engagement"] += post["engagement"]
        item["reach"] += post["reach"]
    by_type = {}
    for post in posts:
        item = by_type.setdefault(post["category"], {"posts": 0, "engagement": 0})
        item["posts"] += 1
        item["engagement"] += post["engagement"]
    inbox = conn.execute(
        f"""SELECT count(*) AS received,
                   count(*) FILTER (WHERE status='replied') AS replied,
                   count(*) FILTER (WHERE status='replied' AND auto_replied) AS automatic,
                   count(*) FILTER (WHERE category='registration') AS leads,
                   count(*) FILTER (WHERE category='complaint') AS complaints,
                   count(*) FILTER (WHERE kind='message') AS messages
            FROM comments WHERE business_id=%s AND {in_month.format('commented_at')}""",
        (business_id, zone, month)).fetchone()
    ads = conn.execute(
        f"""SELECT count(*) AS campaigns,COALESCE(sum(spend),0) AS spend,
                   COALESCE(sum((metrics->>'clicks')::numeric),0) AS clicks,
                   COALESCE(sum((metrics->>'impressions')::numeric),0) AS impressions
            FROM ad_campaigns WHERE business_id=%s AND {in_month.format('created_at')}""",
        (business_id, zone, month)).fetchone()
    approvals = conn.execute(
        f"""SELECT count(*) FILTER (WHERE decision='approve') AS approved,
                   count(*) FILTER (WHERE decision='reject') AS rejected
            FROM approvals WHERE business_id=%s AND {in_month.format('created_at')}""",
        (business_id, zone, month)).fetchone()
    learning = conn.execute(
        f"""SELECT summary,created_at FROM prompt_versions WHERE business_id=%s AND source='learning'
            AND {in_month.format('created_at')} ORDER BY id""", (business_id, zone, month)).fetchall()
    top = sorted(posts, key=lambda post: (post["engagement"], post["reach"]), reverse=True)[:3]
    # Followers at the start and end of the month, from the daily Meta snapshots.
    followers = conn.execute(
        f"""SELECT a.label,a.platform,
                   (array_agg((s.stats->>'followers')::int ORDER BY s.day) FILTER (WHERE s.stats ? 'followers'))[1] AS first,
                   (array_agg((s.stats->>'followers')::int ORDER BY s.day DESC) FILTER (WHERE s.stats ? 'followers'))[1] AS last,
                   COALESCE(sum((s.stats->>'profile_views')::int),0) AS profile_views
            FROM account_stats s JOIN accounts a ON a.id=s.account_id
            WHERE s.business_id=%s AND to_char(s.day,'YYYY-MM')=%s GROUP BY a.id,a.label,a.platform ORDER BY a.id""",
        (business_id, month)).fetchall()
    found = growth.audience(conn, business_id)
    ad_reach = {}
    for row in conn.execute(
            f"""SELECT metrics->'audience' AS audience FROM ad_campaigns WHERE business_id=%s
                AND metrics ? 'audience' AND {in_month.format('created_at')}""", (business_id, zone, month)).fetchall():
        for dimension, values in (row["audience"] or {}).items():
            target = ad_reach.setdefault(dimension, {})
            for key, count in values.items():
                target[key] = target.get(key, 0) + count
    return {"followers": followers, "audience": growth.audience_text(found), "ad_reach": ad_reach,"business": business, "profile": profile, "month": month, "posts": posts, "by_platform": by_platform,
            "by_type": by_type, "inbox": inbox, "ads": ads, "approvals": approvals, "learning": learning, "top": top}


def image_data(conn, business_id, media_id):
    try:
        data = media.media_file(conn, business_id, media_id).read_bytes()
    except Exception:  # a missing file just leaves the thumbnail out
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")


def build_html(conn, data):
    e = html.escape
    name = data["business"]["name"]
    month = datetime.strptime(data["month"], "%Y-%m").strftime("%B %Y")
    details = data["profile"]["details"] if data["profile"] else {}
    primary = details.get("primary", "#28365f")
    posts, inbox, ads, approvals = data["posts"], data["inbox"], data["ads"], data["approvals"]
    total_engagement = sum(post["engagement"] for post in posts)
    total_reach = sum(post["reach"] for post in posts)

    def tile(value, label):
        return f'<div class="tile"><b>{e(str(value))}</b><span>{e(label)}</span></div>'

    tiles = "".join([tile(len(posts), "posts published"), tile(total_engagement, "likes, comments and shares"),
                     tile(total_reach or "—", "people reached"), tile(inbox["replied"], "comments and messages answered"),
                     tile(inbox["leads"], "enquiries")])
    rows = "".join(f"<tr><td>{e(PLATFORM_NAMES.get(platform, platform))}</td><td>{item['posts']}</td>"
                   f"<td>{item['engagement']}</td><td>{item['reach'] or '—'}</td></tr>"
                   for platform, item in sorted(data["by_platform"].items()))
    types = "".join(f"<tr><td>{e(kind)}</td><td>{item['posts']}</td><td>{round(item['engagement'] / item['posts'], 1)}</td></tr>"
                    for kind, item in sorted(data["by_type"].items(), key=lambda pair: -pair[1]["engagement"] / pair[1]["posts"]))
    top = ""
    for post in data["top"]:
        thumb = image_data(conn, data["business_id"], post["media_ids"][0]) if post["media_ids"] else ""
        picture = f"<img src={json.dumps(thumb)}>" if thumb else '<div class="noimg"></div>'
        reached = f" · {post['reach']} reached" if post["reach"] else ""
        top += (f'<div class="post">{picture}<div><b>{e(post["topic"])}</b>'
                f'<span>{e(PLATFORM_NAMES.get(post["platform"], post["platform"]))} · {post["published_at"]:%d %b}</span>'
                f'<span>{post["engagement"]} interactions{reached}</span></div></div>')
    learning = "".join(f"<li>{e(item['summary'])}</li>" for item in data["learning"])
    best_reached = "; ".join(f"{label} {growth.shares(values, 1)[0][0]} ({growth.shares(values, 1)[0][1]}%)"
                             for label, values in (("ages", data["ad_reach"].get("age", {})),
                                                   ("on", data["ad_reach"].get("placement", {})))
                             if growth.shares(values, 1))
    ads_block = (f"<h2>Ads</h2><p>{ads['campaigns']} campaign(s), ₹{ads['spend']:,.0f} spent, "
                 f"{int(ads['impressions']):,} impressions and {int(ads['clicks']):,} clicks."
                 f"{e(' Most reached: ' + best_reached + '.') if best_reached else ''}</p>" if ads["campaigns"] else "")
    def change(row):
        return "—" if row["first"] is None or row["last"] is None else f"{row['last'] - row['first']:+d}"

    follower_rows = "".join(
        f"<tr><td>{e(row['label'])} ({e(PLATFORM_NAMES.get(row['platform'], row['platform']))})</td>"
        f"<td>{row['last'] if row['last'] is not None else '—'}</td><td>{change(row)}</td>"
        f"<td>{row['profile_views'] or '—'}</td></tr>" for row in data["followers"])
    audience = f"<p>{e(data['audience'])}</p>" if data["audience"] else ""
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
      @page {{ size:A4; margin:16mm 14mm; }}
      body {{ font-family:Arial,"Helvetica Neue",sans-serif; color:#1d2433; font-size:11pt; }}
      header {{ border-bottom:3px solid {e(primary)}; padding-bottom:8px; margin-bottom:16px; }}
      header h1 {{ margin:0; font-size:20pt; }} header p {{ margin:2px 0 0; color:#5b6375; }}
      h2 {{ font-size:13pt; margin:22px 0 8px; color:{e(primary)}; }}
      .tiles {{ display:grid; grid-template-columns:repeat(5,1fr); gap:8px; }}
      .tile {{ border:1px solid #dde1ea; border-radius:8px; padding:10px; }}
      .tile b {{ display:block; font-size:18pt; }} .tile span {{ font-size:8.5pt; color:#5b6375; }}
      table {{ width:100%; border-collapse:collapse; }} th,td {{ text-align:left; padding:6px 4px; border-bottom:1px solid #e6e8ef; }}
      th {{ font-size:9pt; color:#5b6375; font-weight:600; }}
      .post {{ display:flex; gap:12px; margin-bottom:10px; break-inside:avoid; }}
      .post img,.noimg {{ width:90px; height:112px; object-fit:cover; border-radius:6px; background:#eef0f5; }}
      .post div {{ display:flex; flex-direction:column; gap:3px; }} .post span {{ color:#5b6375; font-size:9.5pt; }}
      footer {{ margin-top:26px; color:#8a90a0; font-size:8.5pt; }}
    </style></head><body>
      <header><h1>{e(name)}</h1><p>Social media report · {e(month)}</p></header>
      <div class="tiles">{tiles}</div>
      {"<h2>By platform</h2><table><tr><th>Platform</th><th>Posts</th><th>Interactions</th><th>Reach</th></tr>" + rows + "</table>" if rows else "<p>No posts were published this month.</p>"}
      {"<h2>Followers</h2><table><tr><th>Account</th><th>Followers</th><th>Change this month</th><th>Profile visits</th></tr>" + follower_rows + "</table>" + audience if follower_rows else audience}
      {"<h2>Best posts</h2>" + top if top else ""}
      {"<h2>Post types</h2><table><tr><th>Type</th><th>Posts</th><th>Average interactions</th></tr>" + types + "</table>" if types else ""}
      <h2>Comments and messages</h2>
      <p>{inbox['received']} received ({inbox['messages']} direct messages), {inbox['replied']} answered
         ({inbox['automatic']} automatically), {inbox['leads']} enquiries and {inbox['complaints']} complaints.</p>
      <h2>Approvals</h2><p>{approvals['approved']} drafts approved and {approvals['rejected']} rejected.</p>
      {ads_block}
      {"<h2>What we changed</h2><ul>" + learning + "</ul>" if learning else ""}
      <footer>Engagement keeps arriving for a few days after posting, so the latest posts may still grow.</footer>
    </body></html>"""


def pdf(conn, business_id, month):
    data = gather(conn, business_id, month)
    data["business_id"] = business_id
    document = build_html(conn, data)
    try:
        result = subprocess.run(["node", str(core.ROOT / "frontend/posters/pdf.mjs")], input=document.encode(),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("The report could not be rendered. Check Node and Chrome.") from exc
    return result.stdout, data
