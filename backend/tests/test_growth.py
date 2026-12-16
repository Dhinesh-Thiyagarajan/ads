import io
import unittest
import os
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from PIL import Image

from backend import ads, core, growth, social
from backend.ai import AdCopy, CommentBatch, CommentResult, Insight, Learnings, Writer
from backend.tests import test_platform as base


class GrowthTests(unittest.TestCase):
    setUpClass = classmethod(base.DatabaseTests.setUpClass.__func__)
    tearDownClass = classmethod(base.DatabaseTests.tearDownClass.__func__)
    setUp = base.DatabaseTests.setUp

    def facebook_account(self):
        with core.db() as conn:
            return conn.execute(
                """INSERT INTO accounts(business_id,platform,external_id,label,token,is_default)
                   VALUES (%s,'facebook','page-1','Test Page',%s,true) RETURNING *""",
                (self.bid, core.cipher().encrypt(b"page-token").decode())).fetchone()

    def published(self, account_id=None, topic="Python practice", external="page-1_post-1", likes=None, media_ids=(),
                  days_ago=4, category="Educational"):
        with core.db() as conn:
            post = conn.execute(
                """INSERT INTO posts(business_id,platform,topic,category,caption,hashtags,account_id,status,external_id,
                   published_at,media_ids) VALUES (%s,'facebook',%s,%s,'Build a Python practice habit.',
                   ARRAY['#Python'],%s,'published',%s,now()-make_interval(days=>%s),%s) RETURNING *""",
                (self.bid, topic, category, account_id, external, days_ago, list(media_ids))).fetchone()
            if likes is not None:
                conn.execute("INSERT INTO metrics(business_id,post_id,values) VALUES (%s,%s,%s)",
                             (self.bid, post["id"], core_json({"reactions": likes, "comments": 1})))
        return post

    def settings(self, **values):
        current = self.client.get(self.path + "/growth").json()["settings"]
        reply = self.client.put(self.path + "/growth", json=current | values)
        self.assertEqual(reply.status_code, 200, reply.text)

    # ---------- comments ----------

    def test_comments_are_sorted_auto_answered_and_queued(self):
        account = self.facebook_account()
        post = self.published(account["id"])
        found = [{"id": "c1", "author": "Asha", "author_id": "u1", "message": "Loved this, thank you!", "created": None},
                 {"id": "c2", "author": "Ravi", "author_id": "u2", "message": "How do I register for the batch?", "created": None},
                 {"id": "c3", "author": "Bot", "author_id": "u3", "message": "Earn $$$ fast at scam.example", "created": None},
                 {"id": "c4", "author": "Test Page", "author_id": "page-1", "message": "Thanks all!", "created": None}]
        analysis = CommentBatch(results=[
            CommentResult(index=0, category="praise", sentiment="positive", confidence=.95, answerable=False,
                          summary="Thanks", reply="Thank you, Asha!"),
            CommentResult(index=1, category="registration", sentiment="neutral", confidence=.9, answerable=False,
                          summary="Wants to register", reply="Please call us to register."),
            CommentResult(index=2, category="spam", sentiment="neutral", confidence=.99, answerable=False,
                          summary="Spam", reply="")])
        cfg = growth.GrowthSettings()
        with patch.object(social, "comments", return_value=found):
            self.assertEqual(growth.sync_comments(self.bid, cfg), 3)  # the Page's own comment is ignored
        with patch.object(Writer, "analyze_comments", return_value=analysis) as analyze:
            self.assertTrue(growth.analyze_comments(self.bid, cfg))
        self.assertIn("Loved this", str(analyze.call_args))
        with patch.object(social, "reply", return_value="r1") as reply:
            growth.send_replies(self.bid)
        reply.assert_called_once_with("facebook", "c1", "Thank you, Asha!", "page-token")
        data = self.client.get(self.path + "/comments").json()
        status = {c["external_id"]: (c["status"], c["category"], c["auto_replied"]) for c in data["comments"]}
        self.assertEqual(status["c1"], ("replied", "praise", True))
        self.assertEqual(status["c2"], ("awaiting_approval", "registration", False))
        self.assertEqual(status["c3"], ("hidden", "spam", False))
        self.assertEqual(self.client.get(self.path).json()["badges"]["comments"], 1)
        notices = [n["message"] for n in self.client.get(self.path).json()["notifications"]]
        self.assertTrue(any("Registration enquiry from Ravi" in n for n in notices))
        registration = next(c for c in data["comments"] if c["external_id"] == "c2")
        sent = self.client.post(f"{self.path}/comments/{registration['id']}/send", json={"reply": "Call 98765 to join."})
        self.assertEqual(sent.status_code, 200, sent.text)
        with patch.object(social, "reply", return_value="r2") as reply:
            growth.send_replies(self.bid)
        reply.assert_called_once_with("facebook", "c2", "Call 98765 to join.", "page-token")
        self.assertEqual(self.client.post(f"{self.path}/comments/{registration['id']}/send", json={}).status_code, 409)

    def test_auto_reply_limits_and_uncertain_failures(self):
        account = self.facebook_account()
        self.published(account["id"])
        self.settings(max_auto_replies_per_hour=0)
        cfg = growth.GrowthSettings(max_auto_replies_per_hour=0)
        with patch.object(social, "comments", return_value=[{"id": "c9", "author": "A", "author_id": "u", "message": "Great!", "created": None}]):
            growth.sync_comments(self.bid, cfg)
        result = CommentBatch(results=[CommentResult(index=0, category="praise", sentiment="positive", confidence=.99,
                                                     answerable=True, summary="", reply="Thanks!")])
        with patch.object(Writer, "analyze_comments", return_value=result):
            growth.analyze_comments(self.bid, cfg)
        comment = self.client.get(self.path + "/comments").json()["comments"][0]
        self.assertEqual(comment["status"], "awaiting_approval")
        self.client.post(f"{self.path}/comments/{comment['id']}/send", json={})
        with patch.object(social, "reply", side_effect=social.SocialError("timeout", uncertain=True)):
            growth.send_replies(self.bid)
        comment = self.client.get(self.path + "/comments").json()["comments"][0]
        self.assertEqual(comment["status"], "failed")
        self.assertIn("check the platform", comment["error"])

    def test_sandbox_test_comments_never_call_the_platform(self):
        post = self.published()
        with patch.dict(os.environ, {"SANDBOX_MODE": "false"}):
            self.assertEqual(self.client.post(self.path + "/comments/test", json={"post_id": post["id"], "message": "Hi"}).status_code, 403)
        with patch.dict(os.environ, {"SANDBOX_MODE": "true"}):
            made = self.client.post(self.path + "/comments/test", json={"post_id": post["id"], "message": "Is it free?"})
        self.assertEqual(made.status_code, 201, made.text)
        with core.db() as conn:
            conn.execute("UPDATE comments SET status='approved',reply='See our website.' WHERE id=%s", (made.json()["id"],))
        with patch.object(social, "reply") as reply:
            growth.send_replies(self.bid)
        reply.assert_not_called()

    # ---------- ads ----------

    def sandbox_campaign(self, days=7, daily=300):
        post = self.published(external="page-1_boost")
        with patch.dict(os.environ, {"SANDBOX_MODE": "true"}):
            account = self.client.post(self.path + "/ads/sandbox/meta_ads").json()
        made = self.client.post(self.path + "/ads/campaigns", json={
            "post_id": post["id"], "ad_account_id": account["id"], "objective": "engagement",
            "daily_budget": daily, "days": days, "audience": {"countries": ["in"]}})
        self.assertEqual(made.status_code, 201, made.text)
        copy = AdCopy(primary_text="Practise Python every day with us.", headline="Python practice", description="Join now")
        with patch.object(Writer, "ad_copy", return_value=copy):
            self.assertTrue(growth.write_ad_copy(self.bid))
        return self.client.get(self.path + "/ads").json()["campaigns"][0]

    def test_long_ad_headlines_are_never_cut_mid_word(self):
        self.assertEqual(growth.clip("Saturday Doubt-Clearing Sessions: Get Personal Help", 40),
                         "Saturday Doubt-Clearing Sessions: Get")
        self.assertEqual(growth.clip("Short", 40), "Short")
        post = self.published(external="page-1_boost")
        with patch.dict(os.environ, {"SANDBOX_MODE": "true"}):
            account = self.client.post(self.path + "/ads/sandbox/meta_ads").json()
        self.client.post(self.path + "/ads/campaigns", json={
            "post_id": post["id"], "ad_account_id": account["id"], "objective": "engagement",
            "daily_budget": 300, "days": 7, "audience": {"countries": ["in"]}})
        copy = AdCopy(primary_text="Practise Python every day with us.",
                      headline="Weekend Python Practice Sessions: Get Personal Help Now",
                      headlines=["Weekend Python Practice"], description="Join our small weekend batches now")
        with patch.object(Writer, "ad_copy", return_value=copy):
            self.assertTrue(growth.write_ad_copy(self.bid))
        written = self.client.get(self.path + "/ads").json()["campaigns"][0]["copy"]
        self.assertEqual(written["headline"], "Weekend Python Practice")
        self.assertEqual(written["description"], "Join our small weekend batches")

    def test_campaigns_need_approval_within_caps(self):
        campaign = self.sandbox_campaign()
        self.assertEqual(campaign["status"], "awaiting_approval")
        self.assertEqual(campaign["audience"]["countries"], ["IN"])
        path = f"{self.path}/ads/campaigns/{campaign['id']}"
        refused = self.client.post(path + "/approve", json={"revision": 1})
        self.assertEqual(refused.status_code, 422)
        self.assertIn("monthly ad budget cap", refused.text)
        self.settings(ads_monthly_cap=1000)
        refused = self.client.post(path + "/approve", json={"revision": 1})
        self.assertEqual(refused.status_code, 422)
        self.assertIn("exceed the monthly cap", refused.text)
        edited = self.client.put(path, json={"revision": 1, "daily_budget": 300, "days": 3, "start_at": campaign["start_at"],
                                             "audience": campaign["audience"], "copy": campaign["copy"]})
        self.assertEqual(edited.status_code, 200, edited.text)
        self.assertEqual(Decimal(str(edited.json()["total_budget"])), Decimal("900"))
        self.assertEqual(self.client.post(path + "/approve", json={"revision": 2}).status_code, 200)
        self.assertTrue(growth.launch_ads(self.bid))
        live = self.client.get(self.path + "/ads").json()["campaigns"][0]
        self.assertEqual(live["status"], "active")
        self.assertEqual(live["external"]["campaign_id"], f"sandbox-{campaign['id']}")
        # Two simulated days of delivery, then the total budget stops it.
        with core.db() as conn:
            conn.execute("UPDATE ad_campaigns SET synced_at=now()-interval '2 days',start_at=now()-interval '2 days' WHERE id=%s", (campaign["id"],))
        growth.sync_ads(self.bid, growth.GrowthSettings(ads_monthly_cap=1000), "Asia/Kolkata")
        live = self.client.get(self.path + "/ads").json()["campaigns"][0]
        self.assertAlmostEqual(float(live["spend"]), 552, delta=1)
        self.assertEqual(self.client.post(path + "/pause", json={"revision": 2}).status_code, 200)
        self.assertEqual(self.client.post(path + "/resume", json={"revision": 2}).status_code, 200)
        with core.db() as conn:
            conn.execute("UPDATE ad_campaigns SET synced_at=now()-interval '5 days' WHERE id=%s", (campaign["id"],))
        growth.sync_ads(self.bid, growth.GrowthSettings(ads_monthly_cap=1000), "Asia/Kolkata")
        done = self.client.get(self.path + "/ads").json()["campaigns"][0]
        self.assertEqual(done["status"], "completed")
        self.assertLessEqual(Decimal(str(done["spend"])), Decimal("900"))

    def test_changes_after_approval_block_launch(self):
        campaign = self.sandbox_campaign(days=2)
        self.settings(ads_monthly_cap=5000)
        self.assertEqual(self.client.post(f"{self.path}/ads/campaigns/{campaign['id']}/approve", json={"revision": 1}).status_code, 200)
        with core.db() as conn:
            conn.execute("UPDATE ad_campaigns SET daily_budget=daily_budget*10,total_budget=total_budget*10 WHERE id=%s", (campaign["id"],))
        growth.launch_ads(self.bid)
        blocked = self.client.get(self.path + "/ads").json()["campaigns"][0]
        self.assertEqual(blocked["status"], "awaiting_approval")
        self.assertIn("changed after approval", blocked["error"])

    def test_monthly_cap_pauses_live_campaigns(self):
        campaign = self.sandbox_campaign(days=2)
        self.settings(ads_monthly_cap=5000)
        self.client.post(f"{self.path}/ads/campaigns/{campaign['id']}/approve", json={"revision": 1})
        growth.launch_ads(self.bid)
        with core.db() as conn:
            conn.execute("UPDATE ad_campaigns SET spend=400 WHERE id=%s", (campaign["id"],))
        with patch.object(ads, "report", return_value=(Decimal("400"), {})):
            growth.sync_ads(self.bid, growth.GrowthSettings(ads_monthly_cap=300), "Asia/Kolkata")
        self.assertEqual(self.client.get(self.path + "/ads").json()["campaigns"][0]["status"], "paused")

    def test_meta_launch_activates_last_and_reports_partial_failures(self):
        calls = []

        def fake(method, url, **kwargs):
            calls.append((url.rsplit("/", 1)[-1], kwargs.get("data", {})))
            if url.endswith("/adimages"):
                return {"images": {"creative.jpg": {"hash": "h1"}}}
            return {"id": f"id{len(calls)}"}

        campaign = {"id": 5, "name": "Python", "objective": "traffic", "total_budget": Decimal("900"), "daily_budget": Decimal("300"),
                    "currency": "INR", "start_at": core.utcnow(), "end_at": core.utcnow() + timedelta(days=3),
                    "audience": {"countries": ["IN"], "age_min": 18, "age_max": 40},
                    "copy": {"link": "https://example.test", "primary_text": "Learn", "headline": "Python"}}
        image = io.BytesIO()
        Image.new("RGB", (8, 8)).save(image, format="JPEG")
        path = core.MEDIA_DIR / "ad-test.jpg"
        path.write_bytes(image.getvalue())
        account = {"external_id": "act_1", "provider": "meta_ads", "sandbox": False}
        with patch.object(ads, "request", side_effect=fake):
            created = ads.meta_launch(campaign, account, {}, path, "page-9", "token")
        self.assertEqual([c[0] for c in calls], ["campaigns", "adsets", "adimages", "adcreatives", "ads", created["campaign_id"]])
        self.assertEqual(calls[0][1]["status"], "PAUSED")
        self.assertEqual(calls[0][1]["special_ad_categories"], "[]")
        self.assertEqual(calls[1][1]["lifetime_budget"], "90000")
        self.assertEqual(calls[-1][1], {"status": "ACTIVE"})

        def failing(method, url, **kwargs):
            if url.endswith("/ads"):
                raise social.SocialError("Ads platform returned HTTP 400: Invalid creative.")
            return fake(method, url, **kwargs)

        calls.clear()
        with patch.object(ads, "request", side_effect=failing), self.assertRaises(ads.LaunchError) as raised:
            ads.meta_launch(campaign, account, {}, path, "page-9", "token")
        self.assertIn("campaign_id", raised.exception.created)
        self.assertNotIn({"status": "ACTIVE"}, [c[1] for c in calls])

    def test_google_launch_builds_a_search_campaign(self):
        bodies = []

        def fake(method, url, **kwargs):
            bodies.append((url, kwargs.get("json")))
            if url.endswith("googleAds:search"):
                return {"results": [{"geoTargetConstant": {"resourceName": "geoTargetConstants/2356"}}]}
            return {"results": [{"resourceName": f"customers/1/x/{len(bodies)}"}]}

        campaign = {"id": 6, "name": "Python", "daily_budget": Decimal("250.5"), "start_at": core.utcnow(),
                    "end_at": core.utcnow() + timedelta(days=5), "timezone": "Asia/Kolkata",
                    "audience": {"countries": ["IN"], "locations": [], "keywords": ["python course", "learn python"]},
                    "copy": {"link": "https://example.test", "headlines": ["Learn Python", "Python Classes", "Join Today"],
                             "descriptions": ["Small batches.", "Practical lessons."]}}
        with patch.object(ads, "request", side_effect=fake):
            ads.google_launch(campaign, {"external_id": "1"}, "token")
        mutated = [url.rsplit("/", 1)[-1] for url, _ in bodies]
        self.assertEqual(mutated, ["campaignBudgets:mutate", "campaigns:mutate", "googleAds:search", "campaignCriteria:mutate",
                                   "adGroups:mutate", "adGroupAds:mutate", "adGroupCriteria:mutate", "campaigns:mutate"])
        self.assertEqual(bodies[0][1]["operations"][0]["create"]["amountMicros"], "250500000")
        created = bodies[1][1]["operations"][0]["create"]
        self.assertEqual(created["status"], "PAUSED")
        self.assertTrue(created["endDateTime"].endswith("23:59:59"))
        self.assertEqual(bodies[-1][1]["operations"][0]["update"]["status"], "ENABLED")

    def test_campaign_validation(self):
        base = {"provider": "google_ads", "objective": "search", "audience": {"keywords": ["x"]},
                "copy": {"link": "https://e.test", "headlines": ["a", "b"], "descriptions": ["c", "d"]}}
        with self.assertRaisesRegex(ValueError, "3 to 15 headlines"):
            ads.validate(base, {})
        meta = {"provider": "meta_ads", "objective": "engagement", "audience": {}, "copy": {}}
        with self.assertRaisesRegex(ValueError, "already published on a Facebook Page"):
            ads.validate(meta, {"platform": "instagram", "status": "published", "external_id": "1"})

    # ---------- learning ----------

    def test_learning_ranks_posts_updates_guidance_and_can_be_undone(self):
        self.assertEqual(self.client.post(self.path + "/insights/learn").status_code, 409)
        posts = [self.published(topic=f"Topic {n}", external=f"page-1_{n}", likes=likes) for n, likes in enumerate([5, 40, 8, 12])]
        with core.db() as conn:
            for sentiment in ("positive", "positive", "negative"):
                conn.execute("""INSERT INTO comments(business_id,post_id,platform,external_id,message,category,sentiment,status)
                                VALUES (%s,%s,'facebook',%s,'Great class','praise',%s,'replied')""",
                             (self.bid, posts[3]["id"], os.urandom(6).hex(), sentiment))
        ranked = self.client.get(self.path + "/insights").json()["ranked"]
        self.assertEqual(ranked[0]["topic"], "Topic 1")
        self.assertEqual(ranked[1]["topic"], "Topic 3")  # positive comments lift it above Topic 2
        learned = Learnings(summary="Hands-on project posts win.", insights=[Insight(finding="Projects beat theory", evidence="Topic 1: 40 likes")],
                            guidance="- Lead with a concrete project.\n- Avoid abstract theory posts.")
        with patch.object(Writer, "learn", return_value=learned) as learn:
            reply = self.client.post(self.path + "/insights/learn")
        self.assertEqual(reply.status_code, 200, reply.text)
        top, bottom = learn.call_args.args[1], learn.call_args.args[2]
        self.assertEqual(top[0]["topic"], "Topic 1")
        self.assertEqual(bottom[-1]["topic"], "Topic 0")
        notices = [n["message"] for n in self.client.get(self.path).json()["notifications"]]
        self.assertTrue(any(n.startswith("Top post: “Topic 1”") for n in notices))
        with core.db() as conn:
            self.assertIn("concrete project", growth.active_guidance(conn, self.bid))
        manual = self.client.put(self.path + "/insights/guidance", json={"guidance": "- Keep it short."})
        self.assertEqual(manual.status_code, 200)
        restored = self.client.post(f"{self.path}/insights/versions/{reply.json()['id']}/restore")
        self.assertEqual(restored.json()["source"], "undo")
        with core.db() as conn:
            self.assertIn("concrete project", growth.active_guidance(conn, self.bid))
            self.assertEqual(conn.execute("SELECT count(*) FROM prompt_versions WHERE business_id=%s AND active",
                                          (self.bid,)).fetchone()["count"], 1)

    def test_guidance_reaches_generation_prompts(self):
        seen = []
        writer = Writer(None)
        writer.structured = lambda schema, task: seen.append(task)
        writer.draft({"name": "ABC"}, {"topic": "x"}, "linkedin", guidance="- Lead with a project.")
        writer.strategy({"name": "ABC"}, [], 3, 7, guidance="- Lead with a project.")
        self.assertTrue(all("What has worked for this business so far" in task and "Lead with a project" in task for task in seen))
        seen.clear()
        writer.draft({"name": "ABC"}, {"topic": "x"}, "linkedin")
        self.assertNotIn("What has worked", seen[0])


def core_json(value):
    from psycopg.types.json import Jsonb
    return Jsonb(value)
