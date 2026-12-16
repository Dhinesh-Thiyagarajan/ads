"""Automatic checks on every draft before a person reviews it.

The model is told to use only the business's own facts, but smaller models still slip: an invented fee,
a phone number, a "guaranteed results" promise. These checks catch the common cases and show them as
warnings in the approval queue. They never block approval; the owner decides.
"""

import re

CAPTION_LIMITS = {"linkedin": 3000, "instagram": 2200, "facebook": 6000, "google_business": 1500}
HASHTAG_LIMITS = {"instagram": 30, "linkedin": 5, "facebook": 5, "google_business": 0}
# Promises that need proof, which advertising rules in India (ASCI) and the platforms frown on.
CLAIMS = re.compile(r"\b(guarantee[ds]?|100\s?%|assured|best in (?:the )?(?:city|town|india|state)|no\.?\s?1|number one|"
                    r"top[- ]ranked|cheapest|lowest (?:fees?|price)|free\b)", re.IGNORECASE)
MONEY = re.compile(r"(?:₹|rs\.?|inr)\s?[\d,]+(?:\.\d+)?|[\d,]+(?:\.\d+)?\s?(?:/-|rupees|lakh|crore)", re.IGNORECASE)
PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
PERCENT = re.compile(r"\b\d{1,3}(?:\.\d+)?\s?%")
URL = re.compile(r"\b(?:https?://|www\.)[^\s]+", re.IGNORECASE)


def digits(text):
    return re.sub(r"\D", "", text)


def known_text(profile):
    return " ".join(str(profile.get(key, "")) for key in
                    ("description", "offerings", "verified_claims", "contact", "website", "location", "goals", "audience"))


def check(profile, platform, caption, hashtags, creative=None):
    """A list of {"level", "message"} for the reviewer. "warning" means look before approving."""
    creative = creative or {}
    issues = []
    known = known_text(profile)
    known_digits = digits(known)
    text = " ".join(filter(None, (caption, creative.get("headline", ""), creative.get("supporting_text", ""),
                                  creative.get("call_to_action", ""))))
    limit = CAPTION_LIMITS.get(platform)
    length = len(caption) + sum(len(tag) + 1 for tag in hashtags)
    if limit and length > limit:
        issues.append({"level": "warning", "message": f"Caption and hashtags are {length} characters; {platform.replace('_', ' ').title()} allows {limit}."})
    tags = HASHTAG_LIMITS.get(platform)
    if tags is not None and len(hashtags) > max(tags, 0):
        issues.append({"level": "info", "message": f"{len(hashtags)} hashtags; {tags or 'none'} work best here."})
    for match in MONEY.findall(text):
        if digits(match) and digits(match) not in known_digits:
            issues.append({"level": "warning", "message": f"Mentions an amount ({match.strip()}) that isn't in the business profile. Check it's correct."})
    for match in PERCENT.findall(text):
        if digits(match) not in known_digits:
            issues.append({"level": "warning", "message": f"Mentions {match.strip()}, which isn't in the business profile. Check it's true."})
    for match in PHONE.findall(text):
        if digits(match)[-10:] not in known_digits:
            issues.append({"level": "warning", "message": f"Mentions a phone number ({match.strip()}) that isn't the business's contact."})
    for match in URL.findall(text):
        host = re.sub(r"^(?:https?://)?(?:www\.)?", "", match.lower()).split("/")[0].rstrip(".,)")
        if host and host not in known.lower():
            issues.append({"level": "warning", "message": f"Links to {host}, which isn't the business's website."})
    verified = str(profile.get("verified_claims", "")).lower()
    for match in {m.lower() for m in CLAIMS.findall(text)}:
        if match not in verified:
            issues.append({"level": "warning", "message": f"Promises “{match}”. Only use it if you can back it up."})
    headline = creative.get("headline", "")
    if len(headline) > 65:
        issues.append({"level": "info", "message": "The poster headline is long and may be shrunk to fit."})
    # The same issue can be found twice (for example in the caption and the headline).
    unique = []
    for issue in issues:
        if issue not in unique:
            unique.append(issue)
    return unique[:8]
