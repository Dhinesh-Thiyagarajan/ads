import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image

from backend import core, creative as design, growth, media, workers
from backend.ai import CommentBatch, CommentResult, Copy, Idea, Insight, Learnings, Strategy, Writer
from backend.app import app
from backend.tests import test_platform as base
from backend.tests import test_growth

MANAGED = {"ALLOW_REGISTRATION": "false"}


class AdminTests(unittest.TestCase):
    setUpClass = classmethod(base.DatabaseTests.setUpClass.__func__)
    tearDownClass = classmethod(base.DatabaseTests.tearDownClass.__func__)
    setUp = base.DatabaseTests.setUp
    published = test_growth.GrowthTests.published

    def client_for(self):
        return TestClient(app, base_url=core.ORIGIN, headers={"Origin": core.ORIGIN, "X-Postroom": "1"})

    def admin(self):
        """A second signed-in user who is a platform admin."""
        admin = self.client_for()
        email = f"admin-{uuid4().hex}@example.test"
        admin.post("/api/auth/register", json={"name": "Manager", "email": email, "password": base.PASS}).raise_for_status()
        with core.db() as conn:
            conn.execute("UPDATE users SET is_admin=true WHERE email=%s", (email,))
        return admin

    def onboard(self, admin, pack="basic"):
        """Admin creates a client; the owner opens the invite link and sets a password."""
        email = f"owner-{uuid4().hex}@example.test"
        made = admin.post("/api/admin/clients", json={"company": "Vidya Academy", "owner_name": "Meena",
                                                      "owner_email": email, "pack": pack})
        self.assertEqual(made.status_code, 201, made.text)
        token = made.json()["link"]["url"].split("#setup=")[1]
        owner = self.client_for()
        self.assertEqual(owner.post("/api/auth/link", json={"token": token}).json()["email"], email)
        set_up = owner.post("/api/auth/setup", json={"token": token, "password": base.PASS})
        self.assertEqual(set_up.status_code, 200, set_up.text)
        return made.json()["client"], owner, token, email

    def test_managed_mode_is_invite_only_and_admin_runs_clients(self):
        admin = self.admin()
        with patch.dict(os.environ, MANAGED):
            stranger = self.client_for()
            self.assertEqual(stranger.post("/api/auth/register", json={"name": "X", "email": "x@example.test",
                                                                      "password": base.PASS}).status_code, 403)
            # Ordinary users can't add companies or open the console.
            self.assertEqual(self.client.post("/api/businesses?frequency=off", json=base.PROFILE).status_code, 403)
            self.assertEqual(self.client.get("/api/admin/clients").status_code, 403)
            client, owner, token, email = self.onboard(admin)
            # The link works once, and the new password signs in.
            self.assertEqual(owner.post("/api/auth/setup", json={"token": token, "password": base.PASS}).status_code, 404)
            fresh = self.client_for()
            self.assertEqual(fresh.post("/api/auth/login", json={"email": email, "password": base.PASS}).status_code, 200)
            mine = owner.get("/api/me").json()
            self.assertEqual([(b["id"], b["pack"], b["role"]) for b in mine["businesses"]], [(client["id"], "basic", "owner")])
            self.assertFalse(mine["user"]["is_admin"])
            # The admin sees every client and can open any workspace.
            ids = {c["id"] for c in admin.get("/api/admin/clients").json()["clients"]}
            self.assertTrue({client["id"], self.bid} <= ids)
            self.assertEqual(admin.get(f"/api/businesses/{self.bid}").status_code, 200)
            path = f"/api/businesses/{client['id']}"
            # Basic pack: comments yes; ads, analytics and insights no.
            self.assertEqual(owner.get(path + "/comments").status_code, 200)
            for section in ("/ads", "/analytics", "/insights"):
                self.assertEqual(owner.get(path + section).status_code, 403, section)
            # AI settings belong to the admin.
            seen = owner.get(path).json()["ai"]
            self.assertEqual((set(seen["settings"]), seen["editable"]), ({"frequency", "custom_days", "run_hour", "batch_size"}, False))
            settings = admin.get(path).json()["ai"]["settings"]
            self.assertIn("model", settings)
            self.assertEqual(owner.put(path + "/ai", json=settings).status_code, 403)
            self.assertEqual(owner.post(path + "/ai/health", json=settings).status_code, 403)
            self.assertEqual(admin.put(path + "/ai", json=settings).status_code, 200)
            # Upgrading unlocks the sections; pausing locks the client out but not the admin.
            self.assertEqual(admin.put(f"/api/admin/clients/{client['id']}", json={"pack": "max"}).json()["pack"], "max")
            self.assertEqual(owner.get(path + "/insights").status_code, 200)
            admin.put(f"/api/admin/clients/{client['id']}", json={"status": "suspended"}).raise_for_status()
            self.assertEqual(owner.get(path).status_code, 403)
            self.assertEqual(admin.get(path).status_code, 200)
            # A fresh link for an active user is a password reset; it signs out their other sessions.
            uid = admin.get("/api/admin/clients").json()["clients"]
            uid = next(c for c in uid if c["id"] == client["id"])["members"][0]["id"]
            link = admin.post(f"/api/admin/clients/{client['id']}/members/{uid}/link").json()
            self.assertEqual(link["purpose"], "reset")
            fresh.post("/api/auth/setup", json={"token": link["url"].split("#setup=")[1],
                                                "password": "another-long-passphrase"}).raise_for_status()
            self.assertEqual(owner.get("/api/me").status_code, 401)
        with core.db() as conn:
            actions = {r["action"] for r in conn.execute("SELECT action FROM audit WHERE business_id=%s",
                                                          (client["id"],)).fetchall()}
        self.assertTrue({"client.created", "client.updated", "client.link_created"} <= actions)

    def test_admin_invites_a_teammate_who_sets_a_password(self):
        admin = self.admin()
        with patch.dict(os.environ, MANAGED):
            client, owner, _, _ = self.onboard(admin, "max")
            path = f"/api/businesses/{client['id']}"
            self.assertEqual(owner.post(path + "/members", json={"email": "mate@example.test"}).status_code, 403)
            reply = admin.post(path + "/members", json={"email": "Teammate@Example.test", "name": "Tara"})
            self.assertEqual(reply.status_code, 200, reply.text)
            token = reply.json()["link"]["url"].split("#setup=")[1]
            mate = self.client_for()
            mate.post("/api/auth/setup", json={"token": token, "password": base.PASS}).raise_for_status()
            me = mate.get("/api/me").json()
            self.assertEqual((me["user"]["email"], me["businesses"][0]["role"]), ("teammate@example.test", "editor"))
            self.assertIsNone(admin.post(path + "/members", json={"email": "teammate@example.test"}).json()["link"])
            self.assertEqual(owner.delete(f"{path}/members/{me['user']['id']}").status_code, 403)
            self.assertEqual(admin.delete(f"{path}/members/{me['user']['id']}").status_code, 200)

    def test_clients_cannot_change_what_the_admin_controls(self):
        admin = self.admin()
        with patch.dict(os.environ, MANAGED, SUPPORT_NAME="Asha", SUPPORT_PHONE="+91 90000 00000"):
            client, owner, _, _ = self.onboard(admin, "max")
            path = f"/api/businesses/{client['id']}"
            self.assertEqual(owner.get("/api/me").json()["support"]["name"], "Asha")
            # Features, refinement and guidance are the admin's.
            self.assertEqual(owner.put(path + "/sections", json={"hidden": ["ads"]}).status_code, 403)
            self.assertEqual(admin.put(path + "/sections", json={"hidden": ["ads"]}).status_code, 200)
            self.assertEqual(owner.put(path + "/insights/guidance", json={"guidance": "- Post memes."}).status_code, 403)
            self.assertEqual(owner.post(path + "/insights/learn").status_code, 403)
            # Notifications are theirs; the timezone is not.
            owner.put(path + "/settings", json={"timezone": "Europe/London", "notifications": False}).raise_for_status()
            row = admin.get(path).json()["business"]
            self.assertEqual((row["timezone"], row["notifications"]), ("Asia/Kolkata", False))

    def test_refinement_timing_is_set_by_the_admin(self):
        admin = self.admin()
        with patch.dict(os.environ, MANAGED):
            client, owner, _, _ = self.onboard(admin, "max")
            path = f"/api/businesses/{client['id']}/growth"
            settings = owner.get(path).json()["settings"]
            # Clients set their ad budgets; replies and refinement stay as the admin set them.
            owner.put(path, json=settings | {"learning_every_posts": 3, "auto_reply": False, "ads_monthly_cap": 4000}).raise_for_status()
            saved = owner.get(path).json()["settings"]
            self.assertEqual((saved["learning_every_posts"], saved["auto_reply"], saved["ads_monthly_cap"]), (10, True, 4000))
            admin.put(path, json=saved | {"auto_reply": False}).raise_for_status()
            admin.put(f"/api/admin/clients/{client['id']}", json={"learning_every_posts": 5}).raise_for_status()
            saved = owner.get(path).json()["settings"]
            self.assertEqual((saved["learning_every_posts"], saved["auto_reply"]), (5, False))

    def test_old_settings_still_load(self):
        self.assertEqual(growth.growth_settings({"learning_days": 7, "auto_reply": False}).learning_every_posts, 10)

    def test_hidden_sections_and_pack_silence_their_alerts(self):
        self.assertEqual(self.client.put(self.path + "/sections", json={"hidden": ["comments", "comments"]}).status_code, 200)
        with core.db() as conn:
            core.notify(conn, self.bid, "comment", "hidden section")
            core.notify(conn, self.bid, "lead", "lead always")
            core.notify(conn, self.bid, "ad_ready", "max pack ad")
            conn.execute("UPDATE businesses SET pack='basic',hidden_sections='{}' WHERE id=%s", (self.bid,))
            core.notify(conn, self.bid, "ad_ready", "basic pack ad")
            core.notify(conn, self.bid, "comment", "basic pack comment")
            core.notify(conn, self.bid, "drafts_ready", "always")
            sent = [r["message"] for r in conn.execute("SELECT message FROM notifications WHERE business_id=%s",
                                                       (self.bid,)).fetchall()]
        self.assertEqual(sorted(sent), ["always", "basic pack comment", "lead always", "max pack ad"])
        self.assertEqual(self.client.put(self.path + "/sections", json={"hidden": ["calendar"]}).status_code, 422)

    def test_every_held_comment_alerts_the_owner(self):
        post = self.published()
        with core.db() as conn:
            for n, text in enumerate(["What are the fees?", "Which board do you follow?", "Nice!"]):
                conn.execute("""INSERT INTO comments(business_id,post_id,platform,external_id,author,message)
                                VALUES (%s,%s,'facebook',%s,'Karthik',%s)""", (self.bid, post["id"], f"c{n}", text))
        analysis = CommentBatch(results=[
            CommentResult(index=0, category="pricing", sentiment="neutral", confidence=.9, answerable=False,
                          summary="Fees", reply="Please call us."),
            CommentResult(index=1, category="doubt", sentiment="neutral", confidence=.9, answerable=False,
                          summary="Board", reply="Please call us."),
            CommentResult(index=2, category="praise", sentiment="positive", confidence=.95, answerable=True,
                          summary="Thanks", reply="Thank you!")])
        with patch.object(Writer, "analyze_comments", return_value=analysis):
            growth.analyze_comments(self.bid, growth.GrowthSettings())
        notices = [n["message"] for n in self.client.get(self.path).json()["notifications"]]
        self.assertTrue(any(n.startswith("Fee question from Karthik") for n in notices))
        self.assertTrue(any("Which board" in n and "waiting for a reply" in n for n in notices))
        self.assertFalse(any("Nice!" in n for n in notices))  # auto-answered, nothing to do

    def test_refinement_waits_for_enough_settled_posts(self):
        learned = Learnings(summary="Hands-on project posts win.", insights=[Insight(finding="Projects win", evidence="Topic 1")],
                            guidance="- Lead with a concrete project.")
        for n in range(9):
            self.published(topic=f"Topic {n}", external=f"p_{n}", likes=n + 1, category="Educational" if n < 6 else "Tips")
        self.published(topic="Brand new", external="p_new", likes=50, days_ago=1)  # too new to judge

        def tick():
            with core.db() as conn:
                state = conn.execute("SELECT g.*,b.timezone,b.status FROM growth_state g JOIN businesses b "
                                     "ON b.id=g.business_id WHERE g.business_id=%s", (self.bid,)).fetchone()
            with (patch.object(Writer, "learn", return_value=learned) as learn, patch.object(growth, "sync_metrics"),
                  patch.object(growth, "sync_comments"), patch.object(growth, "sync_ads")):
                growth.business_tick(state)
            return learn

        self.assertFalse(tick().called)  # 9 settled posts, the fresh one doesn't count
        self.published(topic="Topic 9", external="p_9", likes=3, category="Tips")
        learn = tick()
        self.assertTrue(learn.called)
        ranked, types = learn.call_args.args[1] + learn.call_args.args[2], learn.call_args.args[4]
        self.assertNotIn("Brand new", [item["topic"] for item in ranked])
        self.assertEqual({t["category"]: (t["posts"], t["enough_evidence"]) for t in types},
                         {"Educational": (6, True), "Tips": (4, False)})
        self.assertIn("never tell the writer to stop a type entirely", self.prompt_of_learn(types))
        with core.db() as conn:
            self.assertEqual(conn.execute("SELECT learned_posts FROM growth_state WHERE business_id=%s",
                                          (self.bid,)).fetchone()["learned_posts"], 10)
            conn.execute("UPDATE growth_state SET learned_at=now()-interval '2 hours' WHERE business_id=%s", (self.bid,))
        self.assertFalse(tick().called)  # the next one waits for 10 more settled posts

    def prompt_of_learn(self, types):
        seen = []
        writer = Writer(None)
        writer.structured = lambda schema, task: seen.append(task)
        writer.learn({"name": "ABC"}, [], [], "", types)
        return seen[0]

    def test_about_one_post_in_five_is_an_experiment(self):
        self.assertEqual([workers.experiment_count(n, "- guide") for n in (1, 3, 5, 10, 14)], [0, 1, 1, 2, 3])
        self.assertEqual(workers.experiment_count(10, ""), 0)
        with core.db() as conn:
            growth.activate(conn, self.bid, "- Lead with a project.", "manual", self.uid, "test")
            conn.execute("INSERT INTO generation_jobs(business_id,mode,source,count,days) VALUES (%s,'plan','manual',5,7)", (self.bid,))
        ideas = [Idea(topic=f"Python topic number {n} {word}", category="Educational", angle="A practical angle")
                 for n, word in enumerate(["loops", "classes", "testing", "pandas", "flask"])]
        strategy = Strategy(objective="Increase enquiries", positioning="Practical", pillars=["Tips", "Projects"], ideas=ideas)
        copy = Copy(caption="Create a Python study routine and practice small programs.", hashtags=["Python"],
                    headline="Build your Python habit", image_prompt="Student at a desk", call_to_action="Explore")
        with (patch.object(Writer, "strategy", return_value=strategy) as plan, patch.object(Writer, "draft", return_value=copy) as draft,
              patch.object(design, "generate_art", return_value=Image.new("RGB", (512, 384), "#d1bf9e")),
              patch.object(media.ComfyUI, "release")):
            self.assertTrue(workers.run_until_idle())
        self.assertEqual(plan.call_args.kwargs["experiments"], 1)
        guided = [call.kwargs["guidance"] for call in draft.call_args_list]
        self.assertEqual(guided.count(""), 1)
        with core.db() as conn:
            marked = conn.execute("""SELECT topic FROM posts WHERE business_id=%s AND (creative->>'experiment')::boolean""",
                                  (self.bid,)).fetchall()
        self.assertEqual([row["topic"] for row in marked], [ideas[-1].topic])

    def test_paused_clients_get_no_generation(self):
        with core.db() as conn:
            conn.execute("UPDATE businesses SET status='suspended' WHERE id=%s", (self.bid,))
            conn.execute("INSERT INTO generation_jobs(business_id,mode,source,count,days) VALUES (%s,'plan','manual',1,7)", (self.bid,))
        self.assertFalse(workers.generate_once())

    def test_demo_logins_only_on_this_computer(self):
        import json, tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump([{"label": "Admin", "email": "a@example.test", "password": "secret"}], f)
        local = TestClient(app, base_url="http://127.0.0.1:4173", client=("127.0.0.1", 5000))
        with patch.dict(os.environ, {"DEMO_LOGINS_FILE": f.name}):
            self.assertEqual(local.get("/api/demo-logins").json()[0]["email"], "a@example.test")
            # Through a tunnel the address in the browser is the public name, even though the caller is local.
            self.assertEqual(local.get("/api/demo-logins", headers={"host": "client.example.com"}).json(), [])
            remote = TestClient(app, base_url="http://127.0.0.1:4173", client=("203.0.113.9", 5000))
            self.assertEqual(remote.get("/api/demo-logins").json(), [])
        self.assertEqual(local.get("/api/demo-logins").json(), [])  # off unless configured
        os.unlink(f.name)
