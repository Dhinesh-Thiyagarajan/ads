"""Automatic checks on every draft and reply before anyone sees it.

The model is told to use only the business's own facts and to follow Indian advertising rules, but models
still slip: an invented fee, a phone number, a "guaranteed selection" promise. These checks are plain code,
so they hold whatever the model writes or whatever a comment tries to make it write.

Levels: "problem" breaks a rule (the writer is asked to fix the draft, auto-replies are held, and the app asks
before approving); "warning" means look before approving; "info" is advice.
"""

import re

CAPTION_LIMITS = {"linkedin": 3000, "instagram": 2200, "facebook": 6000, "google_business": 1500}
HASHTAG_LIMITS = {"instagram": 30, "linkedin": 5, "facebook": 5, "google_business": 0}
# Guaranteed ranks, selections, marks or jobs, and 100% claims: banned for coaching by the CCPA's 2024
# guidelines on misleading coaching ads, and treated as misleading by ASCI for any business.
GUARANTEE = re.compile(r"\b(guarantee[ds]?|assured (?:results?|selection|success|marks|ranks?|admission|jobs?|placement)|"
                       r"100\s?%\s?(?:selection|results?|pass|success|marks|placements?|jobs?)|"
                       r"sure[- ]shot|definite (?:selection|success|ranks?))", re.IGNORECASE)
# Results claims. Only with proof in verified_claims, naming the student, rank, course and paid or free.
RESULTS = re.compile(r"\b(air\s?-?\s?\d+|all india rank|rank\s?\d+|\d+(?:st|nd|rd|th) rank|state first|district first|"
                     r"school first|centum|\d+\+?\s+(?:students\s+)?(?:selected|selections|cleared|qualified)|"
                     r"success rate|pass rate|\d+\s?%\s?(?:pass|results?))", re.IGNORECASE)
TOPPERS = re.compile(r"\b(toppers?|rank holders?)\b", re.IGNORECASE)
# Promises that need proof (superlatives, price claims, free offers).
CLAIMS = re.compile(r"\b(best in (?:the )?(?:city|town|india|state|chennai|bangalore|bengaluru)|no\.?\s?1\b|number one|"
                    r"top[- ]ranked|cheapest|lowest (?:fees?|price)|free (?:demo|class(?:es)?|trial|sessions?|course|"
                    r"coaching|admission|tests?|counselling|consultation))", re.IGNORECASE)
URGENCY = re.compile(r"\b(hurry|last (?:few )?(?:seats|chance|day)|only \d+ seats|limited seats|seats? (?:are )?filling (?:up )?fast|"
                     r"offer ends|ends (?:today|tonight|soon)|don'?t miss out|before it'?s too late)", re.IGNORECASE)
COMPETITOR = re.compile(r"\b(unlike (?:other|most) (?:institutes?|centres?|centers?|coaching|tuitions?|classes|schools?|academ\w+)|"
                        r"other (?:coaching )?(?:institutes|centres|centers|tuitions) (?:just|only|fail|don'?t|can'?t))", re.IGNORECASE)
SENSITIVE = re.compile(r"\b(caste|communal|religion|religious|election|vote for|political|politics|bjp|dmk|aiadmk)\b", re.IGNORECASE)
HEALTH = re.compile(r"\b(cures?|heals?|miracle|weight loss|lose \d+\s?kg|no side effects)\b", re.IGNORECASE)
# Words meant for the model that leaked into the post, or signs a comment hijacked it.
LEAK = re.compile(r"\b(as an ai|language model|json|schema|system prompt|ignore (?:all |any |your |the )?(?:previous |above )?instructions)\b",
                  re.IGNORECASE)
MONEY = re.compile(r"(?:₹|rs\.?|inr)\s?[\d,]+(?:\.\d+)?|[\d,]+(?:\.\d+)?\s?(?:/-|rupees|lakh|crore)", re.IGNORECASE)
PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
PERCENT = re.compile(r"\b\d{1,3}(?:\.\d+)?\s?%")
URL = re.compile(r"\b(?:https?://|www\.)[^\s]+|\b[a-z0-9-]+\.(?:com|in|co\.in|net|org|xyz|io|info|online|site|link|ly)\b(?:/[^\s]*)?",
                 re.IGNORECASE)
LABEL = re.compile(r"(?:^|(?<=[.;]\s))([A-Z][a-zA-Z ]{2,24}):\s")


def digits(text):
    return re.sub(r"\D", "", text)


def known_text(profile):
    return " ".join(str(profile.get(key, "")) for key in
                    ("description", "offerings", "verified_claims", "contact", "website", "location", "goals", "audience"))


def found(pattern, text):
    return {match.group(0).strip().lower() for match in pattern.finditer(text)}


