"""Fails if the built site contains common tells of a generated page. Usage: python tools/tell_lint.py site"""
import json, re, sys, pathlib

site = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "site")
css = (site / "styles.css").read_text()
html = (site / "index.html").read_text()
js = (site / "app.js").read_text()
data = (site / "data.json").read_text()
copy = html + js + data           # everything a reader can see
problems = []


def bad(rule, detail): problems.append(f"{rule}: {detail}")

# ---- CSS tells
for pat, name in [(r"text-transform\s*:\s*uppercase", "all-caps text"), (r"letter-spacing\s*:\s*[^;]*[1-9]", "tracked-out letters"),
                  (r"(linear|radial|conic)-gradient", "gradient"), (r"box-shadow|text-shadow", "shadow"),
                  (r"backdrop-filter|filter\s*:", "blur or filter effect"), (r"font-style\s*:\s*(italic|oblique)", "italics"),
                  (r"@keyframes|animation\s*:", "keyframe animation"), (r"translate\(|translateY|scale\(", "hover lift or scale"),
                  (r"\bmonospace\b|Menlo|Consolas|Courier|SF Mono|Roboto Mono|JetBrains", "monospace font")]:
    if re.search(pat, css, re.I): bad("css", name)
for font in ["Inter", "Space Grotesk", "DM Sans", "Fraunces", "Instrument Serif", "Playfair", "Poppins", "Montserrat", "Manrope", "Plus Jakarta"]:
    if re.search(rf"font-family[^;{{}}]*\b{font}\b", css, re.I): bad("font", f"banned family {font}")
radii = set(re.findall(r"border-radius\s*:\s*([^;]+);", css))
if not radii <= {"0", "2px", "50%"}: bad("radius", f"off-system radii {sorted(radii - {'0', '2px', '50%'})}")

# ---- markup and script tells
if re.search(r"<(em|i|cite)[\s>]", html + js, re.I): bad("markup", "italic element")
if re.search(r"IntersectionObserver|\.animate\(|scroll-behavior", js + css): bad("motion", "scroll or entrance animation")
if re.search(r"class=\"[^\"]*(eyebrow|kicker|overline)", html + js): bad("markup", "eyebrow label")
if re.search(r">\s*0[1-9]\s*<", html + js): bad("markup", "numbered 01/02 marker")
if "\u2014" in copy: bad("copy", "em dash in copy")
if "\u00b7" in copy: bad("copy", "middle dot in copy")
if re.search("[\u2192\u2197\u279c\u203a\u00bb]", copy): bad("copy", "arrow or chevron in copy")
if re.search("[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B50\u2728]", copy): bad("copy", "emoji")
words = ["unlock", "seamless", "powerful", "supercharge", "leverage", "cutting-edge", "game-changing", "revolutionary", "ai-powered",
         "delve", "elevate", "streamline", "in today's", "world-class", "next-generation", "state-of-the-art", "effortless", "journey", "empower", "harness"]
for w in words:
    if re.search(re.escape(w), copy, re.I): bad("copy", f"marketing word '{w}'")
if re.search(r"(?:\b[A-Z][a-z]+\.\s){2}[A-Z][a-z]+\.", re.sub(r"<[^>]+>", " ", html)): bad("copy", "three-word tagline pattern")
text_only = re.sub(r"<[^>]+>", " ", html) + " " + " ".join(re.findall(r'"([^"\\]{12,})"', data))
caps = [w for w in re.findall(r"\b[A-Z]{4,}\b", text_only) if w not in ("HTML",)]
if caps: bad("copy", f"all-caps words {sorted(set(caps))}")

# ---- contrast (WCAG), text colours against the page colour
def lum(h):
    h = h.lstrip("#"); c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
def ratio(a, b):
    la, lb = sorted([lum(a), lum(b)], reverse=True); return (la + 0.05) / (lb + 0.05)
tok = dict(re.findall(r"--([a-z]+)\s*:\s*(#[0-9A-Fa-f]{6})", css))
pairs = [("body", "paper"), ("ink", "paper"), ("muted", "paper"), ("actual", "paper"), ("expected", "paper"),
         ("pass", "paper"), ("warn", "paper"), ("fail", "paper")]
for fg, bg in pairs:
    r = ratio(tok[fg], tok[bg])
    if r < 4.5: bad("contrast", f"{fg} on {bg} is {r:.2f}:1 (needs 4.5)")
if ratio("#FFFFFF", tok["ink"]) < 4.5: bad("contrast", "button text on ink")

print(f"radii in use: {sorted(radii)}")
print("contrast ratios:", {f"{a}/{b}": round(ratio(tok[a], tok[b]), 2) for a, b in pairs})
if problems:
    print("\nTELLS FOUND:"); [print(" -", p) for p in problems]; sys.exit(1)
print("\nlint passed: no tells found")
