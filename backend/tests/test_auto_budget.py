"""Auto ad budget: Meta ads share one monthly budget that follows reach, weak ads are paused after a fair
test, and the best organic posts are suggested for boosting."""
import unittest
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from psycopg.types.json import Jsonb

from backend import ads, core, growth
from backend.ai import AdCopy, Writer
from backend.schemas import GrowthSettings
from backend.tests import test_growth

ZONE = "Asia/Kolkata"


def member(cid, spend, reach, status="active", days=5):
    return {"id": cid, "status": status, "spend": Decimal(spend), "metrics": {"reach": reach},
            "launched_at": core.utcnow() - timedelta(days=days), "start_at": core.utcnow() - timedelta(days=days)}


class WeakAdRules(unittest.TestCase):
    cfg = GrowthSettings(ads_test_spend=400, ads_test_days=3, ads_pause_ratio=.5)

    def test_pauses_only_after_a_fair_test_and_against_the_best(self):
        strong, weak = member(1, 1000, 150_000), member(2, 500, 20_000)
        self.assertEqual([row["id"] for row, *_ in growth.weak_ads([strong, weak], self.cfg)], [2])
        # Not enough spend yet: no judgement.
        self.assertEqual(growth.weak_ads([strong, member(2, 300, 1_000)], self.cfg), [])
        # Too new: no judgement.
        self.assertEqual(growth.weak_ads([strong, member(2, 500, 1_000, days=1)], self.cfg), [])
        # Within half of the best: kept.
        self.assertEqual(growth.weak_ads([strong, member(2, 500, 40_000)], self.cfg), [])

    def test_never_pauses_the_last_live_ad(self):
        finished_best = member(1, 1000, 150_000, status="completed")
        only_live = member(2, 500, 10_000)
        self.assertEqual(growth.weak_ads([finished_best, only_live], self.cfg), [])
        rows = [finished_best, member(2, 500, 10_000), member(3, 500, 5_000)]
        self.assertEqual([row["id"] for row, *_ in growth.weak_ads(rows, self.cfg)], [3])


