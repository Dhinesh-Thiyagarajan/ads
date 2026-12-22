import os
import re
from datetime import datetime, timezone
from typing import Annotated, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from .core import PLATFORMS, SECTIONS

Platform = Literal["linkedin", "instagram", "facebook", "google_business"]

CreativeDirection = Literal[
    "illustrated", "split", "editorial", "photographic", "coaching",
    "technology", "collage", "corporate", "infographic",
]
# An image theme's key (backend/themes.py), or "auto" for no theme. The server checks that it exists.
ThemeKey = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_-]{2,40}$")]



class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Login(Input):
    email: str = Field(min_length=3, max_length=254)
    password: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(min_length=1, max_length=256)
    # Six-digit code from an authenticator app, for accounts with two-factor sign-in turned on.
    code: str | None = Field(default=None, max_length=10)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value):
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter an email address.")
        return value.lower()


class TwoFactorCode(Input):
    code: str = Field(min_length=6, max_length=10)


class Register(Login):
    password: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(min_length=12, max_length=256)
    name: str = Field(min_length=1, max_length=120)


class Profile(Input):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=10, max_length=2500)
    industry: str = Field(default="", max_length=120)
    website: str = Field(default="", max_length=300)
    offerings: str = Field(default="", max_length=2500)
    audience: str = Field(min_length=3, max_length=600)
    location: str = Field(default="", max_length=180)
    contact: str = Field(default="", max_length=200)
    voice: str = Field(default="Professional and friendly", max_length=200)
    language: str = Field(default="English", max_length=80)
    primary: str = Field(default="#a1432c", pattern=r"^#[0-9a-fA-F]{6}$")
    secondary: str = Field(default="#f6e7db", pattern=r"^#[0-9a-fA-F]{6}$")
    goals: str = Field(min_length=3, max_length=1000)
    verified_claims: str = Field(default="", max_length=2200)
    platforms: list[Platform] = Field(default_factory=lambda: list(PLATFORMS), min_length=1, max_length=4)

    @field_validator("platforms")
    @classmethod
    def unique_platforms(cls, value):
        return list(dict.fromkeys(value))


def endpoint(value, service):
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Use a valid HTTP or HTTPS service URL without credentials.")
    if parsed.query or parsed.fragment:
        raise ValueError("Service URLs cannot include a query or fragment.")
    supplied = os.getenv(f"{service}_BASE_URL", "").rstrip("/")
    if value.rstrip("/") == supplied and supplied:
        return supplied
    if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("Remote services must be explicitly configured in the server environment.")
    # Fix service ports to server configuration. This also avoids probing other local applications.
    default_port = {"OLLAMA": 11434, "COMFYUI": 8188, "MODEL_SERVER": 8000}[service]
    if parsed.port != default_port or parsed.path not in ("", "/", "/v1"):
        raise ValueError(f"Use the local {service} service on port {default_port} or its configured server URL.")
    return value.rstrip("/")


