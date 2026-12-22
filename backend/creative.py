"""Select a design direction and render an advertisement with browser typography."""

import base64
import io
import json
import re
import subprocess
from collections.abc import Mapping

from PIL import ImageOps

from . import core, media


# Feed image sizes each platform shows best: 4:5 portrait on Instagram and Facebook, square on LinkedIn,
# 4:3 for Google Business Profile.
PLATFORM_SIZES = {"instagram": (1080, 1350), "facebook": (1080, 1350), "linkedin": (1200, 1200),
                  "google_business": (1200, 900)}
ASPECT_NAMES = {(1080, 1350): "4:5 portrait", (1200, 1200): "1:1 square", (1200, 900): "4:3 landscape"}


def poster_size(platform, fallback):
    return PLATFORM_SIZES.get(platform, fallback)


DIRECTIONS = {
    "illustrated": "editorial education illustration, crisp graphic shapes, colorful tactile objects, coherent composition",
    "split": "carefully art-directed commercial concept image, one large main subject, asymmetric visual balance",
    "editorial": "editorial campaign photography or high-end editorial illustration, confident crop, controlled lighting",
    "photographic": "authentic editorial commercial photography, natural expressions, believable environment",
    "coaching": "bright education campaign photography, approachable human subject, clear silhouette, natural expression",
    "technology": "modern software campaign artwork, realistic devices with a deliberate screen angle and dimensional lighting",
    "collage": "bold editorial mixed-media visual with paper-cut accents and structured depth, one clearly recognizable subject",
    "corporate": "premium B2B editorial imagery, clean perspective, restrained colors, professional environment",
    "infographic": "clear educational explanatory illustration with a strong visual motif, no annotations or typography",
}
VISUAL_CONTEXT = (
    (r"\b(mathematics|maths|math|geometry|algebra|calculus|trigonometry)\b",
     ("coaching","illustrated","infographic","split","editorial"),
     "mathematics learning, geometric solids, a graph-paper notebook, a drafting compass or a plain set square"),
    (r"\b(hospitals?|healthcare|medical|clinical|clinic)\b",
     ("photographic","corporate","split","technology"),
     "a modern hospital or clinical workspace, medical technology, no readable patient information"),
    (r"\b(crm|sales pipeline|customer relationship management)\b",
     ("technology","corporate","split","collage"),
     "sales and customer management, a workstation with a schematic CRM dashboard and recognizable pipeline columns"),
    (r"\b(programming|coding|python|javascript|java|machine learning|software development)\b",
     ("technology","split","collage","editorial"),
     "a coding workspace, laptop, a structured code editor rendered as abstract syntax marks, technology props"),
    (r"\b(academy|coaching|classes|courses?|tutors?|education|students?)\b",
     ("illustrated","coaching","split","infographic"),
     "an education setting with study materials appropriate to the specific subject"),
)


def visual_context(profile, topic):
    profile_text = " ".join(str(profile.get(key,"")) for key in ("offerings","description","industry","name"))
    # Prefer the topic to a broad business description that might cover several sectors.
    for text in (topic,profile_text):
        for words, choices, scene in VISUAL_CONTEXT:
            if re.search(words,text,re.IGNORECASE):
                return choices, scene
    return ("editorial","corporate","photographic","split","collage"), topic


def choose_direction(profile, topic, preferred=None, used: Mapping[str,int] | None = None):
    choices, _ = visual_context(profile,topic)
    ranked = ([preferred] if preferred in DIRECTIONS else []) + list(choices)
    if not used:
        return ranked[0]
    return min(ranked, key=lambda direction: used.get(direction,0))


def art_prompt(profile, brief, direction, theme=None):
    """The image model's prompt. A theme's style comes first, where diffusion models weigh it most, and replaces
    the direction's own style words, so an anime theme never asks for "editorial photography"."""
    topic = brief.get("topic") or brief.get("headline") or profile["name"]
    _, scene = visual_context(profile,topic)
    subject = brief.get("image_prompt") or f"An original visual about {topic}"
    if theme:
        return (
            f"{theme['prompt']}. {subject}. Visual context: {scene}. "
            f"One focal artwork for a designed advertisement in {theme['label'].lower()} style, subject fully visible, "
            "balanced edges. Artwork only, no finished poster, no captions, no brand marks. No text, letters, numbers "
            "or writing anywhere: boards, books, papers and screens are blank or show simple shapes."
        )
    return (
        f"{subject}. {DIRECTIONS[direction]}. Visual context: {scene}. "
        "One focal artwork for a designed advertisement, subject fully visible, clean forms and balanced edges. "
        "Artwork only, no finished poster, no captions, no brand marks. No text, letters, numbers or writing "
        "anywhere: boards, books, papers and screens are blank or show simple shapes."
    )


def contact_line(profile, cta):
    """The poster's contact line, left out when the call to action already says the same (or gives the number)."""
    contact = profile.get("contact") or profile.get("website") or ""
    plain = lambda text: re.sub(r"[^a-z0-9]", "", text.lower())
    number = re.sub(r"\D", "", contact)[-10:]
    if contact and (plain(contact) in plain(cta) or (len(number) == 10 and number in re.sub(r"\D", "", cta))):
        return ""
    return contact


