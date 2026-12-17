"""Content lint for everything that is not a video: blog HTML, email text, profile text, worksheets.
Usage: python content_lint.py PATH [PATH ...]   (files or folders; .html .md .txt)
Errors (exit 1): placeholders, promises of things that are not published yet (worksheet, printable, 'link below' ...), hype/AI-ism phrases, exclamation marks, emoji, broken local links,
missing title/description/alt, medical or IQ claims, unlabeled affiliate links, sentences over 30 words.
Warnings (printed, exit 0): em dashes over 2 per page, 'not just X but Y' frames, long sentences over 22 words."""
import os, re, sys, html as H

PHRASES = [  # typical AI-written wording
    r"mind[- ]?blowing", r"amazing", r"incredible", r"unlock", r"unleash", r"dive (in|into|deep)", r"delve", r"tapestry",
    r"realm", r"in conclusion", r"game[- ]?chang", r"buckle up", r"testament", r"navigate the", r"are you ready",
    r"you won'?t believe", r"jaw[- ]?dropping", r"ultimate", r"revolutionary", r"in today'?s (fast|digital|world)",
    r"whether you'?re", r"seamless", r"elevate", r"leverage", r"journey", r"landscape", r"foster", r"crucial",
    r"moreover", r"furthermore", r"it'?s worth noting", r"let'?s (explore|dive|take)", r"imagine (a|if|this)",
    r"embark", r"captivating", r"fascinating", r"stunning", r"harness", r"cutting[- ]edge", r"world of",
    r"look no further", r"take (it|things) to the next level", r"hope this helps", r"as an ai", r"i hope you",
    r"sign up now", r"don'?t miss out", r"limited time", r"click here",
]
CLAIMS = [  # medical / ability claims we never make
    r"\biq\b(?! test)", r"genius", r"boost (your )?(brain|memory|iq)", r"cure", r"diagnos", r"treat(s|ment)", r"clinically proven",
    r"scientists (prove|proved|say)", r"guaranteed", r"100 ?%",
]
# Promises we cannot keep yet. A page, profile or script that points to something that does not exist is a misleading claim
# (platform and ad-network reviewers read it that way). Remove an entry here ONLY when the thing is really published.
PROMISES = [r"worksheets?", r"printables?|printable", r"coming soon", r"\b(is|are) (still )?planned\b", r"link below", r"with (a|the) diagrams?", r"diagrams? (are|is) (in|on|available)", r"downloadable|free (pdf|download)"]
SHOP_RX = re.compile(r"<!--shop-->.*?<!--/shop-->", re.S)
PH = re.compile(r"(\bTODO\b|\bFIXME\b|lorem ipsum|\{[a-z_]+\}|\[[A-Z_ ]{3,}\]|<<|\bXXX\b|your[- ]name here|example\.(com|org))", re.I)
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐✅]")
AFF = re.compile(r"(amzn\.to|amazon\.[a-z.]+/[^\"' ]*tag=|[?&](ref|aff|affiliate)=)", re.I)
NOTJUST = re.compile(r"\bnot (just|only|merely)\b.{0,60}\bbut\b|\bit'?s not\b.{0,40}\bit'?s\b", re.I)


def text_of(raw):
    t = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    t = re.sub(r"(?s)<!--.*?-->", " ", t)
    t = re.sub(r"(?is)<head.*?</head>", " ", t)
    t = re.sub(r"(?i)</?(p|div|li|ul|ol|h[1-6]|header|footer|nav|section|article|main|br|tr|td|th|figure|figcaption|a)\b[^>]*>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    return "\n".join(re.sub(r"[ \t]+", " ", H.unescape(l)).strip() for l in t.split("\n") if l.strip())


def sentences(t):
    return [x for l in t.split("\n") for x in re.split(r"(?<=[.?!])\s+", l) if x.strip()]


def lint_file(path, root):
    E, W = [], []
    raw = open(path, encoding="utf-8").read()
    html = path.endswith(".html")
    t = text_of(raw) if html else raw
    low = t.lower().replace("\n", " ")
    # The shop box is written by site_chrome only when the shop is switched on with a real address (site.json), so
    # "printable" inside it is a real product, not an empty promise. Everywhere else the promise check still applies.
    low_promise = (text_of(SHOP_RX.sub(" ", raw)) if html else raw).lower().replace("\n", " ")
    for pat in PHRASES:
        m = re.search(r"\b" + pat + r"\b", low)
        if m:
            E.append("AI-style or hype wording: %r" % m.group(0))
    for pat in CLAIMS:
        m = re.search(pat, low)
        if m and "not an iq test" not in low[max(0, m.start() - 8):m.end() + 12]:
            E.append("claim to avoid: %r" % m.group(0))
    for pat in PROMISES:
        m = re.search(pat, low_promise)
        if m:
            E.append("promises something that does not exist yet: %r" % m.group(0))
    if PH.search(raw):
        E.append("placeholder or leftover: %r" % PH.search(raw).group(0))
    if "!" in t:
        E.append("exclamation mark")
    if EMOJI.search(t):
        E.append("emoji")
    if t.count("—") > 2:
        W.append("%d em dashes" % t.count("—"))
    if NOTJUST.search(t):
        W.append("'not just X but Y' frame: %r" % NOTJUST.search(t).group(0)[:50])
    for s in sentences(t):
        n = len(s.split())
        if n > 30:
            E.append("sentence of %d words: %s..." % (n, s[:40]))
        elif n > 22:
            W.append("long sentence (%d words): %s..." % (n, s[:40]))
    m = re.search(r"\b(\w{3,}) \1\b", t, re.I)
    if m:
        E.append("repeated word: %r" % m.group(0))
    if html:
        if not re.search(r"<title>[^<]{3,}</title>", raw):
            E.append("missing <title>")
        if not re.search(r'<meta[^>]+name="description"[^>]+content="[^"]{20,}', raw):
            E.append("missing meta description")
        if not re.search(r'<html[^>]+lang="', raw):
            E.append("missing html lang")
        for im in re.findall(r"<img\b[^>]*>", raw):
            if not re.search(r'\balt="[^"]+"', im):
                E.append("image without alt text")
        for svg in re.findall(r"<svg\b[^>]*>", raw):
            if "aria-label" not in svg and "aria-hidden" not in svg and 'role="img"' not in svg:
                W.append("svg without aria-label")
        for href in re.findall(r'href="([^"#]+)(?:#[^"]*)?"', raw):
            if re.match(r"(https?:|mailto:|tel:)", href):
                continue
            tgt = os.path.normpath(os.path.join(os.path.dirname(path), href))
            if not os.path.exists(tgt):
                E.append("broken link: %s" % href)
        if AFF.search(raw) and "affiliate" not in low:
            E.append("affiliate link without a disclosure on the page")
    return E, W


def main(argv):
    files = []
    for a in argv:
        if os.path.isdir(a):
            for dp, _, fs in os.walk(a):
                if ".git" in dp:
                    continue
                files += [os.path.join(dp, f) for f in fs if f.endswith((".html", ".md", ".txt")) and f != "README.md"]
        else:
            files.append(a)
    bad = 0
    for f in sorted(files):
        E, W = lint_file(f, os.path.dirname(f))
        for x in E:
            print("ERROR %s: %s" % (f, x))
        for x in W:
            print("warn  %s: %s" % (f, x))
        bad += len(E)
    print("files: %d, errors: %d" % (len(files), bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) if len(sys.argv) > 1 else 2)