class AIConfig(Input):
    ollama_url: str = Field(default_factory=lambda: os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"))
    model: str = Field(default_factory=lambda: os.getenv("OLLAMA_MODEL", "qwen3:4b-instruct-2507-q4_K_M"),
                       pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,99}$")
    # "server" is any OpenAI-compatible open-model server: vLLM or SGLang on your GPU, or a hosted provider.
    text_engine: Literal["ollama", "server", "claude"] = Field(
        default_factory=lambda: os.getenv("TEXT_ENGINE", "ollama") if os.getenv("TEXT_ENGINE") in {"server", "claude"} else "ollama")
    server_url: str = Field(default_factory=lambda: os.getenv("MODEL_SERVER_BASE_URL") or "http://127.0.0.1:8000")
    # The base model, or a company's LoRA adapter name when the server serves adapters.
    server_model: str = Field(default_factory=lambda: os.getenv("MODEL_SERVER_MODEL") or "Qwen/Qwen3.8-27B-FP8",
                              pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:/@-]{0,159}$")
    claude_model: str = Field(default_factory=lambda: os.getenv("CLAUDE_MODEL", "sonnet"),
                              pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._\[\]-]{0,79}$")
    image_mode: Literal["template", "comfyui", "claude"] = Field(
        default_factory=lambda: os.getenv("IMAGE_ENGINE", "comfyui")
        if os.getenv("IMAGE_ENGINE", "comfyui") in {"template", "comfyui", "claude"} else "comfyui")
    image_url: str = Field(default_factory=lambda: os.getenv("COMFYUI_BASE_URL", "http://127.0.0.1:8188"))
    image_family: Literal["sdxl", "qwen_image", "z_image"] = Field(
        default_factory=lambda: os.getenv("COMFYUI_FAMILY", "sdxl")
        if os.getenv("COMFYUI_FAMILY", "sdxl") in {"sdxl", "qwen_image", "z_image"} else "sdxl")
    # Empty means the family's standard ComfyUI file name (see media.FAMILIES).
    image_text_encoder: str = Field(default="", max_length=160)
    image_vae: str = Field(default="", max_length=160)
    image_model: str = Field(default_factory=lambda: os.getenv("COMFYUI_MODEL", "sd_xl_base_1.0.safetensors"),
                             min_length=1, max_length=160)
    width: int = Field(default=1024, ge=384, le=1200)
    height: int = Field(default=1024, ge=384, le=1350)
    timeout: int = Field(default=600, ge=20, le=600)  # an upper bound; slow local models need the room
    steps: int = Field(default=18, ge=4, le=60)
    image_timeout: int = Field(default=600, ge=30, le=1800)
    reference_strength: float = Field(default=.28, ge=.10, le=.65)
    temperature: float = Field(default=.65, ge=0, le=1.5)
    frequency: Literal["off","daily","three_weekly","weekly","custom"] = "weekly"
    custom_days: list[int] = Field(default_factory=lambda: [0, 2, 4], max_length=7)
    run_hour: int = Field(default=9, ge=0, le=23)
    batch_size: int = Field(default=5, ge=1, le=14)
    # Every Nth planned post becomes a carousel of 3 to 6 slides (0 turns carousels off).
    carousel_every: int = Field(default=0, ge=0, le=10)

    @field_validator("ollama_url", "image_url", "server_url")
    @classmethod
    def valid_endpoint(cls, value, info):
        return endpoint(value, {"ollama_url": "OLLAMA", "image_url": "COMFYUI", "server_url": "MODEL_SERVER"}[info.field_name])

    @field_validator("custom_days")
    @classmethod
    def valid_days(cls, value):
        if not value or min(value) < 0 or max(value) > 6:
            raise ValueError("Select one or more weekdays (Monday is 0).")
        return sorted(set(value))


class Settings(Input):
    timezone: str = "Asia/Kolkata"
    notifications: bool = True

    @field_validator("timezone")
    @classmethod
    def valid_zone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Enter a valid IANA timezone.") from exc
        return value


class Member(Input):
    email: str = Field(min_length=3, max_length=254)
    name: str = Field(default="", max_length=120)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value):
        return Login.valid_email(value)


class ClientCreate(Input):
    company: str = Field(min_length=2, max_length=120)
    owner_name: str = Field(min_length=1, max_length=120)
    owner_email: str = Field(min_length=3, max_length=254)
    pack: Literal["basic", "max"]

    @field_validator("owner_email")
    @classmethod
    def valid_email(cls, value):
        return Login.valid_email(value)


class ClientUpdate(Input):
    pack: Literal["basic", "max"] | None = None
    status: Literal["active", "suspended"] | None = None
    learning_every_posts: int | None = Field(default=None, ge=3, le=50)


class Sections(Input):
    hidden: list[Literal[SECTIONS]] = Field(default_factory=list, max_length=len(SECTIONS))

    @field_validator("hidden")
    @classmethod
    def unique(cls, value):
        return list(dict.fromkeys(value))


class LinkToken(Input):
    token: str = Field(min_length=20, max_length=200)


class SetupPassword(LinkToken):
    password: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(min_length=12, max_length=256)


class Plan(Input):
    days: int = Field(default=7, ge=1, le=31)
    count: int = Field(default=5, ge=1, le=14)
    # Art style for this plan's images. None: the brand kit's default theme.
    theme: ThemeKey | None = None


class PostEdit(Input):
    revision: int = Field(ge=1)
    topic: str = Field(min_length=3, max_length=180)
    caption: str = Field(max_length=5000)
    hashtags: list[str] = Field(max_length=25)
    media_ids: list[int] = Field(max_length=10)
    account_id: int | None = None
    scheduled_at: datetime | None = None
    headline: str = Field(default="", max_length=94)
    call_to_action: str = Field(default="", max_length=110)
    image_prompt: str = Field(default="", max_length=800)
    supporting_text: str | None = Field(default=None, max_length=240)
    direction: CreativeDirection | Literal["auto"] | None = None

    @field_validator("hashtags")
    @classmethod
    def normalize_tags(cls, value):
        tags = ["#" + tag.strip().lstrip("#") for tag in value]
        if any(not re.fullmatch(r"#[\w]{1,48}", tag) for tag in tags):
            raise ValueError("Use letters, digits or underscores in hashtags.")
        return list(dict.fromkeys(tags))

    @field_validator("scheduled_at")
    @classmethod
    def normalize_time(cls, value):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Include the publishing timezone offset.")
        return value.astimezone(timezone.utc)


