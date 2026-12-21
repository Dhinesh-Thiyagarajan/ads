"""Meta analytics: full post metrics from Meta, daily account snapshots with the followers' demographics and
online hours, posting times and ad targeting from them, and scoring on reach, saves and shares."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from backend import ads, ai, core, growth, report, social
from backend.tests import test_growth

ZONE = "Asia/Kolkata"


class Reply:
    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body


def fake_meta(routes):
    """A stand-in for social.call. Routes map (last path part, metric, breakdown) to a body or an exception;
    None matches anything. Unknown requests fail as Meta does for an unsupported metric."""
    seen = []

    def call(method, url, *, token=None, params=None, **kwargs):
        params = params or {}
        key = (url.rsplit("/", 1)[-1], params.get("metric"), params.get("breakdown"))
        seen.append(key)
        for pattern, body in routes.items():
            if all(want is None or want == got for want, got in zip(pattern, key)):
                if isinstance(body, Exception):
                    raise body
                return Reply(body)
        raise social.SocialError("Platform request returned HTTP 400 (code 100).")
    return call, seen


def rejected():
    return social.SocialError("Platform request returned HTTP 400 (code 100).")


IG_ACCOUNT = {"platform": "instagram", "external_id": "1784", "scopes": ["instagram_basic", "instagram_manage_insights"]}


class MetaCalls(unittest.TestCase):
    def test_insight_permissions_are_asked_for_but_optional(self):
        self.assertIn("instagram_manage_insights", social.scopes("instagram"))
        self.assertIn("read_insights", social.scopes("facebook"))
        self.assertNotIn("instagram_manage_insights", social.required_scopes("instagram"))
        self.assertNotIn("read_insights", social.required_scopes("facebook"))
        self.assertTrue(social.has_insights(IG_ACCOUNT))
        self.assertFalse(social.has_insights(IG_ACCOUNT | {"scopes": ["instagram_basic"]}))
        self.assertTrue(social.has_insights({"platform": "linkedin", "scopes": []}))

    def test_instagram_reel_keeps_the_metrics_meta_still_accepts(self):
        full = ",".join(social.IG_MEDIA_METRICS["REELS"])
        call, seen = fake_meta({
            ("m1", None, None): {"like_count": 40, "comments_count": 6, "media_product_type": "REELS"},
            ("insights", full, None): rejected(),
            ("insights", "reach", None): {"data": [{"name": "reach", "values": [{"value": 900}]}]},
            ("insights", "views", None): {"data": [{"name": "views", "total_value": {"value": 2400}}]},
            ("insights", "saved", None): {"data": [{"name": "saved", "values": [{"value": 31}]}]},
            ("insights", "shares", None): {"data": [{"name": "shares", "values": [{"value": 12}]}]},
            ("insights", "ig_reels_avg_watch_time", None): {"data": [{"name": "ig_reels_avg_watch_time", "values": [{"value": 6400}]}]},
        })
        with patch.object(social, "call", side_effect=call):
            values = social.insights("instagram", "m1", IG_ACCOUNT, "token")
        self.assertEqual(values, {"likes": 40, "comments": 6, "reach": 900, "views": 2400, "saves": 31, "shares": 12,
                                  "avg_watch_seconds": 6.4})
        # The full list was tried first, then each metric on its own.
        self.assertEqual(seen[1], ("insights", full, None))

    def test_instagram_without_the_permission_reads_only_counts(self):
        call, seen = fake_meta({("m1", None, None): {"like_count": 4, "comments_count": 1, "media_product_type": "FEED"}})
        with patch.object(social, "call", side_effect=call):
            values = social.insights("instagram", "m1", IG_ACCOUNT | {"scopes": []}, "token")
        self.assertEqual(values, {"likes": 4, "comments": 1})
        self.assertEqual(len(seen), 1)

    def test_facebook_post_reach_views_and_shares(self):
        call, _ = fake_meta({
            ("p1", None, None): {"reactions": {"summary": {"total_count": 20}}, "comments": {"summary": {"total_count": 3}},
                                 "shares": {"count": 5}},
            ("insights", "post_total_media_view_unique,post_media_view", None): {"data": [
                {"name": "post_total_media_view_unique", "values": [{"value": 700}]},
                {"name": "post_media_view", "values": [{"value": 1100}]}]},
        })
        account = {"platform": "facebook", "external_id": "page", "scopes": ["read_insights"]}
        with patch.object(social, "call", side_effect=call):
            values = social.insights("facebook", "p1", account, "token")
        self.assertEqual(values, {"reactions": 20, "comments": 3, "shares": 5, "reach": 700, "views": 1100})

    def test_expired_token_is_not_swallowed(self):
        call, _ = fake_meta({("m1", None, None): {"like_count": 1, "media_product_type": "FEED"},
                             ("insights", None, None): social.SocialError("expired", expired=True)})
        with patch.object(social, "call", side_effect=call), self.assertRaises(social.SocialError):
            social.insights("instagram", "m1", IG_ACCOUNT, "token")

    def test_account_snapshot_with_audience_and_online_hours(self):
        demographics = lambda rows: {"data": [{"name": "follower_demographics", "total_value": {"breakdowns": [
            {"dimension_keys": ["x"], "results": [{"dimension_values": [k], "value": v} for k, v in rows.items()]}]}}]}
        routes = {("1784", None, None): {"followers_count": 1250, "media_count": 80},
                  ("insights", "reach,views,profile_views,accounts_engaged,total_interactions,website_clicks", None): {"data": [
                      {"name": "reach", "total_value": {"value": 3100}}, {"name": "profile_views", "total_value": {"value": 44}}]},
                  ("insights", "follower_demographics", "age"): demographics({"25-34": 500, "35-44": 300, "18-24": 100}),
                  ("insights", "follower_demographics", "gender"): demographics({"F": 700, "M": 300}),
                  ("insights", "follower_demographics", "city"): demographics({"Chennai, Tamil Nadu": 600}),
                  ("insights", "follower_demographics", "country"): rejected(),
                  # 9 am and 10 am Pacific on 15 January (UTC-8) are 17:00 and 18:00 UTC.
                  ("insights", "online_followers", None): {"data": [{"name": "online_followers", "values": [
                      {"value": {"9": 120, "10": 80}, "end_time": "2027-01-15T08:00:00+0000"}, {"value": {}}]}]}}
        call, _ = fake_meta(routes)
        with patch.object(social, "call", side_effect=call):
            found = social.account_stats(IG_ACCOUNT, "token")
        self.assertEqual(found["stats"], {"followers": 1250, "reach": 3100, "profile_views": 44})
        self.assertEqual(found["audience"]["gender"], {"F": 700, "M": 300})
        self.assertNotIn("country", found["audience"])
        self.assertEqual(found["online"], {"17": 120, "18": 80})


class Planning(unittest.TestCase):
    def test_posting_slots_prefer_the_given_hours(self):
        now = datetime(2027, 1, 10, 6, tzinfo=timezone.utc)
        zone = ZoneInfo(ZONE)
        default = list(ai.slots(2, 2, ZONE, set(), now=now))
        self.assertEqual([moment.astimezone(zone).hour for moment in default], [11, 11])
        chosen = list(ai.slots(3, 1, ZONE, set(), now=now, hours=[19, 18]))
        # All three fall on the same day: the best hour, the next one, then the first default hour.
        self.assertEqual([moment.astimezone(zone).hour for moment in chosen], [19, 18, 11])

    def test_ad_targeting_and_writer_note_from_followers(self):
        found = {"age": {"13-17": 50, "18-24": 100, "25-34": 500, "35-44": 300, "45-54": 50},
                 "gender": {"F": 650, "M": 330, "U": 20}, "country": {"IN": 900, "AE": 90},
                 "city": {"Chennai, Tamil Nadu": 500, "Bengaluru, Karnataka": 200}}
        hint = growth.targeting_hint(found)
        self.assertEqual((hint["age_min"], hint["age_max"], hint["countries"]), (25, 44, ["IN"]))
        self.assertEqual(growth.audience_text(found),
                         "Followers: 65% women; ages 25-34 (50%), 35-44 (30%); top cities: Chennai, Bengaluru.")
        self.assertIsNone(growth.targeting_hint({}))

    def test_sandbox_ads_report_who_they_reached(self):
        audience = ads.sandbox_audience(7, 10_000)
        self.assertEqual(set(audience), {"age", "gender", "placement", "region"})
        self.assertLessEqual(sum(audience["age"].values()), 10_000)
        self.assertEqual(audience, ads.sandbox_audience(7, 10_000))


class MetaAnalyticsTests(test_growth.GrowthTests):
    def instagram(self, scopes=("instagram_basic", "instagram_manage_insights")):
        with core.db() as conn:
            return conn.execute(
                """INSERT INTO accounts(business_id,platform,external_id,label,token,is_default,scopes)
                   VALUES (%s,'instagram','1784','shop.insta',%s,true,%s) RETURNING *""",
                (self.bid, core.cipher().encrypt(b"ig-token").decode(), list(scopes))).fetchone()

    def test_daily_snapshot_feeds_overview_hours_and_ads(self):
        account = self.instagram()
        snapshot = {"stats": {"followers": 1250, "reach": 3100},
                    "audience": {"age": {"25-34": 500, "35-44": 300}, "gender": {"F": 700, "M": 300}, "country": {"IN": 1000}},
                    "online": {"13": 300, "14": 200, "2": 900}}
        with patch.object(social, "account_stats", return_value=snapshot):
            self.assertEqual(growth.sync_account_stats(self.bid, ZONE), 1)
        # A later snapshot that lacks demographics keeps the ones already saved for the day.
        with patch.object(social, "account_stats", return_value={"stats": {"followers": 1260}, "audience": {}, "online": {}}):
            growth.sync_account_stats(self.bid, ZONE)
        overview = self.client.get(self.path + "/analytics/overview")
        self.assertEqual(overview.status_code, 200, overview.text)
        body = overview.json()
        self.assertEqual(body["accounts"][0]["history"][-1]["followers"], 1260)
        self.assertTrue(body["accounts"][0]["insights"])
        self.assertEqual(body["audience"]["gender"][0], ["F", 70])
        self.assertIn("70% women", body["audience_summary"])
        # 13:00 and 14:00 UTC are 18:30 and 19:30 in India; 02:00 UTC (07:30) is outside the posting window.
        self.assertEqual((body["best_hours"], body["hours_source"]), ([18, 19], "followers"))
        hint = self.client.get(self.path + "/ads").json()["audience_hint"]
        self.assertEqual((hint["age_min"], hint["age_max"], hint["countries"]), (25, 44, ["IN"]))
        with core.db() as conn:
            details = growth.with_audience(conn, self.bid, {"name": "Shop"})
        self.assertIn("ages 25-34", details["audience_from_meta"])
        self.assertEqual(account["platform"], "instagram")

    def test_old_connections_are_flagged_for_reconnecting(self):
        self.instagram(scopes=("instagram_basic",))
        body = self.client.get(self.path + "/analytics/overview").json()
        self.assertFalse(body["accounts"][0]["insights"])
        self.assertEqual(body["hours_source"], "default")
        self.assertIsNone(self.client.get(self.path + "/ads").json()["audience_hint"])

    def test_reach_and_saves_count_in_the_score(self):
        account = self.facebook_account()
        wide = self.published(account["id"], topic="Wide reach", external="p-1")
        narrow = self.published(account["id"], topic="Narrow reach", external="p-2")
        saved = self.published(account["id"], topic="Saved a lot", external="p-3")
        with core.db() as conn:
            for post, values in ((wide, {"reactions": 10, "reach": 4000}), (narrow, {"reactions": 10, "reach": 1000}),
                                 (saved, {"reactions": 10, "reach": 1000, "saves": 3})):
                conn.execute("INSERT INTO metrics(business_id,post_id,values) VALUES (%s,%s,%s)",
                             (self.bid, post["id"], Jsonb(values)))
            ranked = growth.performance(conn, self.bid)
        self.assertEqual([item["topic"] for item in ranked], ["Wide reach", "Saved a lot", "Narrow reach"])
        self.assertEqual(ranked[0]["reach"], 4000)
        with core.db() as conn:
            brief = growth.learning_brief(conn, ranked[1], ZoneInfo(ZONE))
        self.assertEqual((brief["saves"], brief["reach"]), (3, 1000))

    def test_report_shows_followers_and_audience(self):
        account = self.instagram()
        month = core.utcnow().astimezone(ZoneInfo(ZONE)).strftime("%Y-%m")
        today = core.utcnow().astimezone(ZoneInfo(ZONE)).date()
        with core.db() as conn:
            for day, followers in ((today.replace(day=1), 1000), (today, 1080)):
                conn.execute("""INSERT INTO account_stats(business_id,account_id,day,stats,audience) VALUES (%s,%s,%s,%s,%s)
                                ON CONFLICT(account_id,day) DO UPDATE SET stats=excluded.stats""",
                             (self.bid, account["id"], day, Jsonb({"followers": followers, "profile_views": 10}),
                              Jsonb({"gender": {"F": 6, "M": 4}})))
            data = report.gather(conn, self.bid, month)
            data["business_id"] = self.bid
            page = report.build_html(conn, data)
        row = data["followers"][0]
        self.assertEqual((row["first"], row["last"]), (1000, 1080) if today.day > 1 else (1080, 1080))
        self.assertIn("<h2>Followers</h2>", page)
        self.assertIn("60% women", page)


# Keep unittest from re-running the inherited GrowthTests through this module.
for name in [n for n in dir(test_growth.GrowthTests) if n.startswith("test_")]:
    if name not in MetaAnalyticsTests.__dict__:
        setattr(MetaAnalyticsTests, name, None)
del test_growth