def art_dimensions(direction):
    if direction in {"coaching","split","corporate"}:
        return 640,896
    if direction in {"illustrated","editorial","infographic"}:
        return 896,704
    return 768,768


def generate_art(profile, brief, cfg, reference=None, *, seed=None, theme=None):
    direction = brief["direction"]
    prompt = art_prompt(profile,brief,direction,theme)
    if cfg.image_mode == "claude":
        from .ai import Claude, GenerationError
        try:
            svg = Claude(cfg).illustration(prompt,*art_dimensions(direction))
        except GenerationError as exc:
            raise media.ImageServiceError(f"Claude artwork failed. {exc}") from exc
        return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode("ascii")
    try:
        return media.ComfyUI(cfg).generate(prompt,reference,dimensions=art_dimensions(direction),seed=seed,
                                           negative=theme["negative"] if theme else "")
    except (ValueError, KeyError, TypeError) as exc:
        raise media.ImageServiceError("ComfyUI returned an invalid artwork response.") from exc


def embedded_image(image):
    if image is None:
        return None
    if isinstance(image,str):  # an SVG data URL drawn by Claude
        return image
    data = io.BytesIO()
    image.save(data,format="PNG")
    return "data:image/png;base64," + base64.b64encode(data.getvalue()).decode("ascii")


FONTS = {"sans": 'Arial,"Helvetica Neue",sans-serif', "serif": 'Georgia,"Times New Roman",serif',
         "rounded": '"Trebuchet MS",Verdana,sans-serif', "condensed": '"Arial Narrow","Roboto Condensed",Impact,sans-serif'}


def poster_pages(details, creative, kit):
    """The profile to print and one brief per image: a single poster, or a carousel's cover and slides."""
    profile = dict(details)
    if not kit.show_contact:
        profile["contact"] = profile["website"] = ""
    brief = dict(creative,page=0)
    # Text typed in the poster editor wins over the brand kit's usual call to action.
    if kit.default_cta and not (creative.get("design") or {}).get("own_cta"):
        brief["call_to_action"] = kit.default_cta
    slides = creative.get("slides") or []
    total = len(slides) + 1
    return profile, [brief] + [
        dict(brief,page=number-1,headline=slide["headline"],supporting_text=slide.get("text",""),
             call_to_action=brief.get("call_to_action","") if number == total else "")
        for number,slide in enumerate(slides,2)]


def poster_layout(profile, brief, *, font="sans", counter=""):
    """Everything on a poster except its size and images. The poster editor starts from this too."""
    topic = brief.get("topic") or profile["name"]
    direction = brief.get("direction")
    if direction not in DIRECTIONS:
        direction = choose_direction(profile,topic)
    changes = brief.get("design") or {}
    contact = changes.get("contact")
    style = changes.get("style")
    if style and changes.get("direction") != direction:
        # Positions and colours were chosen on one layout; they mean nothing on another. The font and anything added stay, and so do removed parts,
        # except the coloured banner, which every layout has its own version of.
        hidden = [part for part in style.get("hidden") or [] if part != "panel"]
        style = {key:value for key,value in (("hidden",hidden),("font",style.get("font")),("images",style.get("images")),("texts",style.get("texts")),("order",style.get("order"))) if value} or None
    return {
        "direction":direction, "name":changes.get("name") or profile["name"], "primary":profile["primary"], "secondary":profile["secondary"],
        "headline":brief.get("headline") or topic,
        "support":brief.get("supporting_text") or "",
        "cta":brief.get("call_to_action") or "",
        "contact":contact_line(profile,brief.get("call_to_action") or "") if contact is None else contact,
        "font":FONTS.get(font,FONTS["sans"]), "counter":counter, "page":brief.get("page",0),
        "design":style,
    }


def restyle(style, wide):
    """A poster's style for another platform's image. Between a wide poster and an upright one the parts sit in
    different places, so where they were moved means nothing there; colours, fonts and added things stay."""
    if not wide:
        return style
    place = {"x","y","size","width"}
    return {**style,"elements":{part:{key:value for key,value in values.items() if key not in place}
                                for part,values in (style.get("elements") or {}).items()}}


def compose(profile, brief, dimensions, artwork, logo=None, *, font="sans", counter="", images=()):
    if artwork is None:
        raise media.ImageServiceError("There is no subject artwork. Connect ComfyUI or upload a reference image.")
    payload = {**poster_layout(profile,brief,font=font,counter=counter), "width":dimensions[0], "height":dimensions[1],
               "art":embedded_image(artwork), "logo":embedded_image(logo),
               "images":[embedded_image(ImageOps.contain(image,(1200,1200)) if max(image.size) > 1200 else image) for image in images]}
    try:
        result = subprocess.run(
            ["node",str(core.ROOT / "frontend/posters/render.mjs")],input=json.dumps(payload).encode(),
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=45,check=True,
        )
        return media.decode_image(result.stdout)
    except subprocess.CalledProcessError as exc:
        message = exc.stderr.decode(errors="replace").strip().splitlines()[:1]
        raise media.ImageServiceError(message[0] if message else "The poster renderer could not render this layout.") from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise media.ImageServiceError("The poster renderer is unavailable. Check Node and Chromium.") from exc
