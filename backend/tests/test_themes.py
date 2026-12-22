"""Image themes: choosing a style (anime, cartoon, realistic, infographic…) for poster artwork, and admin-made themes."""

import unittest
from unittest.mock import patch

from backend import core, creative as design, media, themes, workers
from backend.ai import Writer
from backend.schemas import AIConfig
from backend.tests import test_admin
from backend.tests import test_features as features
from backend.tests import test_pipeline as pipeline
from backend.tests import test_platform as base

ART, COPY = features.ART, features.COPY
NEW_THEME = {"label": "Neon Pop", "description": "Glowing neon colors.", "prompt": "neon pop art, glowing outlines, dark background",
             "negative": "pastel, muted", "writer_hint": "Describe one glowing subject."}


class ThemeTests(unittest.TestCase):
    setUpClass = classmethod(base.DatabaseTests.setUpClass.__func__)
    tearDownClass = classmethod(base.DatabaseTests.tearDownClass.__func__)
    setUp = features.FeatureTests.setUp
    strategy = pipeline.PipelineTests.strategy
    admin = test_admin.AdminTests.admin
    client_for = test_admin.AdminTests.client_for

    def run_plan(self, **body):
        """Queue a plan through the API and run both phases, capturing what the writer and ComfyUI were asked."""
        reply = self.client.post(self.path + "/plan", json={"days": 3, "count": 1, **body})
        self.assertEqual(reply.status_code, 202, reply.text)
        asked, drawn = [], []
        def draft(*args, **kwargs):
            asked.append(kwargs.get("art_style", ""))
            return COPY.model_copy()
        def generate(self_, prompt, reference=None, **kwargs):
            drawn.append((prompt, kwargs.get("negative", "")))
            return ART
        with (patch.object(Writer, "strategy", side_effect=self.strategy), patch.object(Writer, "draft", side_effect=draft),
              patch.object(media.ComfyUI, "generate", generate), patch.object(media.ComfyUI, "release")):
            self.assertTrue(workers.run_until_idle())
        with core.db() as conn:
            post = conn.execute("SELECT * FROM posts WHERE business_id=%s ORDER BY id DESC LIMIT 1", (self.bid,)).fetchone()
        return post, asked, drawn

    def test_theme_style_leads_the_prompt_and_replaces_the_direction_style(self):
        profile = dict(base.PROFILE)
        brief = {"topic": "Python practice", "image_prompt": "A student coding at a desk", "direction": "photographic"}
        plain = design.art_prompt(profile, brief, "photographic")
        anime = design.art_prompt(profile, brief, "photographic", themes.BUILTIN["anime"] | {"key": "anime"})
        self.assertIn(design.DIRECTIONS["photographic"], plain)
        self.assertTrue(anime.startswith(themes.BUILTIN["anime"]["prompt"]))
        self.assertNotIn(design.DIRECTIONS["photographic"], anime)
        self.assertIn("A student coding at a desk", anime)
        self.assertIn("No text", anime)
        # The theme's negative words join the usual list, on SDXL and on Qwen-Image.
        for family in ("sdxl", "qwen_image"):
            graph = media.ComfyUI(AIConfig(image_family=family)).workflow("x", negative="photo, realistic")
            self.assertTrue(graph["3"]["inputs"]["text"].startswith("text, words"))
            self.assertTrue(graph["3"]["inputs"]["text"].endswith("photo, realistic"))

    def test_a_plan_with_a_theme_draws_every_post_in_it(self):
        snap = self.client.get(self.path).json()
        keys = [theme["key"] for theme in snap["image_themes"]]
        self.assertTrue({"anime", "cartoon", "realistic", "infographic"} <= set(keys))
        self.assertNotIn("prompt", snap["image_themes"][0])  # clients see names, not prompts
        post, asked, drawn = self.run_plan(theme="cartoon")
        self.assertEqual(post["creative"]["theme"], "cartoon")
        self.assertIn("Cartoon style", asked[0])
        self.assertTrue(drawn[0][0].startswith(themes.BUILTIN["cartoon"]["prompt"]))
        self.assertEqual(drawn[0][1], themes.BUILTIN["cartoon"]["negative"])
        with core.db() as conn:
            meta = conn.execute("SELECT metadata FROM media WHERE id=%s", (post["media_ids"][0],)).fetchone()["metadata"]
        self.assertEqual(meta["theme"], "cartoon")

    def test_the_brand_kit_default_applies_and_auto_means_no_theme(self):
        self.assertEqual(self.client.put(self.path + "/brand-kit", json={"theme": "nope-theme"}).status_code, 422)
        self.assertEqual(self.client.put(self.path + "/brand-kit", json={"theme": "infographic"}).status_code, 200)
        post, asked, drawn = self.run_plan()
        self.assertEqual(post["creative"]["theme"], "infographic")
        self.assertIn("No words, numbers or labels", asked[0])
        post, asked, drawn = self.run_plan(theme="auto")
        self.assertNotIn("theme", post["creative"])
        self.assertEqual(asked, [""])
        self.assertEqual(drawn[0][1], "")
        self.assertEqual(self.client.post(self.path + "/plan", json={"theme": "missing"}).status_code, 422)
        self.assertEqual(self.client.post(self.path + "/plan", json={"theme": "Bad Key!"}).status_code, 422)

    def test_regenerating_an_image_can_switch_theme(self):
        post, *_ = self.run_plan(theme="realistic")
        path = f"{self.path}/posts/{post['id']}/regenerate/"
        self.assertEqual(self.client.post(path + "caption", json={"revision": post["revision"], "theme": "anime"}).status_code, 422)
        self.assertEqual(self.client.post(path + "image", json={"revision": post["revision"], "theme": "anime"}).status_code, 202)
        drawn = []
        def generate(self_, prompt, reference=None, **kwargs):
            drawn.append(prompt)
            return ART
        with patch.object(media.ComfyUI, "generate", generate), patch.object(media.ComfyUI, "release"):
            self.assertTrue(workers.run_until_idle())
        with core.db() as conn:
            updated = conn.execute("SELECT * FROM posts WHERE id=%s", (post["id"],)).fetchone()
        self.assertEqual((updated["status"], updated["creative"]["theme"]), ("awaiting_approval", "anime"))
        self.assertTrue(drawn[0].startswith(themes.BUILTIN["anime"]["prompt"]))
        self.assertNotEqual(updated["media_ids"], post["media_ids"])

    def test_admins_add_edit_archive_and_reset_themes(self):
        admin = self.admin()
        self.assertEqual(self.client.get("/api/admin/themes").status_code, 403)
        self.assertEqual(self.client.post("/api/admin/themes", json=NEW_THEME).status_code, 403)
        made = admin.post("/api/admin/themes", json=NEW_THEME)
        self.assertEqual(made.status_code, 201, made.text)
        key = made.json()["key"]
        self.assertTrue(key.startswith("neon-pop"))
        self.assertIn(key, [t["key"] for t in self.client.get(self.path).json()["image_themes"]])
        post, asked, drawn = self.run_plan(theme=key)
        self.assertTrue(drawn[0][0].startswith("neon pop art"))
        self.assertIn("Describe one glowing subject.", asked[0])
        # Rewriting a built-in theme's prompt changes the next pictures without touching code.
        changed = admin.put("/api/admin/themes/anime", json=dict(themes.BUILTIN["anime"], prompt="my own anime prompt here"))
        self.assertEqual((changed.status_code, changed.json()["customized"]), (200, True))
        post, asked, drawn = self.run_plan(theme="anime")
        self.assertTrue(drawn[0][0].startswith("my own anime prompt here"))
        reset = admin.delete("/api/admin/themes/anime").json()["theme"]
        self.assertEqual((reset["prompt"], reset["customized"]), (themes.BUILTIN["anime"]["prompt"], False))
        # Archived themes leave the pickers and can't be chosen; posts that use them still draw.
        self.assertEqual(admin.put(f"/api/admin/themes/{key}", json=dict(NEW_THEME, archived=True)).status_code, 200)
        self.assertNotIn(key, [t["key"] for t in self.client.get(self.path).json()["image_themes"]])
        self.assertEqual(self.client.post(self.path + "/plan", json={"theme": key}).status_code, 422)
        with core.db() as conn:
            self.assertEqual(themes.get(conn, key)["prompt"], NEW_THEME["prompt"])
        self.assertEqual(admin.put("/api/admin/themes/unknown-one", json=NEW_THEME).status_code, 404)
        self.assertEqual(admin.delete(f"/api/admin/themes/{key}").status_code, 200)
        self.assertEqual(admin.delete(f"/api/admin/themes/{key}").status_code, 404)


if __name__ == "__main__":
    unittest.main()