class Revision(Input):
    revision: int = Field(ge=1)


class Decision(Revision):
    # Why a draft was rejected; recent reasons are given to refinement.
    reason: str = Field(default="", max_length=500)


class Regenerate(Revision):
    # What to change, in the client's words ("make it shorter", "mention the weekend batch").
    instructions: str = Field(default="", max_length=500)
    # A new image theme for this post ("auto" for none). None keeps the post's theme.
    theme: ThemeKey | None = None


class ImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    months: int = Field(default=6, ge=1, le=12)


class Reschedule(Revision):
    scheduled_at: datetime


HexColor = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]


# Fonts of the poster editor. Mirrors fontChoices in frontend/posters/poster.mjs.
PosterFont = Literal["arial", "verdana", "trebuchet", "georgia", "times", "courier", "impact", "inter", "roboto", "open-sans",
                     "montserrat", "poppins", "lato", "raleway", "nunito", "oswald", "bebas-neue", "playfair-display",
                     "merriweather", "lora", "dancing-script", "pacifico", "noto-sans", "noto-serif", "anek", "baloo"]


class PosterElement(Input):
    """How one part of a poster differs from its layout. x and y move it, in % of the poster's width and height."""
    x: float = Field(default=0, ge=-100, le=100)
    y: float = Field(default=0, ge=-100, le=100)
    size: float = Field(default=1, ge=.3, le=4)
    width: float | None = Field(default=None, ge=15, le=100)
    color: HexColor | None = None
    fill: HexColor | None = None
    font: PosterFont | None = None
    shadow: bool = False  # behind the text, to read it on a photo
    locked: bool = False  # the editor doesn't let it be moved by accident
    # The main picture inside its frame: how far it is zoomed in, and which point (in %) stays in view.
    zoom: float | None = Field(default=None, ge=1, le=4)
    focus_x: float | None = Field(default=None, ge=0, le=100)
    focus_y: float | None = Field(default=None, ge=0, le=100)


class PosterExtra(Input):
    """Something added to a poster. x and y move it from the middle, in % of the poster's width and height."""
    x: float = Field(default=0, ge=-100, le=100)
    y: float = Field(default=0, ge=-100, le=100)
    size: float = Field(default=1, ge=.3, le=4)
    rotate: float = Field(default=0, ge=-180, le=180)
    behind: bool = False  # behind the text, instead of in front of everything
    layer: int = Field(default=0, ge=0, le=30)  # higher ones cover lower ones
    locked: bool = False
    # The images of a carousel it is on, from 0. None: all of them.
    pages: list[Annotated[int, Field(ge=0, le=19)]] | None = Field(default=None, min_length=1, max_length=20)


class PosterImage(PosterExtra):
    media_id: int = Field(ge=1)
    round: float = Field(default=0, ge=0, le=50)


class PosterText(PosterExtra):
    text: str = Field(min_length=1, max_length=160)
    shape: Literal["plain", "pill", "box", "circle", "burst"] = "plain"
    width: float | None = Field(default=None, ge=5, le=100)
    color: HexColor | None = None
    fill: HexColor | None = None
    font: PosterFont | None = None
    shadow: bool = False


class PosterDesign(Input):
    # Parts taken off the poster. "mark" is the logo picture, "art" the main picture and "panel" the coloured banner.
    hidden: list[Literal["mark", "name", "headline", "support", "cta", "contact", "art", "panel"]] = Field(
        default_factory=list, max_length=8)
    background: HexColor | None = None
    panel: HexColor | None = None
    font: PosterFont | None = None
    elements: dict[Literal["logo", "headline", "support", "cta", "contact", "art", "panel"], PosterElement] = Field(default_factory=dict)
    images: list[PosterImage] = Field(default_factory=list, max_length=8)
    texts: list[PosterText] = Field(default_factory=list, max_length=8)
    # What covers what, from the bottom up. "copy" is the headline and supporting text, "footer" the button and contact
    # line. None: the layout's order, with added things in front of it or behind the text.
    order: list[Annotated[str, Field(pattern=r"^(panel|art|copy|logo|footer|(image|text)-[0-7])$")]] | None = Field(default=None, max_length=21)


