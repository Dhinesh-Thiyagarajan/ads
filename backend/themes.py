"""Image themes: the art style of poster artwork (anime, cartoon, realistic, infographic…).

Each theme gives the image model a style prompt and things to avoid, and tells the text model how to describe the
artwork so the description fits the style. The built-in themes are below; admins add their own, or rewrite a built-in
one's prompts, in the admin console (stored in image_themes, which overrides a built-in theme with the same key).
"""

import re

from fastapi import HTTPException

# No theme: the artwork style follows the design direction, as before themes existed.
AUTO = "auto"
KEY = re.compile(r"^[a-z0-9_-]{2,40}$")

BUILTIN = {
    "realistic": {
        "label": "Realistic photo",
        "description": "True-to-life photography of real people, places and products.",
        "prompt": "photorealistic commercial photograph, shot on a full-frame camera with a 50mm lens, natural soft "
                  "lighting, true-to-life colors, sharp focus on the subject, fine realistic detail, shallow depth of field",
        "negative": "cartoon, anime, illustration, drawing, painting, 3d render, cgi, plastic skin, oversaturated, "
                    "deformed hands, extra fingers",
        "writer_hint": "Describe a real photograph: real people with natural expressions, a believable place, real props "
                       "and the lighting.",
    },
    "anime": {
        "label": "Anime",
        "description": "Japanese animation style with clean line art and vivid colors.",
        "prompt": "anime illustration, Japanese animation key visual, clean cel shading, crisp line art, expressive "
                  "characters, vibrant saturated colors, detailed painted background, soft rim lighting",
        "negative": "photo, photorealistic, realistic skin, 3d render, western cartoon, deformed, extra limbs, low quality",
        "writer_hint": "Describe an anime scene: the characters (age, outfit, pose, expression), the setting and the mood.",
    },
    "cartoon": {
        "label": "Cartoon",
        "description": "Friendly, playful cartoon with bold outlines and bright colors.",
        "prompt": "cheerful cartoon illustration, bold clean outlines, simple rounded shapes, flat bright colors, "
                  "playful exaggerated proportions, friendly characters, children's picture book style",
        "negative": "photo, photorealistic, anime, gritty, dark, horror, 3d render, realistic texture",
        "writer_hint": "Describe a playful cartoon scene with friendly characters and simple, clearly shaped objects.",
    },
    "infographic": {
        "label": "Infographic",
        "description": "Icons, simple charts and arrows that explain an idea at a glance.",
        "prompt": "flat vector infographic illustration, clean simple icons, abstract bar and pie chart shapes, arrows "
                  "and connectors, diagram-like composition in clear sections, limited harmonious palette, generous white space",
        "negative": "photo, realistic, cluttered, text, letters, numbers, words, labels, captions, messy",
        "writer_hint": "Describe icons, simple chart shapes, arrows and objects that explain the idea visually, arranged "
                       "like a diagram. No words, numbers or labels anywhere.",
    },
    "3d": {
        "label": "3D render",
        "description": "Soft, glossy 3D objects and characters, like a modern app illustration.",
        "prompt": "high quality 3d render, stylized rounded objects, soft clay and glossy plastic materials, studio "
                  "lighting, soft shadows, pastel gradient background, octane render look",
        "negative": "photo, flat, 2d, sketch, line art, low poly, noisy, grainy",
        "writer_hint": "Describe stylized 3D objects or characters, their materials and colors, on a simple background.",
    },
    "watercolor": {
        "label": "Watercolor",
        "description": "Soft hand-painted watercolor with gentle colors.",
        "prompt": "delicate watercolor painting, soft translucent washes, visible paper texture, gentle color bleeds, "
                  "loose expressive brush strokes, light airy palette",
        "negative": "photo, photorealistic, 3d render, digital vector, harsh outlines, neon",
        "writer_hint": "Describe a calm painted scene with a clear subject, soft light and a gentle color palette.",
    },
    "flat": {
        "label": "Flat minimal",
        "description": "Modern minimal vector art with few colors and clean shapes.",
        "prompt": "minimalist flat vector illustration, simple geometric shapes, limited color palette, clean negative "
                  "space, modern corporate illustration style, no gradients",
        "negative": "photo, realistic, 3d render, texture, clutter, detailed background",
        "writer_hint": "Describe one simple subject built from clean shapes, with few props and plenty of empty space.",
    },
    "cinematic": {
        "label": "Cinematic",
        "description": "Dramatic, moody film-still look with strong lighting.",
        "prompt": "cinematic film still, dramatic lighting, anamorphic lens, moody color grading, volumetric light, "
                  "high contrast, epic composition, shallow depth of field",
        "negative": "cartoon, anime, illustration, flat lighting, overexposed, low quality",
        "writer_hint": "Describe a dramatic real-world scene like a movie frame: the subject, the setting and the lighting.",
    },
    "comic": {
        "label": "Comic book",
        "description": "Bold ink lines, halftone dots and pop-art energy.",
        "prompt": "comic book art, bold black ink outlines, halftone dot shading, dynamic pose, vivid primary colors, "
                  "pop art energy",
        "negative": "photo, photorealistic, 3d render, speech bubbles, text, letters, soft blur",
        "writer_hint": "Describe a dynamic comic panel: the hero subject, the action and the setting. No speech bubbles.",
    },
}
FIELDS = ("label", "description", "prompt", "negative", "writer_hint")


def all_themes(conn, archived=True):
    """Every theme with its prompts: built-in ones (with any admin changes), then admin-made ones."""
    rows = {row["key"]: row for row in conn.execute("SELECT * FROM image_themes ORDER BY created_at,key").fetchall()}
    themes = []
    for key, base in BUILTIN.items():
        row = rows.pop(key, None)
        theme = {"key": key, **base, "builtin": True, "customized": row is not None, "archived": False}
        if row:
            theme.update({field: row[field] for field in FIELDS}, archived=row["archived"])
        themes.append(theme)
    themes += [{"key": key, **{field: row[field] for field in FIELDS}, "builtin": False, "customized": True,
                "archived": row["archived"]} for key, row in rows.items()]
    return [theme for theme in themes if archived or not theme["archived"]]


def choices(conn):
    """What clients pick from: name and description only, without the prompts."""
    return [{key: theme[key] for key in ("key", "label", "description")} for theme in all_themes(conn, archived=False)]


def get(conn, key):
    """The theme a post uses, or None for no theme. A theme archived later still draws the posts that use it."""
    if not key or key == AUTO:
        return None
    return next((theme for theme in all_themes(conn) if theme["key"] == key), None)


def check(conn, key):
    """A theme someone just chose: it must exist and not be archived. Returns the key to store (None for auto)."""
    if key is None or key == AUTO:
        return key
    theme = get(conn, key)
    if not theme or theme["archived"]:
        raise HTTPException(422, "That image theme isn't available. Choose another one.")
    return key


def writer_note(theme):
    """What the text model is told when it writes image_prompt for a themed post."""
    if not theme:
        return ""
    return (f"The artwork will be drawn in {theme['label']} style. {theme['writer_hint']} "
            "Write image_prompt for that style and don't ask for another style. ").replace("  ", " ")


def slug(label):
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:32] or "theme"