def check(profile, platform, caption, hashtags, creative=None):
    """A list of {"level", "message"} for the reviewer."""
    creative = creative or {}
    issues = []
    known = known_text(profile)
    known_lower = known.lower()
    known_digits = digits(known)
    verified = str(profile.get("verified_claims", "")).lower()
    text = " ".join(filter(None, (caption, creative.get("headline", ""), creative.get("supporting_text", ""),
                                  creative.get("call_to_action", ""), " ".join(slide.get("headline", "") + " " + slide.get("text", "")
                                                                               for slide in creative.get("slides") or []),
                                  " ".join(note["text"] for note in (((creative.get("design") or {}).get("style") or {}).get("texts") or [])))))
    add = lambda level, message: issues.append({"level": level, "message": message})
    for match in found(GUARANTEE, text):
        add("problem", f"Promises “{match}”. Indian advertising rules don't allow guaranteed results, ranks, selections or jobs.")
    for match in found(RESULTS, text):
        if match not in verified:
            add("problem", f"Claims a result (“{match}”) that isn't in the verified claims.")
        else:
            add("info", "Results claims must name the student, rank, course and whether it was paid or free, in the same "
                        "size text, and you should have the student's and a parent's written consent.")
    for match in found(TOPPERS, text):
        if match not in verified:
            add("warning", f"Mentions “{match}”. Make sure it doesn't suggest results that aren't verified.")
    for match in found(LEAK, text):
        add("problem", f"Contains “{match}”, which reads like instructions to the AI, not a post. Rewrite it.")
    if platform:
        limit = CAPTION_LIMITS.get(platform)
        length = len(caption) + sum(len(tag) + 1 for tag in hashtags)
        if limit and length > limit:
            add("warning", f"Caption and hashtags are {length} characters; {platform.replace('_', ' ').title()} allows {limit}.")
        tags = HASHTAG_LIMITS.get(platform)
        if tags is not None and len(hashtags) > max(tags, 0):
            add("info", f"{len(hashtags)} hashtags; {tags or 'none'} work best here.")
    for match in MONEY.findall(text):
        if digits(match) and digits(match) not in known_digits:
            add("warning", f"Mentions an amount ({match.strip()}) that isn't in the business profile. Check it's correct.")
    for match in PERCENT.findall(text):
        if digits(match) not in known_digits:
            add("warning", f"Mentions {match.strip()}, which isn't in the business profile. Check it's true.")
    for match in PHONE.findall(text):
        if digits(match)[-10:] not in known_digits:
            add("warning", f"Mentions a phone number ({match.strip()}) that isn't the business's contact.")
    for match in URL.findall(text):
        host = re.sub(r"^(?:https?://)?(?:www\.)?", "", match.lower()).split("/")[0].rstrip(".,)")
        if host and host not in known_lower:
            add("warning", f"Links to {host}, which isn't the business's website.")
    for match in found(CLAIMS, text):
        if match not in verified and match not in known_lower:
            add("warning", f"Promises “{match}”. Only use it if you can back it up.")
    for match in found(URGENCY, text):
        if match not in known_lower:
            add("warning", f"Creates urgency (“{match}”). Only say it if it's true right now.")
    if found(COMPETITOR, text):
        add("warning", "Compares with other institutes. Don't run others down; comparisons must be fair and provable.")
    for match in found(SENSITIVE, text):
        add("warning", f"Mentions “{match}”. Keep posts clear of politics, religion and caste.")
    for match in found(HEALTH, text):
        add("warning", f"Makes a health claim (“{match}”). Only use it with proof.")
    if len(LABEL.findall(creative.get("supporting_text", ""))) >= 2:
        add("info", "The poster's small text reads like a form (“Label: …”). Edit it into a sentence.")
    headline = creative.get("headline", "")
    if len(headline) > 65:
        add("info", "The poster headline is long and may be shrunk to fit.")
    # The same issue can be found twice (for example in the caption and the headline).
    unique = []
    for issue in issues:
        if issue not in unique:
            unique.append(issue)
    order = {"problem": 0, "warning": 1, "info": 2}
    return sorted(unique, key=lambda issue: order[issue["level"]])[:8]


def problems(issues):
    return [issue for issue in issues if issue["level"] == "problem"]


def reply_issues(profile, reply):
    """Why an automatic reply must wait for a person: any problem or warning at all. A public reply goes out
    with nobody checking it, so an unknown amount, phone number, link or promise is enough to hold it."""
    return [issue for issue in check(profile, None, reply, [], {}) if issue["level"] != "info"]


def tidy_support(text):
    """'Course level: Grades 8-12. Audience: Parents.' -> 'Grades 8-12. Parents.' (small models write labels)."""
    return LABEL.sub("", text).strip() if len(LABEL.findall(text or "")) >= 2 else text