class PosterPage(Input):
    headline: str = Field(min_length=1, max_length=94)
    support: str = Field(default="", max_length=240)


class PosterEdit(Revision):
    """Changes made in the poster editor. One page per image; the design applies to every page."""
    pages: list[PosterPage] = Field(min_length=1, max_length=20)
    cta: str = Field(default="", max_length=110)
    # None keeps the business profile's name and contact line.
    name: str | None = Field(default=None, min_length=1, max_length=120)
    contact: str | None = Field(default=None, max_length=200)
    design: PosterDesign = Field(default_factory=PosterDesign)
    direction: CreativeDirection | None = None  # another layout; None keeps the current one
    # Another main picture, or a logo for this poster only. None keeps the current picture and the brand's logo.
    art_id: int | None = Field(default=None, ge=1)
    logo_id: int | None = Field(default=None, ge=1)


class PosterTemplate(Input):
    """A poster's look, saved to use on other posts. Saving under a name that exists replaces that template."""
    name: str = Field(min_length=1, max_length=60)
    direction: CreativeDirection
    logo_id: int | None = Field(default=None, ge=1)
    design: PosterDesign


class PosterCopy(Revision):
    platforms: list[Platform] = Field(min_length=1, max_length=3)


class PostRef(Revision):
    id: int = Field(ge=1)


class BulkDecision(Input):
    decision: Literal["approve", "reject"]
    posts: list[PostRef] = Field(min_length=1, max_length=50)
    reason: str = Field(default="", max_length=500)


class ReviewDecision(Input):
    token: str = Field(min_length=20, max_length=100)
    post_id: int = Field(ge=1)
    revision: int = Field(ge=1)
    decision: Literal["approve", "reject", "change"]
    reason: str = Field(default="", max_length=500)


class WhatsApp(Input):
    whatsapp: str = Field(default="", max_length=20)
    whatsapp_alerts: bool = False

    @field_validator("whatsapp")
    @classmethod
    def phone(cls, value):
        digits = re.sub(r"[\s()-]", "", value)
        if digits and not re.fullmatch(r"\+?\d{10,15}", digits):
            raise ValueError("enter a mobile number with country code, such as +91 98765 43210")
        if digits and not digits.startswith("+"):
            digits = "+91" + digits[-10:] if len(digits) == 10 else "+" + digits
        return digits


class BrandKit(Input):
    # Poster typefaces that every rendering server has, so nothing needs installing.
    font: Literal["sans", "serif", "rounded", "condensed"] = "sans"
    # Where poster artwork comes from: AI images, the client's photo library (AI when it is empty), or half and half.
    artwork: Literal["ai", "library", "mixed"] = "ai"
    default_cta: str = Field(default="", max_length=60)
    show_contact: bool = True
    # Image theme for new posts when a plan doesn't choose one; "auto" lets each design direction set the style.
    theme: ThemeKey = "auto"


class ImageTheme(Input):
    """An admin-made image theme, or new prompts for a built-in one."""
    label: str = Field(min_length=2, max_length=60)
    description: str = Field(default="", max_length=200)
    # Style words for the image model; they lead the artwork prompt.
    prompt: str = Field(min_length=10, max_length=600)
    # What to keep out of the image, added to the usual list (text, watermarks…). Ignored by Z-Image Turbo.
    negative: str = Field(default="", max_length=400)
    # How the text model should describe the artwork so it suits this style.
    writer_hint: str = Field(default="", max_length=300)
    archived: bool = False


class MediaLabel(Input):
    label: str = Field(default="", max_length=120)
    archived: bool = False


class Choice(Input):
    choice: int = Field(ge=0, le=499)


COMMENT_CATEGORIES = ("doubt", "registration", "pricing", "complaint", "praise", "spam", "other")
CommentCategory = Literal["doubt", "registration", "pricing", "complaint", "praise", "spam", "other"]


