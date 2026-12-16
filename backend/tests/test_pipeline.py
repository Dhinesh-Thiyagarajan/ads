"""The batch pipeline: all clients' text first, then all pictures; GPU windows; the RunPod pod; past posts as examples."""

import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import httpx

from backend import core, creative as design, gpu, growth, media, workers
from backend.ai import Idea, Strategy, Writer, shown
from backend.tests import test_platform as base
from backend.tests import test_features as features
ART, COPY = features.ART, features.COPY

PROFILE = dict(base.PROFILE, name="Second Academy")


def utc(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


class PipelineTests(unittest.TestCase):
    setUpClass = classmethod(base.DatabaseTests.setUpClass.__func__)
    tearDownClass = classmethod(base.DatabaseTests.tearDownClass.__func__)
    setUp = features.FeatureTests.setUp
    published = features.FeatureTests.published

    def queue(self, bid, count=2):
        with core.db() as conn:
            conn.execute("INSERT INTO generation_jobs(business_id,mode,count) VALUES (%s,'plan',%s)", (bid, count))

    def strategy(self, *args, **kwargs):
        count = args[2]
        return Strategy(objective="More enquiries", positioning="Practical lessons", pillars=["Tips", "Projects"],
                        ideas=[Idea(topic=f"Study topic {os.urandom(3).hex()} {n}", category="Educational",
                                    angle="A practical angle") for n in range(count)])

    def test_all_text_is_written_before_any_picture(self):
        other = self.client.post("/api/businesses?frequency=off", json=PROFILE).json()["id"]
        self.queue(self.bid)
        self.queue(other)
        order = []
        def draft(*args, **kwargs):
            order.append("text")
            return COPY
        def art(*args, **kwargs):
            order.append("art")
            return ART
        with (patch.object(Writer, "strategy", side_effect=self.strategy), patch.object(Writer, "draft", side_effect=draft),
              patch.object(design, "generate_art", side_effect=art), patch.object(media.ComfyUI, "release")):
            # After the text phase the drafts exist, waiting for pictures, and nobody has been told yet.
            self.assertTrue(workers.generate_once())
            self.assertTrue(workers.generate_once())
            with core.db() as conn:
                waiting = conn.execute("""SELECT count(*) AS n FROM posts WHERE business_id IN (%s,%s)
                                          AND status='generating' AND creative ? 'needs_art'""", (self.bid, other)).fetchone()
                told = conn.execute("SELECT count(*) AS n FROM notifications WHERE business_id IN (%s,%s) AND kind='drafts_ready'",
                                    (self.bid, other)).fetchone()
            self.assertEqual((waiting["n"], told["n"]), (4, 0))
            self.assertTrue(workers.run_until_idle())
        self.assertEqual(order, ["text"] * 4 + ["art"] * 4)
        for bid in (self.bid, other):
            snap = self.client.get(f"/api/businesses/{bid}").json() if bid == self.bid else None
            with core.db() as conn:
                posts = conn.execute("SELECT status,media_ids,creative FROM posts WHERE business_id=%s", (bid,)).fetchall()
                notices = conn.execute("SELECT message FROM notifications WHERE business_id=%s AND kind='drafts_ready'",
                                       (bid,)).fetchall()
                job = conn.execute("SELECT state,done_count FROM generation_jobs WHERE business_id=%s AND mode='plan'",
                                   (bid,)).fetchone()
            self.assertEqual({post["status"] for post in posts}, {"awaiting_approval"})
            self.assertTrue(all(post["media_ids"] and "needs_art" not in post["creative"] for post in posts))
            self.assertEqual([notice["message"] for notice in notices], ["2 new drafts are ready for approval."])
            self.assertEqual((job["state"], job["done_count"]), ("done", 2))
            if snap:
                self.assertEqual(snap["gpu"], {"plans_ready_by": None, "rewrites_ready_by": None})

    def test_a_lost_image_service_waits_instead_of_failing(self):
        self.queue(self.bid, 1)
        with (patch.object(Writer, "strategy", side_effect=self.strategy), patch.object(Writer, "draft", return_value=COPY),
              patch.object(design, "generate_art", side_effect=httpx.ConnectError("refused")), patch.object(media.ComfyUI, "release")):
            workers.run_until_idle()
            for _ in range(5):  # retrying while it's down doesn't use up the attempts
                workers.generate_once()
        with core.db() as conn:
            post = conn.execute("SELECT status,creative FROM posts WHERE business_id=%s", (self.bid,)).fetchone()
        self.assertEqual(post["status"], "generating")
        self.assertTrue(post["creative"]["needs_art"])
        self.assertEqual(post["creative"]["art_attempts"], 0)
        with (patch.object(design, "generate_art", return_value=ART), patch.object(media.ComfyUI, "release")):
            workers.run_until_idle()
        with core.db() as conn:
            post = conn.execute("SELECT status,media_ids,creative FROM posts WHERE business_id=%s", (self.bid,)).fetchone()
        self.assertEqual(post["status"], "awaiting_approval")
        self.assertNotIn("image_error", post["creative"])

    def test_cancelling_while_pictures_are_waiting_keeps_the_text(self):
        self.queue(self.bid, 2)
        with patch.object(Writer, "strategy", side_effect=self.strategy), patch.object(Writer, "draft", return_value=COPY):
            workers.generate_once()
        with core.db() as conn:
            job = conn.execute("SELECT id,state FROM generation_jobs WHERE business_id=%s AND mode='plan'", (self.bid,)).fetchone()
        self.assertEqual(job["state"], "drawing")
        self.assertEqual(self.client.post(self.path + f"/jobs/{job['id']}/cancel").status_code, 200)
        with core.db() as conn:
            posts = conn.execute("SELECT status,caption,creative FROM posts WHERE business_id=%s", (self.bid,)).fetchall()
        self.assertEqual({post["status"] for post in posts}, {"awaiting_approval"})
        self.assertTrue(all(post["caption"] and post["creative"]["image_error"] for post in posts))
        self.assertFalse(workers.generate_once())

    def test_image_regeneration_waits_for_the_picture_phase(self):
        self.queue(self.bid, 1)
        with (patch.object(Writer, "strategy", side_effect=self.strategy), patch.object(Writer, "draft", return_value=COPY),
              patch.object(design, "generate_art", return_value=ART), patch.object(media.ComfyUI, "release")):
            workers.run_until_idle()
            post = self.client.get(self.path).json()["posts"][0]
            self.assertEqual(self.client.post(self.path + f"/posts/{post['id']}/regenerate/image",
                                              json={"revision": post["revision"]}).status_code, 202)
            workers.generate_once()  # the text phase has nothing to write for a new picture
            self.assertEqual(self.client.get(self.path + f"/posts/{post['id']}").json()["status"], "generating")
            workers.run_until_idle()
        again = self.client.get(self.path + f"/posts/{post['id']}").json()
        self.assertEqual(again["status"], "awaiting_approval")
        self.assertNotEqual(again["media_ids"], post["media_ids"])

    # ---------- GPU windows and the pod ----------

    def test_windows_decide_what_runs_and_when_it_is_ready(self):
        env = {"GPU_WINDOWS": "01:00-03:00", "GPU_QUICK_WINDOWS": "13:00-13:30", "APP_TIMEZONE": "Asia/Kolkata"}
        with patch.dict(os.environ, env):
            # 10:00 in India is 04:30 UTC.
            self.assertEqual(gpu.current(utc("2026-12-16T04:30:00")), (None, None))
            kind, ends = gpu.current(utc("2026-12-16T07:40:00"))  # 13:10 in India
            self.assertEqual((kind, ends.isoformat()), ("quick", "2026-12-16T13:30:00+05:30"))
            self.assertEqual(gpu.current(utc("2026-12-15T20:00:00"))[0], "main")  # 01:30 in India
            self.assertEqual(gpu.ready_by("plan", utc("2026-12-16T04:30:00")).isoformat(), "2026-12-17T03:00:00+05:30")
            self.assertEqual(gpu.ready_by("rewrite", utc("2026-12-16T04:30:00")).isoformat(), "2026-12-16T13:30:00+05:30")
            # A window across midnight.
            with patch.dict(os.environ, {"GPU_WINDOWS": "23:00-02:00"}):
                self.assertEqual(gpu.current(utc("2026-12-16T19:00:00"))[0], "main")  # 00:30 in India
        self.assertEqual(gpu.current(), ("always", None))
        with patch.dict(os.environ, {"GPU_WINDOWS": "nonsense"}), self.assertRaises(RuntimeError):
            gpu.windows()

    def test_quick_windows_only_run_regenerations(self):
        self.queue(self.bid, 1)
        with patch.object(gpu, "current", return_value=(None, None)):
            self.assertFalse(workers.generate_once())
        with (patch.object(gpu, "current", return_value=("quick", None)),
              patch.object(Writer, "strategy", side_effect=self.strategy) as planned):
            self.assertFalse(workers.generate_once())
        planned.assert_not_called()
        snap = self.client.get(self.path).json()
        self.assertEqual(snap["jobs"][0]["state"], "queued")

    def test_the_pod_starts_for_work_and_stops_when_idle(self):
        calls = []
        status = {"value": "EXITED"}
        def request(method, path="", **kwargs):
            calls.append((method, path, kwargs.get("json", {}).get("action")))
            return {"status": status["value"]}
        env = {"RUNPOD_API_KEY": "test", "RUNPOD_POD_ID": "pod1", "GPU_IDLE_MINUTES": "0"}
        with patch.dict(os.environ, env), patch.object(gpu, "request", side_effect=request), \
             patch.object(gpu, "models_ready", return_value=False):
            with core.db() as conn:
                conn.execute("DELETE FROM gpu_state")
            self.assertFalse(gpu.ensure_running())
            self.assertIn(("POST", "/action", "start"), calls)
            status["value"] = "STARTING"
            self.assertFalse(gpu.ensure_running())
            status["value"] = "RUNNING"
            self.assertFalse(gpu.ensure_running())  # running, but the models are still loading
            with patch.object(gpu, "models_ready", return_value=True):
                self.assertTrue(gpu.ensure_running())
            gpu.idle()
            self.assertEqual(calls[-1], ("POST", "/action", "stop"))
            # A pod someone else started is left alone.
            calls.clear()
            gpu.idle()
            gpu.stop("window ended")
            self.assertNotIn(("POST", "/action", "stop"), calls)

    def test_the_worker_waits_for_the_pod(self):
        self.queue(self.bid, 1)
        with patch.object(gpu, "ensure_running", return_value=False) as starting, \
             patch.object(Writer, "strategy", side_effect=self.strategy) as planned:
            self.assertFalse(workers.generate_once())
        starting.assert_called_once()
        planned.assert_not_called()

    # ---------- past posts as examples ----------

    def test_best_past_posts_become_examples(self):
        with core.db() as conn:
            self.assertEqual(growth.examples(conn, self.bid), [])
        for likes, topic in [(40, "Exam week timetable"), (20, "Weekend batch"), (3, "Holiday notice"), (2, "Fee reminder")]:
            self.published(topic=topic, likes=likes, external=f"page-1_{topic}")
        with core.db() as conn:
            found = growth.examples(conn, self.bid)
        self.assertEqual(len(found), 2)  # only the posts that did better than typical
        self.assertTrue(all(item["platform"] == "facebook" and item["caption"] for item in found))
        text = shown(found + [{"platform": "linkedin", "category": "Tips", "caption": "On LinkedIn", "headline": ""}], "linkedin")
        self.assertIn("did well", text)
        self.assertLess(text.index("On LinkedIn"), text.index("Build a Python practice habit"))
        self.assertEqual(shown([], "linkedin"), "")
        self.queue(self.bid, 1)
        with (patch.object(Writer, "strategy", side_effect=self.strategy), patch.object(Writer, "draft", return_value=COPY) as draft,
              patch.object(design, "generate_art", return_value=ART), patch.object(media.ComfyUI, "release")):
            workers.run_until_idle()
        self.assertEqual(len(draft.call_args.kwargs["examples"]), 2)


if __name__ == "__main__":
    unittest.main()
