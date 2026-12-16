"""Approval links, bulk and calendar actions, carousels, DMs, Google Business, media library, reports
and the engineering foundations (2FA, request ids, fair queue, cancel, webhooks, expiry warnings)."""

import hashlib
import hmac
import io
import json
import os
import shutil
import unittest
from datetime import timedelta
from unittest.mock import patch

import httpx
from PIL import Image

from backend import core, creative as design, growth, media, quality, social, totp, whatsapp, workers
from backend.ai import Carousel, CommentBatch, CommentResult, Copy, Idea, Slide, Strategy, Writer
from backend.tests import test_growth
from backend.tests import test_platform as base

COPY = Copy(caption="Create a Python study routine and practice small programs.", hashtags=["Python"],
            headline="Build your Python habit", image_prompt="Editorial photograph of student working at a desk",
            call_to_action="Explore the courses")
ART = Image.new("RGB", (512, 384), "#d1bf9e")


def jpeg(color="#336699", size=(800, 1000)):
    data = io.BytesIO()
    Image.new("RGB", size, color).save(data, format="JPEG")
    return data.getvalue()


class FeatureTests(unittest.TestCase):
    setUpClass = classmethod(base.DatabaseTests.setUpClass.__func__)
    tearDownClass = classmethod(base.DatabaseTests.tearDownClass.__func__)
    draft = base.DatabaseTests.draft
    account = base.DatabaseTests.account
    facebook_account = test_growth.GrowthTests.facebook_account
    published = test_growth.GrowthTests.published

    def setUp(self):
        base.DatabaseTests.setUp(self)
        # Jobs left by earlier tests would otherwise take their fair turn first.
        with core.db() as conn:
            conn.execute("UPDATE generation_jobs SET state='cancelled' WHERE state IN ('queued','running')")

    def waiting(self, count=2, platform="linkedin"):
        """Drafts waiting for approval, as (id, revision)."""
        with core.db() as conn:
            return [conn.execute(
                """INSERT INTO posts(business_id,platform,topic,category,caption,hashtags,scheduled_at)
                   VALUES (%s,%s,%s,'Educational','Build a Python practice habit.',ARRAY['#Python'],now()+interval '2 days')
                   RETURNING id,revision""", (self.bid, platform, f"Python practice {index}")).fetchone()
                    for index in range(count)]

    def plan(self, **settings):
        with core.db() as conn:
            if settings:
                conn.execute("UPDATE ai_configs SET settings=settings||%s::jsonb WHERE business_id=%s",
                             (json.dumps(settings), self.bid))
            conn.execute("INSERT INTO generation_jobs(business_id,mode,count) VALUES (%s,'plan',1)", (self.bid,))

    # ---------- foundations ----------

    def test_totp_matches_the_standard_and_guards_sign_in(self):
        # RFC 6238 test vector: secret "12345678901234567890" at 59 seconds.
        secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        self.assertEqual(totp.code_at(secret, 1), "287082")
        self.assertEqual(totp.verify(secret, "287082", now=59), 1)
        self.assertIsNone(totp.verify(secret, "287082", last_step=1, now=59))  # no replay
        email = self.client.get("/api/me").json()["user"]["email"]
        setup = self.client.post("/api/auth/2fa/setup").json()
        self.assertTrue(setup["uri"].startswith("otpauth://totp/"))
        self.assertEqual(self.client.post("/api/auth/2fa/enable", json={"code": "000000"}).status_code, 422)
        code = totp.code_at(setup["secret"], int(__import__("time").time() // 30))
        self.assertEqual(self.client.post("/api/auth/2fa/enable", json={"code": code}).status_code, 200)
        fresh = base.TestClient(base.app, base_url=core.ORIGIN, headers={"Origin": core.ORIGIN, "X-Postroom": "1"})
        asked = fresh.post("/api/auth/login", json={"email": email, "password": base.PASS})
        self.assertEqual((asked.status_code, asked.json()["needs_code"]), (401, True))
        # The code just used to turn it on can't be used again.
        self.assertEqual(fresh.post("/api/auth/login", json={"email": email, "password": base.PASS, "code": code}).status_code, 401)
        later = totp.code_at(setup["secret"], int(__import__("time").time() // 30) + 1)
        self.assertEqual(fresh.post("/api/auth/login", json={"email": email, "password": base.PASS, "code": later}).status_code, 200)
        self.assertTrue(fresh.get("/api/me").json()["user"]["totp_enabled"])

    def test_responses_carry_request_ids_and_security_headers(self):
        reply = self.client.get("/api/health", headers={"X-Request-ID": "trace-12345678"})
        self.assertEqual(reply.headers["x-request-id"], "trace-12345678")
        self.assertIn("frame-ancestors 'none'", reply.headers["content-security-policy"])
        self.assertIn("camera=()", reply.headers["permissions-policy"])
        self.assertEqual(len(self.client.get("/api/health", headers={"X-Request-ID": "bad id!"}).headers["x-request-id"]), 16)

    def test_posts_load_page_by_page(self):
        self.waiting(5)
        first = self.client.get(self.path + "/posts?limit=2").json()
        second = self.client.get(self.path + f"/posts?limit=2&before={first['next']}").json()
        self.assertEqual(len(first["posts"]), 2)
        self.assertTrue(all(post["id"] < first["next"] + 1 for post in second["posts"]))
        self.assertFalse({p["id"] for p in first["posts"]} & {p["id"] for p in second["posts"]})

    def test_generation_queue_is_fair_cancellable_and_gives_up_on_crashes(self):
        other = self.client.post("/api/businesses?frequency=off", json=base.PROFILE).json()["id"]
        with core.db() as conn:
            # This client already had a turn; the other one hasn't.
            conn.execute("INSERT INTO generation_jobs(business_id,mode,state,started_at) VALUES (%s,'plan','done',now())", (self.bid,))
            mine = conn.execute("INSERT INTO generation_jobs(business_id,mode) VALUES (%s,'plan') RETURNING id", (self.bid,)).fetchone()["id"]
            theirs = conn.execute("INSERT INTO generation_jobs(business_id,mode,source) VALUES (%s,'plan','manual') RETURNING id", (other,)).fetchone()["id"]
        picked = []
        with patch.object(workers, "plan", side_effect=lambda job, *rest: picked.append(job["id"])), \
             patch.object(workers, "engine"), patch.object(media.ComfyUI, "release"):
            workers.generate_once()
        self.assertEqual(picked, [theirs])
        self.assertEqual(self.client.post(self.path + f"/jobs/{mine}/cancel").status_code, 200)
        self.assertEqual(self.client.post(self.path + f"/jobs/{mine}/cancel").status_code, 409)
        with core.db() as conn:
            crashed = conn.execute("""INSERT INTO generation_jobs(business_id,mode,state,attempts) VALUES (%s,'plan','running',3)
                                      RETURNING id""", (self.bid,)).fetchone()["id"]
        with patch.object(workers, "plan"), patch.object(workers, "engine"), patch.object(media.ComfyUI, "release"):
            workers.generate_once()
        with core.db() as conn:
            self.assertEqual(conn.execute("SELECT state FROM generation_jobs WHERE id=%s", (crashed,)).fetchone()["state"], "failed")

    def test_meta_webhooks_are_signed_and_trigger_a_sync(self):
        account = self.facebook_account()
        body = json.dumps({"object": "page", "entry": [{"id": account["external_id"], "changes": []}]}).encode()
        with patch.dict(os.environ, {"META_APP_SECRET": "app-secret", "META_WEBHOOK_VERIFY_TOKEN": "verify-me"}):
            check = self.client.get("/api/webhooks/meta?hub.mode=subscribe&hub.verify_token=verify-me&hub.challenge=42")
            self.assertEqual(check.text, "42")
            outside = base.TestClient(base.app, base_url=core.ORIGIN)  # Meta sends no Origin header
            self.assertEqual(outside.post("/api/webhooks/meta", content=body,
                                          headers={"X-Hub-Signature-256": "sha256=wrong"}).status_code, 403)
            signature = "sha256=" + hmac.new(b"app-secret", body, hashlib.sha256).hexdigest()
            self.assertEqual(outside.post("/api/webhooks/meta", content=body,
                                          headers={"X-Hub-Signature-256": signature}).status_code, 200)
        with core.db() as conn:
            self.assertIsNotNone(conn.execute("SELECT sync_requested_at FROM growth_state WHERE business_id=%s",
                                              (self.bid,)).fetchone()["sync_requested_at"])

    def test_owner_is_warned_before_a_connection_expires(self):
        with core.db() as conn:
            conn.execute("""INSERT INTO accounts(business_id,platform,external_id,label,token,expires_at)
                            VALUES (%s,'instagram','ig-1','vidya.academy',%s,now()+interval '3 days')""",
                         (self.bid, core.cipher().encrypt(b"t").decode()))
        self.assertTrue(growth.warn_expiring(self.bid))
        self.assertFalse(growth.warn_expiring(self.bid))  # once
        self.assertEqual(self.client.get(self.path).json()["notifications"][0]["kind"], "account_expiring")

    def test_encryption_keys_can_be_rotated(self):
        from cryptography.fernet import Fernet
        from backend import admin
        old_key = Fernet.generate_key().decode()
        with core.db() as conn:
            account = conn.execute("""INSERT INTO accounts(business_id,platform,external_id,label,token)
                                      VALUES (%s,'facebook','rot-1','Rotating',%s) RETURNING id""",
                                   (self.bid, Fernet(old_key.encode()).encrypt(b"page-token").decode())).fetchone()["id"]
        with patch.dict(os.environ, {"TOKEN_ENCRYPTION_OLD_KEYS": old_key}):
            self.assertGreaterEqual(admin.rotate_keys(), 1)
        with core.db() as conn:
            token = conn.execute("SELECT token FROM accounts WHERE id=%s", (account,)).fetchone()["token"]
        self.assertEqual(core.cipher().decrypt(token.encode()), b"page-token")  # the current key alone reads it now

    # ---------- AI quality ----------

    def test_quality_checks_flag_invented_facts(self):
        profile = dict(base.PROFILE, contact="+91 98765 43210", verified_claims="")
        found = quality.check(profile, "instagram", "Guaranteed results! Fees only ₹4,999. Call 91234 56789 or visit www.other.example",
                              ["#a"] * 31, {"headline": "Python"})
        text = " ".join(item["message"] for item in found)
        for expected in ("guaranteed", "₹4,999", "phone number", "other.example", "31 hashtags"):
            self.assertIn(expected, text)
        clean = quality.check(profile, "linkedin", "Join our Python course. Call +91 98765 43210.", ["#Python"], {})
        self.assertEqual(clean, [])

    # ---------- approvals ----------

    def test_reject_with_reason_and_regenerate_with_instructions_feed_refinement(self):
        (post,) = self.waiting(1)
        path = self.path + f"/posts/{post['id']}"
        self.client.post(path + "/reject", json={"revision": 1, "reason": "Too formal for parents"}).raise_for_status()
        self.client.put(path, json={"revision": 1, "topic": "Python practice", "caption": "Practice Python daily.",
                                    "hashtags": ["#Python"], "media_ids": []}).raise_for_status()
        queued = self.client.post(path + "/regenerate/caption", json={"revision": 2, "instructions": "Mention the weekend batch"})
        self.assertEqual(queued.status_code, 202, queued.text)
        with patch.object(Writer, "draft", return_value=COPY) as draft:
            self.assertTrue(workers.generate_once())
        self.assertEqual(draft.call_args.kwargs["instructions"], "Mention the weekend batch")
        self.assertEqual(draft.call_args.kwargs["previous"]["caption"], "Practice Python daily.")
        with core.db() as conn:
            said = {item["said"] for item in growth.owner_feedback(conn, self.bid)}
        self.assertEqual(said, {"Too formal for parents", "Mention the weekend batch"})

    def test_bulk_approve_skips_posts_that_changed(self):
        first, second = self.waiting(2)
        reply = self.client.post(self.path + "/posts/bulk", json={"decision": "approve", "posts": [
            {"id": first["id"], "revision": 1}, {"id": second["id"], "revision": 9}]}).json()
        self.assertEqual([item["id"] for item in reply["done"]], [first["id"]])
        self.assertEqual([item["id"] for item in reply["skipped"]], [second["id"]])

    def test_calendar_reschedule_keeps_approval(self):
        account = self.account()
        path = self.draft(account)
        self.client.post(path + "/approve", json={"revision": 1}).raise_for_status()
        when = (core.utcnow() + timedelta(days=3)).replace(microsecond=0)
        moved = self.client.post(path + "/reschedule", json={"revision": 1, "scheduled_at": when.isoformat()})
        self.assertEqual(moved.status_code, 200, moved.text)
        self.assertEqual((moved.json()["status"], moved.json()["revision"]), ("scheduled", 2))
        with core.db() as conn:
            job = conn.execute("SELECT * FROM publication_jobs WHERE post_id=%s", (int(path.rsplit("/", 1)[1]),)).fetchone()
        self.assertEqual((job["state"], job["revision"], job["run_at"]), ("queued", 2, when))
        too_soon = self.client.post(path + "/reschedule", json={"revision": 2, "scheduled_at": core.utcnow().isoformat()})
        self.assertEqual(too_soon.status_code, 422)

    # ---------- WhatsApp ----------

    def test_whatsapp_review_link_approves_without_sign_in(self):
        self.assertEqual(self.client.put(self.path + "/whatsapp", json={"whatsapp": "98765 43210", "whatsapp_alerts": True}).status_code, 200)
        self.assertEqual(self.client.get(self.path).json()["business"]["whatsapp"], "+919876543210")
        first, second = self.waiting(2)
        self.assertEqual(self.client.post(self.path + "/whatsapp/review").json()["sandbox"], True)
        with core.db() as conn:
            message = conn.execute("SELECT * FROM outbox WHERE business_id=%s", (self.bid,)).fetchone()
        token = message["body"].rsplit("#review=", 1)[1]
        self.assertTrue(whatsapp.send_once())
        with core.db() as conn:
            self.assertEqual(conn.execute("SELECT state FROM outbox WHERE id=%s", (message["id"],)).fetchone()["state"], "sandbox")
        visitor = base.TestClient(base.app, base_url=core.ORIGIN, headers={"Origin": core.ORIGIN, "X-Postroom": "1"})
        opened = visitor.post("/api/review/open", json={"token": token}).json()
        self.assertEqual({post["id"] for post in opened["posts"]}, {first["id"], second["id"]})
        approve = visitor.post("/api/review/decide", json={"token": token, "post_id": first["id"], "revision": 1, "decision": "approve"})
        self.assertEqual(approve.json()["status"], "approved")
        change = visitor.post("/api/review/decide", json={"token": token, "post_id": second["id"], "revision": 1,
                                                         "decision": "change", "reason": "Use a brighter photo"})
        self.assertEqual(change.json()["status"], "generating")
        (other,) = self.waiting(1)
        self.assertEqual(visitor.post("/api/review/decide", json={"token": token, "post_id": other["id"], "revision": 1,
                                                                  "decision": "approve"}).status_code, 404)
        self.assertEqual(visitor.post("/api/review/open", json={"token": "x" * 40}).status_code, 404)
        with core.db() as conn:
            channel = conn.execute("SELECT channel FROM approvals WHERE post_id=%s", (first["id"],)).fetchone()["channel"]
            conn.execute("UPDATE review_links SET expires_at=now()-interval '1 second'")
        self.assertEqual(channel, "link")
        self.assertEqual(visitor.post("/api/review/open", json={"token": token}).status_code, 404)

    def test_whatsapp_alerts_for_leads_and_retries(self):
        self.client.put(self.path + "/whatsapp", json={"whatsapp": "+919876543210", "whatsapp_alerts": True}).raise_for_status()
        with core.db() as conn:
            core.notify(conn, self.bid, "lead", "Registration enquiry from Asha")
            core.notify(conn, self.bid, "published", "Post #1 was published.")
            rows = conn.execute("SELECT body FROM outbox WHERE business_id=%s", (self.bid,)).fetchall()
        self.assertEqual([row["body"] for row in rows], ["Registration enquiry from Asha"])
        with patch.dict(os.environ, {"WHATSAPP_TOKEN": "t", "WHATSAPP_PHONE_ID": "1"}), \
             patch.object(whatsapp, "send", side_effect=httpx.ConnectError("offline")):
            self.assertTrue(whatsapp.send_once())
        with core.db() as conn:
            row = conn.execute("SELECT state,attempts,run_at>now() AS later FROM outbox WHERE business_id=%s", (self.bid,)).fetchone()
        self.assertEqual((row["state"], row["attempts"], row["later"]), ("queued", 1, True))

    # ---------- posters, carousels and the media library ----------

    def test_carousel_plans_render_a_cover_and_slides_at_platform_size(self):
        with core.db() as conn:
            conn.execute("UPDATE profiles SET details=jsonb_set(details,'{platforms}','[\"instagram\"]') WHERE business_id=%s", (self.bid,))
        self.plan(carousel_every=1)
        strategy = Strategy(objective="Increase enquiries", positioning="Practical education", pillars=["Tips", "Tutorials"],
                            ideas=[Idea(topic="Python practice", category="Educational", angle="Build a study habit")])
        carousel = Carousel(**COPY.model_dump(), slides=[Slide(headline="Code for 20 minutes", text="Small daily practice."),
                                                         Slide(headline="Review your mistakes")])
        with patch.object(Writer, "strategy", return_value=strategy), patch.object(Writer, "draft", return_value=carousel) as draft, \
             patch.object(design, "generate_art", return_value=ART) as art, patch.object(media.ComfyUI, "release"):
            self.assertTrue(workers.generate_once())
        self.assertTrue(draft.call_args.kwargs["carousel"])
        self.assertEqual(art.call_count, 1)  # one artwork shared by every slide
        post = self.client.get(self.path).json()["posts"][0]
        self.assertEqual(len(post["media_ids"]), 3)
        self.assertEqual(len(post["creative"]["slides"]), 2)
        for media_id in post["media_ids"]:
            picture = self.client.get(self.path + f"/media/{media_id}")
            self.assertEqual(Image.open(io.BytesIO(picture.content)).size, (1080, 1350))

    def test_library_photos_become_artwork_and_brand_kit_applies(self):
        upload = self.client.post(self.path + "/media/library", files={"file": ("classroom.jpg", jpeg(), "image/jpeg")})
        self.assertEqual(upload.status_code, 201, upload.text)
        listed = self.client.get(self.path + "/media?kind=library").json()["media"]
        self.assertEqual(listed[0]["label"], "classroom")
        kit = self.client.put(self.path + "/brand-kit", json={"font": "serif", "artwork": "library", "default_cta": "Call now",
                                                              "show_contact": False})
        self.assertEqual(kit.status_code, 200, kit.text)
        self.plan()
        strategy = Strategy(objective="Increase enquiries", positioning="Practical education", pillars=["Tips", "Tutorials"],
                            ideas=[Idea(topic="Python practice", category="Educational", angle="Build a study habit")])
        with patch.object(Writer, "strategy", return_value=strategy), patch.object(Writer, "draft", return_value=COPY), \
             patch.object(design, "generate_art", side_effect=AssertionError("no AI artwork")), \
             patch.object(design, "compose", wraps=design.compose) as compose, patch.object(media.ComfyUI, "release"):
            self.assertTrue(workers.generate_once())
        self.assertEqual(compose.call_args.kwargs["font"], "serif")
        self.assertEqual(compose.call_args.args[1]["call_to_action"], "Call now")
        post = self.client.get(self.path).json()["posts"][0]
        self.assertEqual(post["creative"]["artwork_id"], listed[0]["id"])
        # The photo can be put on a post directly too.
        path = self.path + f"/posts/{post['id']}"
        edit = self.client.put(path, json={"revision": 1, "topic": post["topic"], "caption": post["caption"],
                                           "hashtags": post["hashtags"], "media_ids": [listed[0]["id"]]})
        self.assertEqual(edit.status_code, 200, edit.text)
        self.client.put(self.path + f"/media/{listed[0]['id']}", json={"label": "Classroom", "archived": True}).raise_for_status()
        self.assertEqual(self.client.get(self.path + "/media?kind=library").json()["media"], [])

    # ---------- publishing ----------

    def test_facebook_and_linkedin_publish_several_images(self):
        with core.db() as conn:
            ids = [media.write_media(conn, self.bid, "creative", Image.new("RGB", (64, 80), "#123456"))["id"] for _ in range(2)]
        post = {"business_id": self.bid, "platform": "facebook", "caption": "Two photos", "hashtags": [], "media_ids": ids, "topic": "t"}
        calls = []

        def graph(method, url, **kwargs):
            calls.append((url, kwargs.get("data", {})))
            return httpx.Response(200, json={"id": f"id-{len(calls)}"})
        with patch.object(social, "call", side_effect=graph):
            external, _ = social.publish(post, {"external_id": "page-1"}, "token")
        self.assertEqual(external, "id-3")
        self.assertEqual([call[1].get("published") for call in calls[:2]], ["false", "false"])
        self.assertIn("attached_media[1]", calls[2][1])

        uploads = []

        def linkedin(method, url, **kwargs):
            if "initializeUpload" in str(kwargs.get("params")):
                uploads.append(url)
                return httpx.Response(200, json={"value": {"uploadUrl": "https://www.linkedin.com/upload/1",
                                                           "image": f"urn:li:image:{len(uploads)}"}})
            if method == "PUT":
                return httpx.Response(201)
            body = kwargs["json"]
            self.assertEqual(len(body["content"]["multiImage"]["images"]), 2)
            return httpx.Response(201, headers={"x-restli-id": "urn:li:share:9"})
        with patch.object(social, "call", side_effect=linkedin):
            external, _ = social.publish(dict(post, platform="linkedin"), {"external_id": "urn:li:person:1"}, "token")
        self.assertEqual(external, "urn:li:share:9")

    def test_google_business_profile_posts_and_locations(self):
        def google(method, url, **kwargs):
            if url.endswith("/accounts"):
                return httpx.Response(200, json={"accounts": [{"name": "accounts/11"}]})
            if url.endswith("/locations"):
                return httpx.Response(200, json={"locations": [{"name": "locations/22", "title": "Vidya Academy"}]})
            self.assertTrue(url.endswith("accounts/11/locations/22/localPosts"))
            self.assertEqual(kwargs["json"]["media"][0]["mediaFormat"], "PHOTO")
            return httpx.Response(200, json={"name": "accounts/11/locations/22/localPosts/33", "state": "LIVE"})
        with patch.object(social, "call", side_effect=google):
            choices = social.google_locations({"access_token": "a", "refresh_token": "r", "expires_in": 3600})
            self.assertEqual([(c.external_id, c.label) for c in choices], [("accounts/11/locations/22", "Vidya Academy")])
            with patch.object(core, "MEDIA_ORIGIN", "https://images.example.test"):
                external, _ = social.publish({"business_id": self.bid, "platform": "google_business", "caption": "Open house Saturday",
                                              "hashtags": [], "media_ids": [5], "topic": "t", "creative": {}},
                                             {"external_id": "accounts/11/locations/22"}, "token")
        self.assertEqual(external, "accounts/11/locations/22/localPosts/33")
        with patch.dict(os.environ, {"GOOGLE_CLIENT_ID": "id", "GOOGLE_CLIENT_SECRET": "secret"}):
            url = social.authorization_url("google_business", "state")
        self.assertIn("access_type=offline", url)

    # ---------- direct messages ----------

    def test_direct_messages_join_the_inbox_and_replies_go_back_as_messages(self):
        account = self.facebook_account()
        with core.db() as conn:
            conn.execute("UPDATE accounts SET scopes=ARRAY['pages_messaging'] WHERE id=%s", (account["id"],))
        found = [{"id": "m1", "thread": "t1", "message": "Is the Python batch open?", "author": "Asha",
                  "author_id": "psid-1", "created": None},
                 {"id": "m2", "thread": "t1", "message": "Yes, it is", "author": "Page", "author_id": "page-1", "created": None}]
        with patch.dict(os.environ, {"META_MESSAGING": "true"}), patch.object(social, "conversations", return_value=found):
            self.assertEqual(growth.sync_messages(self.bid), 1)
        result = CommentResult(index=0, category="registration", sentiment="positive", confidence=.9, answerable=True,
                               summary="Asks about the batch", reply="Yes! Message us your name and we'll book you in.")
        with patch.object(Writer, "analyze_comments", return_value=CommentBatch(results=[result])):
            growth.analyze_comments(self.bid, growth.growth_settings({}))
        inbox = self.client.get(self.path + "/comments").json()
        message = next(item for item in inbox["comments"] if item["kind"] == "message")
        self.assertEqual(message["status"], "awaiting_approval")
        with core.db() as conn:
            conn.execute("UPDATE comments SET status='approved' WHERE id=%s", (message["id"],))
        with patch.object(social, "send_message", return_value="mid-1") as send, patch.object(social, "reply") as reply:
            growth.send_replies(self.bid)
        send.assert_called_once()
        self.assertEqual(send.call_args.args[1], "psid-1")
        reply.assert_not_called()

    # ---------- reports ----------

    @unittest.skipUnless(shutil.which("node"), "Node is needed to print reports")
    def test_monthly_report_is_a_pdf(self):
        account = self.facebook_account()
        self.published(account["id"], likes=7, days_ago=1)
        month = core.utcnow().strftime("%Y-%m")
        with core.db() as conn:
            from backend import report
            gathered = report.gather(conn, self.bid, month)
        self.assertEqual(len(gathered["posts"]), 1)
        self.assertEqual(gathered["posts"][0]["engagement"], 8)
        reply = self.client.get(self.path + f"/report?month={month}")
        self.assertEqual(reply.status_code, 200, reply.text[:200])
        self.assertTrue(reply.content.startswith(b"%PDF"))
        self.assertEqual(self.client.get(self.path + "/report?month=2026-13").status_code, 422)


if __name__ == "__main__":
    unittest.main()