class AutoBudgetTests(test_growth.GrowthTests):
    def auto_ad(self, account, topic, external):
        post = self.published(topic=topic, external=external)
        made = self.client.post(self.path + "/ads/campaigns", json={"post_id": post["id"], "ad_account_id": account["id"]})
        self.assertEqual(made.status_code, 201, made.text)
        return made.json()

    def approve_all(self):
        copy = AdCopy(primary_text="Practise Python every day with us.", headline="Python practice", description="Join now")
        with patch.object(Writer, "ad_copy", return_value=copy):
            while growth.write_ad_copy(self.bid):
                pass
        for campaign in self.client.get(self.path + "/ads").json()["campaigns"]:
            if campaign["status"] == "awaiting_approval":
                reply = self.client.post(f"{self.path}/ads/campaigns/{campaign['id']}/approve", json={"revision": campaign["revision"]})
                self.assertEqual(reply.status_code, 200, reply.text)
        while growth.launch_ads(self.bid):
            pass

    def test_auto_ads_share_a_budget_that_follows_reach(self):
        with patch.dict("os.environ", {"SANDBOX_MODE": "true"}):
            account = self.client.post(self.path + "/ads/sandbox/meta_ads").json()
        self.settings(ads_monthly_cap=6000, ads_auto_budget=True, ads_test_spend=50)
        first = self.auto_ad(account, "Python basics", "page-1_a")
        second = self.auto_ad(account, "Data science", "page-1_b")
        self.assertTrue(first["auto"])
        self.assertEqual(first["objective"], "reach")
        self.assertEqual(Decimal(str(first["daily_budget"])), 0)
        self.approve_all()
        with core.db() as conn:
            live = conn.execute("SELECT * FROM ad_campaigns WHERE business_id=%s ORDER BY id", (self.bid,)).fetchall()
            pool = conn.execute("SELECT * FROM ad_pools WHERE business_id=%s", (self.bid,)).fetchone()
        self.assertEqual([row["status"] for row in live], ["active", "active"])
        self.assertEqual({row["pool_id"] for row in live}, {pool["id"]})
        self.assertEqual(pool["status"], "active")
        self.assertTrue(pool["external"]["campaign_id"].startswith("sandbox-pool-"))

        # The shared campaign starts with the whole month's allowance; the first rebalance has nothing to change.
        self.assertEqual(Decimal(pool["budget"]), Decimal("6000.00"))
        self.assertFalse(growth.rebalance_pools(self.bid, GrowthSettings(ads_monthly_cap=6000, ads_test_spend=50), ZONE))

        # Four simulated days in which one ad reaches far more people per rupee. (Start dates stay inside
        # this month so the monthly figures count them whatever day the test runs.)
        with core.db() as conn:
            conn.execute("""UPDATE ad_campaigns SET launched_at=now()-interval '4 days',synced_at=now()-interval '4 days',
                            start_at=GREATEST(now()-interval '4 days',
                              date_trunc('month', now() AT TIME ZONE 'Asia/Kolkata') AT TIME ZONE 'Asia/Kolkata' + interval '1 minute'),
                            end_at=now()+interval '10 days' WHERE business_id=%s""", (self.bid,))
            conn.execute("UPDATE ad_pools SET synced_at=now()-interval '4 days' WHERE id=%s", (pool["id"],))
        quality = {first["id"]: 200, second["id"]: 60}
        cfg = GrowthSettings(ads_monthly_cap=6000, ads_test_spend=50)
        with patch.object(ads, "ad_quality", side_effect=lambda cid: quality[cid]):
            growth.sync_ads(self.bid, cfg, ZONE)
        with core.db() as conn:
            strong, weak = conn.execute("SELECT * FROM ad_campaigns WHERE business_id=%s ORDER BY id", (self.bid,)).fetchall()
            pool = conn.execute("SELECT * FROM ad_pools WHERE id=%s", (pool["id"],)).fetchone()
        self.assertGreater(Decimal(strong["spend"]), Decimal(weak["spend"]) * 5)
        self.assertLessEqual(Decimal(pool["spend"]), Decimal(pool["budget"]))
        self.assertEqual(Decimal(pool["spend"]), Decimal(strong["spend"]) + Decimal(weak["spend"]))

        # The weak ad has had a fair test and reaches under half as many people per rupee: paused.
        with core.db() as conn:
            conn.execute("UPDATE ad_pools SET rebalanced_at=NULL WHERE id=%s", (pool["id"],))
        self.assertTrue(growth.rebalance_pools(self.bid, cfg, ZONE))
        ads_now = {row["id"]: row for row in self.client.get(self.path + "/ads").json()["campaigns"]}
        self.assertEqual(ads_now[first["id"]]["status"], "active")
        self.assertEqual(ads_now[second["id"]]["status"], "paused")
        self.assertIn("Paused: reached", ads_now[second["id"]]["error"])
        changes = self.client.get(self.path + "/ads").json()["budget_changes"]
        self.assertEqual({change["kind"] for change in changes}, {"budget", "paused"})

        # A lower cap shrinks the shared budget, but never below what it has spent.
        with core.db() as conn:
            conn.execute("UPDATE ad_pools SET rebalanced_at=NULL WHERE id=%s", (pool["id"],))
        growth.rebalance_pools(self.bid, GrowthSettings(ads_monthly_cap=1000, ads_test_spend=50), ZONE)
        with core.db() as conn:
            lowered = conn.execute("SELECT * FROM ad_pools WHERE id=%s", (pool["id"],)).fetchone()
        self.assertLess(Decimal(lowered["budget"]), Decimal("6000"))
        self.assertGreaterEqual(Decimal(lowered["budget"]), Decimal(lowered["spend"]))

        # Reaching the cap pauses the shared campaign and its ads; resuming an ad restarts it.
        growth.sync_ads(self.bid, GrowthSettings(ads_monthly_cap=float(pool["spend"])), ZONE)
        with core.db() as conn:
            self.assertEqual(conn.execute("SELECT status FROM ad_pools WHERE id=%s", (pool["id"],)).fetchone()["status"], "paused")
        self.settings(ads_monthly_cap=6000)
        campaign = self.client.get(f"{self.path}/ads").json()["campaigns"]
        target = next(c for c in campaign if c["id"] == first["id"])
        self.assertEqual(target["status"], "paused")
        reply = self.client.post(f"{self.path}/ads/campaigns/{first['id']}/resume", json={"revision": target["revision"]})
        self.assertEqual(reply.status_code, 200, reply.text)
        with core.db() as conn:
            self.assertEqual(conn.execute("SELECT status FROM ad_pools WHERE id=%s", (pool["id"],)).fetchone()["status"], "active")

    def test_fixed_budgets_still_need_a_daily_amount(self):
        with patch.dict("os.environ", {"SANDBOX_MODE": "true"}):
            account = self.client.post(self.path + "/ads/sandbox/google_ads").json()
        self.settings(ads_monthly_cap=6000, ads_auto_budget=True)
        post = self.published(external="page-1_c")
        reply = self.client.post(self.path + "/ads/campaigns", json={"post_id": post["id"], "ad_account_id": account["id"]})
        self.assertEqual(reply.status_code, 422)
        reply = self.client.post(self.path + "/ads/campaigns", json={"post_id": post["id"], "ad_account_id": account["id"],
                                                                     "daily_budget": 200, "days": 5})
        self.assertEqual(reply.status_code, 201, reply.text)
        self.assertFalse(reply.json()["auto"])

    def test_suggests_the_best_organic_posts_by_reach(self):
        with patch.dict("os.environ", {"SANDBOX_MODE": "true"}):
            self.client.post(self.path + "/ads/sandbox/meta_ads")
        posts = {}
        with core.db() as conn:
            for topic, reach in (("Usual one", 100), ("Usual two", 120), ("Usual three", 110), ("Big hit", 500),
                                 ("Already boosted", 900)):
                post = conn.execute(
                    """INSERT INTO posts(business_id,platform,topic,category,caption,status,external_id,published_at,media_ids)
                       VALUES (%s,'instagram',%s,'Educational','Caption','published',%s,now()-interval '5 days','{999}')
                       RETURNING *""", (self.bid, topic, topic)).fetchone()
                conn.execute("INSERT INTO metrics(business_id,post_id,values) VALUES (%s,%s,%s)",
                             (self.bid, post["id"], Jsonb({"reach": reach})))
                posts[topic] = post
            account = conn.execute("SELECT id FROM ad_accounts WHERE business_id=%s", (self.bid,)).fetchone()
            conn.execute("""INSERT INTO ad_campaigns(business_id,post_id,ad_account_id,provider,name,daily_budget,total_budget,
                              currency,start_at,end_at,status) VALUES (%s,%s,%s,'meta_ads','x',100,100,'INR',now(),
                              now()+interval '1 day','completed')""", (self.bid, posts["Already boosted"]["id"], account["id"]))
        cfg = GrowthSettings(ads_monthly_cap=5000, ads_auto_budget=True)
        self.assertTrue(growth.suggest_boosts(self.bid, cfg, ZONE))
        drafts = [c for c in self.client.get(self.path + "/ads").json()["campaigns"] if c["source"] == "suggested"]
        self.assertEqual([d["post_id"] for d in drafts], [posts["Big hit"]["id"]])
        self.assertTrue(drafts[0]["auto"])
        self.assertEqual(drafts[0]["status"], "generating")
        self.assertIn("4.3× your usual post (115)", drafts[0]["note"])
        # Nothing new to suggest: no duplicates.
        self.assertFalse(growth.suggest_boosts(self.bid, cfg, ZONE))

    def test_meta_shared_campaign_calls(self):
        calls = []

        def fake(method, url, **kwargs):
            calls.append((url.rsplit("/", 1)[-1], kwargs.get("data", {})))
            return {"id": f"id{len(calls)}"}

        account = {"external_id": "act_1", "provider": "meta_ads", "sandbox": False, "token": None}
        pool = {"id": 3, "month": core.utcnow().date().replace(day=1), "currency": "INR", "external": {}}
        end = core.utcnow() + timedelta(days=9)
        with patch.object(ads, "request", side_effect=fake), patch.object(ads, "access_token", return_value="t"):
            created = ads.pool_create(pool, account, Decimal("4500"), end)
            self.assertEqual(calls[0][0], "campaigns")
            self.assertEqual(calls[0][1]["status"], "PAUSED")
            self.assertEqual(calls[0][1]["objective"], "OUTCOME_AWARENESS")
            self.assertEqual(calls[0][1]["lifetime_budget"], "450000")
            pool["external"] = created
            calls.clear()
            campaign = {"id": 9, "name": "Python", "start_at": core.utcnow(), "end_at": end, "copy": {},
                        "audience": {"countries": ["IN"], "age_min": 18, "age_max": 45}}
            post = {"platform": "facebook", "status": "published", "external_id": "page_123"}
            ads.pool_add(pool, campaign, account, post, None, "page")
        # Ad set first (paused, reach, no budget of its own), the post boosted as it is, switched on last.
        self.assertEqual([c[0] for c in calls], ["adsets", "adcreatives", "ads", "id1"])
        adset = calls[0][1]
        self.assertEqual((adset["status"], adset["optimization_goal"], adset["campaign_id"]), ("PAUSED", "REACH", "id1"))
        self.assertNotIn("lifetime_budget", adset)
        self.assertNotIn("daily_budget", adset)
        self.assertEqual(calls[1][1]["object_story_id"], "page_123")
        self.assertEqual(calls[-1][1], {"status": "ACTIVE"})


# Keep unittest from re-running the inherited GrowthTests through this module.
for name in [n for n in dir(test_growth.GrowthTests) if n.startswith("test_")]:
    if name not in AutoBudgetTests.__dict__:
        setattr(AutoBudgetTests, name, None)
del test_growth
