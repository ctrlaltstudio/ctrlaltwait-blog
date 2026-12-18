# -*- coding: utf-8 -*-
"""
layout_qa.py - one gate for two families of defects that must never reach a viewer, in ANY output
(video frames, blog pages, profile texts, descriptions, pinned comments, scripts):

  A. Cut off at the screen edge
       * blog page   : a real browser opens every page at phone widths (light and dark) and fails on horizontal scroll,
                       any element or text line reaching past the right/left edge, and clipped (overflow:hidden) text.
       * video frame : the rendered frame must carry no ink outside the safe zone (frame_margin_problems).
  C. Elements that overlap each other, links that point nowhere, blank video frames
  B. The same thing said twice (meaning duplicates)
       * the same sentence twice in one text, or two neighbouring sentences that say (nearly) the same,
       * two blocks of one page / one frame with the same content (a "Back to archive" link twice in a row,
         an answer repeated as the explanation, two options that are the same),
       * the same link target twice inside the article body.

Why it exists (2026-12-17): on a real iPhone the blog footer ran off the right edge ("Facebook" lost its last letter)
and a plate ended with two "Back to archive" links in a row. Neither was caught because the tests only looked at text.
This module looks at what is actually drawn. Everything except the browser part is pure Python (no network).

Usage
    python layout_qa.py blog  BLOG_DIR [--widths 320,375,390]   # static + browser checks on every *.html
    python layout_qa.py text  FILE [FILE ...]                    # duplicate check for profile / description files
Exit code 1 on any problem. When no browser can be started the browser part is SKIPPED with a visible warning (a missing
browser on a runner must not stop posts); the static part always runs. Set LAYOUT_QA_REQUIRE_BROWSER=1 to make that fatal.
"""
import os, re, sys, glob, html
from html.parser import HTMLParser

WIDTHS = (320, 360, 375, 390, 414, 768)
_STOP = {"a", "an", "the", "to", "of", "and", "or", "for", "in", "on", "at", "this", "that", "is", "are", "it", "its",
         "back", "go", "see", "read", "more", "here", "your", "you", "our", "we", "with", "by", "as", "be"}
# words that carry the meaning of a navigation link; "back" is a stop word above, so "Back to archive" and
# "Back to the archive." reduce to the same token set {archive}.


# ====================================================================== B. meaning duplicates (pure text)
def tokens(text):
    t = re.sub(r"[^a-z0-9\u00c0-\u024f\u3040-\u30ff\u4e00-\u9fff ]+", " ", (text or "").lower())
    return [w for w in t.split() if w not in _STOP]


def similar(a, b, min_tokens=2, threshold=0.8):
    """True when two texts say the same: identical content words, or Jaccard overlap >= threshold."""
    ta, tb = tokens(a), tokens(b)
    if len(ta) < min_tokens or len(tb) < min_tokens:
        return False
    sa, sb = set(ta), set(tb)
    if sa == sb:
        return True
    return len(sa & sb) / float(len(sa | sb)) >= threshold


