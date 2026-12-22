"""The poster editor: new words, colours and positions on a poster the app made, without new artwork."""

import io
import re
import unittest
from unittest.mock import patch

from PIL import Image
from psycopg.types.json import Jsonb

from backend import core, creative as design, cutout, media, workers
from backend.schemas import PosterFont
from backend.tests import test_features as features
from backend.tests import test_platform as base

BLUE = "#0033cc"


class PosterEditorTests(unittest.TestCase):
    setUpClass = classmethod(base.DatabaseTests.setUpClass.__func__)
    tearDownClass = classmethod(base.DatabaseTests.tearDownClass.__func__)
    setUp = features.FeatureTests.setUp
    waiting = features.FeatureTests.waiting

    def poster(self, **creative):
        """A post whose poster the app made. Returns its API path."""
        pid = self.waiting(1)[0]["id"]
        creative = {"headline": "Learn Python", "call_to_action": "Join us", "direction": "photographic", **creative}
        with core.db() as conn:
            creative["artwork_id"] = media.write_media(conn, self.bid, "creative", features.ART, {"role": "artwork"})["id"]
            ids = [media.write_media(conn, self.bid, "creative", features.ART, {"creative": creative})["id"]
                   for _ in range(1 + len(creative.get("slides", [])))]
            conn.execute("UPDATE posts SET creative=%s,media_ids=%s WHERE id=%s", (Jsonb(creative), ids, pid))
        return self.path + f"/posts/{pid}"

    def body(self, path, **changes):
        source = self.client.get(path + "/poster").json()
        return {"revision": source["revision"], "cta": source["pages"][-1]["cta"], "name": source["name"], "contact": source["contact"],
                "pages": [{"headline": page["headline"], "support": page["support"]} for page in source["pages"]], **changes}

    def test_saved_changes_reach_the_image_and_need_approval_again(self):
        path = self.poster()
        before = self.client.get(path).json()
        style = {"background": BLUE, "elements": {"headline": {"color": "#ffee00", "size": .8}, "logo": {"x": 50, "y": 10}}}
        reply = self.client.put(path + "/poster", json=self.body(path, design=style, cta="Call today", name="ABC",
                                                                pages=[{"headline": "New words", "support": ""}]))
        self.assertEqual(reply.status_code, 200, reply.text)
        after = reply.json()
        self.assertEqual((after["status"], after["revision"]), ("awaiting_approval", before["revision"] + 1))
        self.assertNotEqual(after["media_ids"], before["media_ids"])
        self.assertEqual(after["creative"]["artwork_id"], before["creative"]["artwork_id"])
        self.assertEqual((after["creative"]["headline"], after["creative"]["call_to_action"]), ("New words", "Call today"))
        with core.db() as conn:
            image = media.decode_image(media.media_file(conn, self.bid, after["media_ids"][0]).read_bytes())
        red, green, blue, _ = image.getpixel((image.width - 8, image.height - 8))
        self.assertTrue(red < 25 and 30 < green < 75 and blue > 180, (red, green, blue))
        # Opening it again starts from what was saved.
        again = self.client.get(path + "/poster").json()
        self.assertEqual((again["name"], again["pages"][0]["design"]["background"]), ("ABC", BLUE))
        self.assertEqual(again["pages"][0]["design"]["elements"]["logo"]["x"], 50)
        # A stale editor can't overwrite it.
        self.assertEqual(self.client.put(path + "/poster", json=self.body(path, revision=before["revision"])).status_code, 409)

    def test_carousel_keeps_one_design_and_text_per_slide(self):
        path = self.poster(slides=[{"headline": "One", "text": "First"}, {"headline": "Two", "text": ""}])
        body = self.body(path, design={"background": BLUE})
        body["pages"][1] = {"headline": "Changed", "support": "Words"}
        drawn = []
        def compose(profile, page, *args, **kwargs):
            drawn.append(design.poster_layout(profile, page))
            return features.ART
        with patch.object(design, "compose", side_effect=compose):
            reply = self.client.put(path + "/poster", json=body)
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(len(reply.json()["media_ids"]), 3)
        self.assertEqual([page["headline"] for page in drawn], ["Learn Python", "Changed", "Two"])
        self.assertEqual({page["design"]["background"] for page in drawn}, {BLUE})
        self.assertEqual([page["cta"] for page in drawn], ["Join us", "", "Join us"])

    def test_design_is_dropped_on_another_layout_and_own_text_beats_the_brand_kit(self):
        kit = workers.BrandKit(default_cta="Visit us")
        creative = {"headline": "Hi", "call_to_action": "Mine", "direction": "split",
                    "design": {"direction": "photographic", "own_cta": True, "style": {"background": BLUE}}}
        _, pages = design.poster_pages(base.PROFILE, creative, kit)
        profile = {**base.PROFILE, "primary": "#112233", "secondary": "#ffffff"}
        self.assertIsNone(design.poster_layout(profile, pages[0])["design"])
        self.assertEqual(pages[0]["call_to_action"], "Mine")
        creative["design"]["own_cta"] = False
        self.assertEqual(design.poster_pages(base.PROFILE, creative, kit)[1][0]["call_to_action"], "Visit us")

    def pixels(self, post):
        with core.db() as conn:
            image = media.decode_image(media.media_file(conn, self.bid, post["media_ids"][0]).read_bytes())
        return lambda x, y: image.getpixel((int(image.width * x), int(image.height * y)))[:3]

    def upload(self, kind, color):
        reply = self.client.post(self.path + "/media/" + kind, files={"file": ("new.jpg", features.jpeg(color), "image/jpeg")})
        self.assertEqual(reply.status_code, 201, reply.text)
        return reply.json()["id"]

    def test_pictures_can_be_replaced_and_parts_removed(self):
        path = self.poster()
        art, logo = self.upload("creative", "#00aa00"), self.upload("poster_logo", "#cc0000")
        reply = self.client.put(path + "/poster", json=self.body(path, art_id=art, logo_id=logo, design={"hidden": ["panel", "name"]}))
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(reply.json()["creative"]["artwork_id"], art)
        at = self.pixels(reply.json())
        # Without the banner, the new picture reaches the bottom edge.
        for spot in ((.98, .4), (.98, .98)):
            red, green, blue = at(*spot)
            self.assertTrue(red < 30 and green > 140 and blue < 30, (spot, red, green, blue))
        source = self.client.get(path + "/poster").json()
        self.assertEqual((source["art_id"], source["logo_id"], source["brand_logo_id"]), (art, logo, None))
        self.assertEqual(source["pages"][0]["design"]["hidden"], ["panel", "name"])
        # The picture itself can go too, leaving the background.
        reply = self.client.put(path + "/poster", json=self.body(path, design={"background": BLUE, "hidden": ["art", "mark", "name"]}))
        self.assertEqual(reply.status_code, 200, reply.text)
        red, green, blue = self.pixels(reply.json())(.5, .3)
        self.assertTrue(red < 25 and blue > 180, (red, green, blue))
        # Another business's picture can't be used.
        self.assertEqual(self.client.put(path + "/poster", json=self.body(path, art_id=99999999)).status_code, 404)

    def test_removed_parts_stay_removed_on_another_layout(self):
        profile = {**base.PROFILE, "primary": "#112233", "secondary": "#ffffff"}
        brief = {"direction": "split", "design": {"direction": "photographic", "style": {"background": BLUE, "hidden": ["mark", "panel"], "font": "lato"}}}
        self.assertEqual(design.poster_layout(profile, brief)["design"], {"hidden": ["mark"], "font": "lato"})

    def test_a_new_picture_comes_back_on_a_poster_without_one(self):
        path = self.poster(design={"direction": "photographic", "style": {"hidden": ["art", "cta"], "elements": {"art": {"size": .8, "zoom": 2}}}})
        pid = int(path.rsplit("/", 1)[1])
        with core.db() as conn:
            conn.execute("UPDATE posts SET status='generating' WHERE id=%s", (pid,))
            job = conn.execute("""INSERT INTO generation_jobs(business_id,post_id,revision,mode,count,state)
                                  VALUES (%s,%s,1,'image',1,'running') RETURNING *""", (self.bid, pid)).fetchone()
            brand = workers.load_brand(conn, self.bid)
        workers.regenerate(job, brand, None)
        with core.db() as conn:
            creative = conn.execute("SELECT creative FROM posts WHERE id=%s", (pid,)).fetchone()["creative"]
        self.assertEqual(creative["design"]["style"], {"hidden": ["cta"], "elements": {"art": {"size": .8}}})

    def test_fonts_match_the_renderer_and_have_their_files(self):
        folder = core.ROOT / "frontend/posters"
        table = (folder / "poster.mjs").read_text().split("export const fontChoices = {")[1].split("\n};")[0]
        fonts = dict(re.findall(r"^  '?([a-z-]+)'?: \{(.*)\},$", table, re.MULTILINE))
        self.assertEqual(set(fonts), set(PosterFont.__args__))
        for key, options in fonts.items():
            for style in re.findall(r"(\w+):'\d+ \d+'", options):
                scripts = ("devanagari", "bengali", "gurmukhi", "gujarati", "tamil", "telugu", "kannada", "malayalam") if "scripts:true" in options else ()
                for subset in ("latin", "latin-ext", *scripts):
                    self.assertTrue((folder / f"fonts/{key}-{subset}-{style}-normal.woff2").is_file(), (key, subset, style))

    def test_sizes_and_fonts_reach_the_image(self):
        path = self.poster()
        style = {"font": "poppins", "elements": {"panel": {"size": 2}, "headline": {"size": 1.4, "font": "pacifico"}, "art": {"zoom": 1.5}}}
        reply = self.client.put(path + "/poster", json=self.body(path, design=style))
        self.assertEqual(reply.status_code, 200, reply.text)
        at = self.pixels(reply.json())
        self.assertGreater(at(.98, .28)[0], 180)  # the picture, above a banner twice as tall
        self.assertLess(at(.98, .36)[0], 120)
        saved = self.client.get(path + "/poster").json()["pages"][0]["design"]
        self.assertEqual((saved["font"], saved["elements"]["headline"]["font"]), ("poppins", "pacifico"))

    def test_images_can_be_added(self):
        path = self.poster()
        photo = self.upload("poster_image", "#00aa00")
        cutout = io.BytesIO()
        Image.new("RGBA", (200, 200), (0, 0, 0, 0)).save(cutout, "PNG")
        reply = self.client.post(self.path + "/media/poster_image", files={"file": ("cut.png", cutout.getvalue(), "image/png")})
        self.assertEqual((reply.status_code, reply.json()["kind"]), (201, "logo"))  # a PNG, so it stays see-through
        images = [{"media_id": photo, "x": 30, "y": -20}, {"media_id": reply.json()["id"], "x": 30, "y": -20, "size": 2}]
        reply = self.client.put(path + "/poster", json=self.body(path, design={"images": images}))
        self.assertEqual(reply.status_code, 200, reply.text)
        def green(post, x, y):
            red, value, blue = self.pixels(post)(x, y)
            return red < 30 and value > 140 and blue < 30
        self.assertTrue(green(reply.json(), .8, .3))
        self.assertFalse(green(reply.json(), .5, .3))
        saved = self.client.get(path + "/poster").json()["pages"][0]["design"]["images"]
        self.assertEqual([(image["media_id"], image["x"]) for image in saved], [(photo, 30), (images[1]["media_id"], 30)])
        # They stay when the poster is made again, also on another layout.
        with core.db() as conn:
            brand = workers.load_brand(conn, self.bid)
        creative = {**reply.json()["creative"], "topic": "Python", "direction": "split"}
        image = workers.render(brand, creative)[0].convert("RGB")
        red, value, blue = image.getpixel((int(image.width * .8), int(image.height * .3)))
        self.assertTrue(red < 30 and value > 140 and blue < 30, (red, value, blue))
        # Only this business's images, and not too many.
        self.assertEqual(self.client.put(path + "/poster", json=self.body(path, design={"images": [{"media_id": 99999999}]})).status_code, 404)
        self.assertEqual(self.client.put(path + "/poster", json=self.body(path, design={"images": images[:1] * 9})).status_code, 422)

    def test_layers_can_be_reordered(self):
        path = self.poster()
        design = {"images": [{"media_id": self.upload("poster_image", "#00aa00"), "x": 30, "y": -20}]}
        def green(order):
            reply = self.client.put(path + "/poster", json=self.body(path, design={**design, "order": order}))
            self.assertEqual(reply.status_code, 200, reply.text)
            red, value, blue = self.pixels(reply.json())(.8, .3)
            return red < 30 and value > 140 and blue < 30
        self.assertTrue(green(["panel", "art", "image-0", "copy", "logo", "footer"]))
        under = ["image-0", "panel", "art", "copy", "logo", "footer"]
        self.assertFalse(green(under))
        self.assertEqual(self.client.get(path + "/poster").json()["pages"][0]["design"]["order"], under)
        self.assertEqual(self.client.put(path + "/poster", json=self.body(path, design={"order": ["counter"]})).status_code, 422)

    def test_added_texts_stay_on_their_slide_and_are_checked(self):
        path = self.poster(slides=[{"headline": "One", "text": ""}])
        note = {"text": "100% selection guaranteed", "shape": "box", "fill": BLUE, "y": -20, "pages": [1], "rotate": 0}
        reply = self.client.put(path + "/poster", json=self.body(path, design={"texts": [note]}, direction="editorial"))
        self.assertEqual(reply.status_code, 200, reply.text)
        post = reply.json()
        self.assertEqual(post["creative"]["direction"], "editorial")
        self.assertIn("problem", {check["level"] for check in post["creative"]["checks"]})
        def blue(mid):
            with core.db() as conn:
                image = media.decode_image(media.media_file(conn, self.bid, mid).read_bytes()).convert("RGB")
            strip = image.crop((0, int(image.height * .27), image.width, int(image.height * .33)))
            return sum(1 for r, g, b in strip.get_flattened_data() if r < 40 and b > 170)
        self.assertEqual(blue(post["media_ids"][0]), 0)
        self.assertGreater(blue(post["media_ids"][1]), 2000)
        # On another layout the added text stays, though the colours chosen for the old one go.
        style = {"background": BLUE, "texts": [note]}
        layout = design.poster_layout({**base.PROFILE, "primary": "#112233", "secondary": "#ffffff"},
                                      {"direction": "split", "design": {"direction": "editorial", "style": style}})
        self.assertEqual(layout["design"], {"texts": [note]})

    def test_going_back_to_an_earlier_poster(self):
        path = self.poster()
        first = self.client.get(path).json()
        self.assertEqual(self.client.get(path + "/poster/versions").json(), [])
        second = self.client.put(path + "/poster", json=self.body(path, pages=[{"headline": "New words", "support": ""}])).json()
        versions = self.client.get(path + "/poster/versions").json()
        self.assertEqual([version["media_ids"] for version in versions], [first["media_ids"]])
        address = f"{path}/poster/versions/{versions[0]['id']}"
        self.assertEqual(self.client.post(address, json={"revision": first["revision"]}).status_code, 409)
        back = self.client.post(address, json={"revision": second["revision"]}).json()
        self.assertEqual((back["media_ids"], back["creative"]["headline"], back["status"]), (first["media_ids"], "Learn Python", "awaiting_approval"))
        # Which can be undone too.
        self.assertEqual([version["media_ids"] for version in self.client.get(path + "/poster/versions").json()], [second["media_ids"]])
        self.assertEqual(self.client.post(path + "/poster/versions/999999", json={"revision": back["revision"]}).status_code, 404)

    def test_templates(self):
        address = self.path + "/poster-templates"
        body = {"name": "Weekend offer", "direction": "photographic", "design": {"background": BLUE, "texts": [{"text": "New", "shape": "pill"}]}}
        first = self.client.post(address, json=body)
        self.assertEqual(first.status_code, 201, first.text)
        again = self.client.post(address, json={**body, "direction": "split"}).json()
        self.assertEqual(again["id"], first.json()["id"])  # the same name replaces it
        saved = self.client.get(address).json()
        self.assertEqual([(item["name"], item["direction"], item["design"]["background"]) for item in saved], [("Weekend offer", "split", BLUE)])
        self.assertEqual(self.client.post(address, json={**body, "design": {"images": [{"media_id": 99999999}]}}).status_code, 404)
        self.assertEqual(self.client.delete(f"{address}/{again['id']}").status_code, 200)
        self.assertEqual(self.client.delete(f"{address}/{again['id']}").status_code, 404)

    def test_a_poster_is_copied_in_each_platforms_shape(self):
        path = self.poster(slides=[{"headline": "One", "text": "First"}],
                           design={"direction": "photographic", "own_cta": True, "style": {"background": BLUE, "elements": {"headline": {"x": 5, "color": "#ffee00"}}}})
        pid = int(path.rsplit("/", 1)[1])
        with core.db() as conn:
            conn.execute("UPDATE posts SET platform='linkedin',hashtags=%s WHERE id=%s", (["a", "b"], pid))
        revision = self.client.get(path).json()["revision"]
        reply = self.client.post(path + "/poster/copy", json={"revision": revision, "platforms": ["instagram", "google_business", "linkedin"]})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(([item["platform"] for item in reply.json()["made"]], reply.json()["skipped"]), (["instagram", "google_business"], []))
        posts = [self.client.get(self.path + f"/posts/{item['id']}").json() for item in reply.json()["made"]]
        with core.db() as conn:
            shapes = [[conn.execute("SELECT width,height FROM media WHERE id=%s", (mid,)).fetchone() for mid in post["media_ids"]] for post in posts]
        self.assertEqual([[(item["width"], item["height"]) for item in shape] for shape in shapes], [[(1080, 1350)] * 2, [(1200, 900)]])
        self.assertEqual([post["status"] for post in posts], ["awaiting_approval"] * 2)
        self.assertEqual([post["creative"]["design"]["style"]["elements"]["headline"] for post in posts], [{"x": 5, "color": "#ffee00"}, {"color": "#ffee00"}])
        self.assertEqual((posts[1]["hashtags"], len(self.client.get(path).json()["media_ids"])), ([], 2))
        # A copy can be edited like any other poster.
        self.assertEqual(self.client.get(self.path + f"/posts/{posts[1]['id']}/poster").status_code, 200)

    def test_the_background_can_be_removed(self):
        photo = self.upload("creative", "#00aa00")
        def subject(image):
            alpha = Image.new("L", image.size, 0)
            alpha.paste(255, (10, 10, 40, 30))
            return alpha
        with patch.object(cutout, "download"), patch.object(cutout, "mask", side_effect=subject):
            reply = self.client.post(self.path + f"/media/{photo}/cutout")
        self.assertEqual(reply.status_code, 201, reply.text)
        self.assertEqual((reply.json()["kind"], reply.json()["width"], reply.json()["height"]), ("logo", 30, 20))
        with patch.object(cutout, "download"), patch.object(cutout, "mask", side_effect=lambda image: Image.new("L", image.size, 0)):
            self.assertEqual(self.client.post(self.path + f"/media/{photo}/cutout").status_code, 422)
        with patch.object(cutout, "download", side_effect=OSError("offline")):
            self.assertEqual(self.client.post(self.path + f"/media/{photo}/cutout").status_code, 422)

    def test_uploads_and_bad_values_are_refused(self):
        path = self.poster()
        for style in ({"background": "red;}"}, {"elements": {"headline": {"size": 9}}}, {"elements": {"poster": {"x": 1}}}, {"font": "comic"}, {"hidden": ["poster"]}):
            self.assertEqual(self.client.put(path + "/poster", json=self.body(path, design=style)).status_code, 422)
        with core.db() as conn:
            upload = media.write_media(conn, self.bid, "creative", features.ART, {"engine": "upload"})["id"]
            conn.execute("UPDATE posts SET media_ids=%s WHERE id=%s", ([upload], int(path.rsplit("/", 1)[1])))
        self.assertEqual(self.client.get(path + "/poster").status_code, 409)


if __name__ == "__main__":
    unittest.main()