class GrowthSettings(Input):
    auto_reply: bool = True
    # Only these categories are answered without review. Everything else waits for approval.
    auto_reply_categories: list[Literal["doubt", "praise"]] = Field(default_factory=lambda: ["praise", "doubt"], max_length=2)
    min_confidence: float = Field(default=.75, ge=.5, le=1)
    max_auto_replies_per_hour: int = Field(default=20, ge=0, le=200)
    comment_sync_minutes: int = Field(default=10, ge=5, le=240)
    comment_window_days: int = Field(default=14, ge=1, le=60)
    learning_enabled: bool = True
    # Refine after this many new posts that are old enough to have settled engagement.
    learning_every_posts: int = Field(default=10, ge=3, le=50)
    # 0 disables paid promotion until the owner sets a cap.
    ads_monthly_cap: float = Field(default=0, ge=0, le=10_000_000)
    ads_max_daily_budget: float = Field(default=0, ge=0, le=1_000_000)
    # Auto budget: Meta ads share the month's budget, which follows reach (growth.rebalance_pools).
    ads_auto_budget: bool = False
    # Suggest the best organic posts to boost each week; nothing spends until the owner approves.
    ads_suggest: bool = True
    # A fair test before an ad can be paused for weak reach: this much spend and this many days live.
    ads_test_spend: float = Field(default=400, ge=50, le=1_000_000)
    ads_test_days: int = Field(default=3, ge=1, le=14)
    # Pause an ad that reaches fewer than this share of the best ad's people per rupee.
    ads_pause_ratio: float = Field(default=.5, ge=.2, le=.9)

    @field_validator("auto_reply_categories")
    @classmethod
    def unique_categories(cls, value):
        return list(dict.fromkeys(value))


class Audience(Input):
    countries: list[str] = Field(default_factory=lambda: ["IN"], min_length=1, max_length=10)
    age_min: int = Field(default=18, ge=18, le=65)
    age_max: int = Field(default=65, ge=18, le=65)
    locations: list[str] = Field(default_factory=list, max_length=10)
    keywords: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("countries")
    @classmethod
    def country_codes(cls, value):
        codes = [item.strip().upper() for item in value]
        if any(not re.fullmatch(r"[A-Z]{2}", code) for code in codes):
            raise ValueError("Use two-letter country codes such as IN or US.")
        return list(dict.fromkeys(codes))

    @field_validator("locations", "keywords")
    @classmethod
    def short_terms(cls, value):
        terms = [item.strip() for item in value if item.strip()]
        if any(len(term) > 80 for term in terms):
            raise ValueError("Keep each location or keyword under 80 characters.")
        return list(dict.fromkeys(terms))


class AdCopyInput(Input):
    primary_text: str = Field(default="", max_length=2000)
    headline: str = Field(default="", max_length=255)
    description: str = Field(default="", max_length=255)
    link: str = Field(default="", max_length=500)
    call_to_action: Literal["LEARN_MORE", "SIGN_UP", "CONTACT_US", "APPLY_NOW", "BOOK_NOW", "GET_QUOTE"] = "LEARN_MORE"
    headlines: list[Annotated[str, StringConstraints(max_length=30)]] = Field(default_factory=list, max_length=15)
    descriptions: list[Annotated[str, StringConstraints(max_length=90)]] = Field(default_factory=list, max_length=4)

    @field_validator("link")
    @classmethod
    def https_link(cls, value):
        if value and urlsplit(value).scheme not in {"https", "http"}:
            raise ValueError("Use a full website address beginning with https://.")
        return value


class CampaignDraft(Input):
    post_id: int
    ad_account_id: int
    objective: Literal["traffic", "engagement", "search", "reach"] = "traffic"
    # Ignored for ads in the auto budget, which share the month's budget.
    daily_budget: float = Field(default=0, ge=0, le=1_000_000)
    days: int = Field(default=7, ge=1, le=90)
    start_at: datetime | None = None
    audience: Audience = Field(default_factory=Audience)
    link: str = Field(default="", max_length=500)


class CampaignEdit(Input):
    revision: int = Field(ge=1)
    daily_budget: float = Field(default=0, ge=0, le=1_000_000)
    days: int = Field(ge=1, le=90)
    start_at: datetime
    audience: Audience
    copy_: AdCopyInput = Field(alias="copy")

    @field_validator("start_at")
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None:
            raise ValueError("Include the timezone offset.")
        return value.astimezone(timezone.utc)


class ReplyDecision(Input):
    reply: str = Field(default="", max_length=1000)


class TestComment(Input):
    post_id: int
    message: str = Field(min_length=1, max_length=1000)
    author: str = Field(default="Test visitor", min_length=1, max_length=80)


class GuidanceEdit(Input):
    guidance: str = Field(max_length=3000)