def split_sentences(text):
    out = []
    for line in re.split(r"\n+", text or ""):
        out += [x.strip() for x in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", line) if x.strip()]
    return out


def repeated_text_problems(text, label="text"):
    """Inside ONE text: the same sentence twice, or neighbouring sentences that say the same."""
    P, sents = [], split_sentences(text)
    seen = {}
    for i, s in enumerate(sents):
        key = " ".join(tokens(s))
        if len(tokens(s)) >= 2 and key in seen:
            P.append("%s: the same sentence twice: %r" % (label, s[:60]))
        seen.setdefault(key, i)
        if i and similar(sents[i - 1], s, min_tokens=3):
            P.append("%s: two neighbouring sentences say the same: %r / %r" % (label, sents[i - 1][:40], s[:40]))
    return P


def said_twice(a, b):
    """True when two texts shown one after the other would read as the same thing, by either duplicate rule
    (the block rule of block_duplicate_problems or the sentence rule of repeated_text_problems). make_plate and the
    preflight both use this, so the page builder and the gate can never disagree (audit 12/18)."""
    a, b = (a or "").strip(), (b or "").strip()
    if not a or not b:
        return False
    if block_duplicate_problems([("a", a), ("b", b)]):
        return True
    return bool(repeated_text_problems(a.rstrip(" .?") + ". " + b))


def block_duplicate_problems(blocks, label="page"):
    """blocks: [(name, text)] in reading order. Flags identical or near-identical blocks (any distance) and the same
    options twice. Single-word blocks (an answer such as 'Parallel') are only compared when identical."""
    P = []
    for i in range(len(blocks)):
        for j in range(i + 1, len(blocks)):
            (na, ta), (nb, tb) = blocks[i], blocks[j]
            if not (ta or "").strip() or not (tb or "").strip():
                continue
            same = " ".join(tokens(ta)) == " ".join(tokens(tb)) and len(tokens(ta)) >= 1
            if same or similar(ta, tb, min_tokens=3):
                P.append("%s: '%s' and '%s' say the same thing: %r / %r" % (label, na, nb, ta[:40], tb[:40]))
    return P


# ====================================================================== A. video frames
def frame_margin_problems(img, bg, margin_x=100, y_top=340, y_bottom=1580, tol=14, min_px=12):
    """Rendered frame (PIL RGB, 1080x1920 before grain). Ink outside the safe zone means text or a panel is cut off by
    the platform's UI. Pure numpy; bg is the frame background colour (tuple)."""
    import numpy as np
    a = np.asarray(img.convert("RGB")).astype(int)
    h, w = a.shape[:2]
    diff = np.abs(a - np.array(bg, dtype=int)).max(axis=2) > tol
    P = []
    left, right = int(diff[:, :margin_x].sum()), int(diff[:, w - margin_x:].sum())
    top, bottom = int(diff[:y_top, :].sum()), int(diff[y_bottom:, :].sum())
    for name, n in (("left", left), ("right", right), ("top", top), ("bottom", bottom)):
        if n >= min_px:
            P.append("ink outside the safe zone at the %s edge (%d px)" % (name, n))
    return P


# ====================================================================== static HTML checks
class _Page(HTMLParser):
    BLOCK = {"p", "li", "h1", "h2", "h3", "figcaption"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_main, self.depth_block, self.cur, self.blocks, self.links, self._a = False, None, [], [], [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "main":
            self.in_main = True
        if not self.in_main:
            return
        if tag in self.BLOCK and self.depth_block is None:
            self.depth_block, self.cur = tag, []
        if tag == "a":
            self._a = [a.get("href") or "", []]

    def handle_endtag(self, tag):
        if tag == "main":
            self.in_main = False
        if tag == "a" and self._a is not None:
            self.links.append((self._a[0], " ".join("".join(self._a[1]).split())))
            self._a = None
        if tag == self.depth_block:
            self.blocks.append((tag, " ".join("".join(self.cur).split())))
            self.depth_block, self.cur = None, []

    def handle_data(self, data):
        if not self.in_main:
            return
        if self.depth_block is not None:
            self.cur.append(data)
        if self._a is not None:
            self._a[1].append(data)


def static_page_problems(path):
    raw = open(path, encoding="utf-8").read()
    name = os.path.basename(path)
    pg = _Page()
    pg.feed(raw)
    P = []
    seen = {}
    for href, text in pg.links:
        key = href.split("#")[0]
        if not key or re.match(r"(https?:|mailto:|tel:)", key):
            continue
        seen.setdefault(key, []).append(text)
    for href, texts in seen.items():
        if len(texts) > 1:
            P.append("%s: the article links to %s %d times (%s)" % (name, href, len(texts), " | ".join(t[:30] for t in texts)))
    if name != "index.html":                              # index lists many entries whose titles may legitimately repeat
        blocks = [(t + ":" + x[:18], x) for t, x in pg.blocks if x]
        P += block_duplicate_problems(blocks, name)
        P += repeated_text_problems("\n".join(x for _, x in pg.blocks), name)
    return P


def broken_link_problems(blog):
    """Relative links, images, stylesheets and #anchors that point at nothing (a 404 on the live site)."""
    P = []
    pages = {os.path.basename(f): open(f, encoding="utf-8").read() for f in glob.glob(os.path.join(blog, "*.html"))}
    for name, raw in pages.items():
        for attr, url in re.findall(r'\b(href|src)="([^"]*)"', raw):
            if not url or re.match(r"(https?:|mailto:|tel:|data:|javascript:)", url):
                continue
            target, _, frag = url.partition("#")
            target = target.split("?")[0]
            if target and not os.path.exists(os.path.join(blog, target)):
                P.append("%s: %s=%r points at a file that does not exist" % (name, attr, url))
            elif frag and (target or name) in pages and not re.search(r'\bid="%s"' % re.escape(frag), pages[target or name]):
                P.append("%s: anchor #%s does not exist in %s" % (name, frag, target or name))
    return P


def blank_frame_problems(img, min_std=6.0, min_ink=0.004):
    """A frame that is a single flat colour, nearly black or nearly white, carries no picture (render failure)."""
    import numpy as np
    a = np.asarray(img.convert("L")).astype(float)
    P = []
    if a.std() < min_std:
        P.append("the frame is blank (flat colour, std %.1f)" % a.std())
    if a.mean() < 8:
        P.append("the frame is almost black")
    if a.mean() > 248:
        P.append("the frame is almost white")
    if (np.abs(a - np.median(a)) > 24).mean() < min_ink:
        P.append("the frame has almost no content")
    return P


# ====================================================================== browser checks (real layout)
_JS = r"""
() => {
  const vw = document.documentElement.clientWidth, out = [];
  const sw = document.documentElement.scrollWidth;
  if (sw > vw + 1) out.push("the page scrolls sideways (content " + sw + "px wide, screen " + vw + "px)");
  const label = el => (el.tagName.toLowerCase() + (el.className && typeof el.className === "string" ? "." + el.className.split(" ")[0] : "")
                       + ' "' + (el.textContent || "").trim().replace(/\s+/g, " ").slice(0, 28) + '"');
  for (const el of document.querySelectorAll("body *")) {
    if (["SCRIPT", "STYLE", "BR", "PATH", "RECT", "CIRCLE", "LINE", "G", "DEFS"].includes(el.tagName) || el.closest("svg") && el.tagName !== "SVG") continue;
    if (el.closest("[hidden]")) continue;
    const cs = getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden") continue;
    const r = el.getBoundingClientRect();
    if (!r.width && !r.height) continue;
    if (r.right > vw + 1 || r.left < -1) out.push("reaches past the screen edge (" + Math.round(r.left) + ".." + Math.round(r.right) + " of " + vw + "): " + label(el));
    if ((cs.overflowX === "hidden" || cs.overflowX === "clip") && el.scrollWidth > el.clientWidth + 1) out.push("clipped content: " + label(el));
    if (cs.textOverflow === "ellipsis" && el.scrollWidth > el.clientWidth + 1) out.push("text cut with an ellipsis: " + label(el));
  }
  const leaves = Array.from(document.querySelectorAll("h1,h2,h3,p,li,a,figcaption,button,label,input,img,svg")).filter(e => {
    if (e.closest("[hidden]") || (e.tagName !== "svg" && e.closest("svg"))) return false;
    const c = getComputedStyle(e), r = e.getBoundingClientRect();
    return c.display !== "none" && c.visibility !== "hidden" && r.width > 2 && r.height > 2;
  });
  for (let i = 0; i < leaves.length; i++) for (let j = i + 1; j < leaves.length; j++) {
    const a = leaves[i], b = leaves[j];
    if (a.contains(b) || b.contains(a)) continue;
    const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
    const w = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left), h = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
    if (w > 3 && h > 3 && w * h > 0.25 * Math.min(ra.width * ra.height, rb.width * rb.height)) out.push("elements overlap: " + label(a) + " / " + label(b));
  }
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = walker.nextNode())) {
    const t = n.nodeValue.trim();
    if (!t || n.parentElement.closest("script,style,[hidden]")) continue;
    const rg = document.createRange(); rg.selectNodeContents(n);
    for (const r of rg.getClientRects()) {
      if (!r.width) continue;
      if (r.right > vw - 6 || r.left < 6) { out.push("text too close to / past the screen edge (" + Math.round(r.left) + ".." + Math.round(r.right) + " of " + vw + "): " + t.slice(0, 28)); break; }
    }
  }
  return Array.from(new Set(out)).slice(0, 8);
}
"""


def _launch(pw):
    errs = []
    for kw in ({}, {"channel": "chrome"}, {"channel": "chromium"}):
        try:
            return pw.chromium.launch(**kw)
        except Exception as e:                           # no browser of this kind on this machine
            errs.append(str(e).splitlines()[0][:80])
    raise RuntimeError("; ".join(errs))


def browser_problems(blog, widths=WIDTHS, themes=("light", "dark")):
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        return None, "playwright is not installed (%s)" % e
    P, files = [], sorted(glob.glob(os.path.join(blog, "*.html")))
    try:
        with sync_playwright() as pw:
            br = _launch(pw)
            try:
                for theme in themes:
                    for w in widths:
                        ctx = br.new_context(viewport={"width": w, "height": 800}, color_scheme=theme, device_scale_factor=1)
                        page = ctx.new_page()
                        for f in files:
                            page.goto("file://" + os.path.abspath(f))
                            page.wait_for_timeout(30)
                            for msg in page.evaluate(_JS):
                                P.append("%s @%dpx %s: %s" % (os.path.basename(f), w, theme, msg))
                        ctx.close()
            finally:
                br.close()
    except Exception as e:
        return None, "browser could not run (%s)" % str(e).splitlines()[0][:120]
    return P, ""


def check_blog(blog, widths=WIDTHS):
    P = []
    for f in sorted(glob.glob(os.path.join(blog, "*.html"))):
        P += static_page_problems(f)
    P += broken_link_problems(blog)
    bp, why = browser_problems(blog, widths)
    if bp is None:
        msg = "browser layout check SKIPPED: %s" % why
        print("::warning::" + msg if os.environ.get("GITHUB_ACTIONS") else "WARNING " + msg)
        if os.environ.get("LAYOUT_QA_REQUIRE_BROWSER") == "1":
            P.append(msg)
    else:
        P += bp
    return P


def main(argv):
    if len(argv) < 2 or argv[0] not in ("blog", "text"):
        print(__doc__)
        return 2
    if argv[0] == "blog":
        widths = WIDTHS
        if "--widths" in argv:
            widths = tuple(int(x) for x in argv[argv.index("--widths") + 1].split(","))
        P = check_blog(argv[1], widths)
    else:
        P = []
        for f in argv[1:]:
            P += repeated_text_problems(open(f, encoding="utf-8").read(), os.path.basename(f))
    for p in P:
        print("LAYOUT " + p)
    print("layout_qa: %d problem(s)" % len(P))
    return 1 if P else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
