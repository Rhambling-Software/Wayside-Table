"""Build the players' and GMs' review pages from audience.html + meta.json + fragments.

usage: python assemble_audience.py players|gms [--target artifact|self]

--target artifact (default): a fragment for the Artifact tool, saving through
  the artifact database.
--target self: a complete standalone document for the self-hosted feedback
  site (tools/feedback-site/static/), saving through its API.
"""
import re, os, sys, json, html

HERE = os.path.dirname(os.path.abspath(__file__))
AUD = sys.argv[1]
assert AUD in ("players", "gms")
TARGET = sys.argv[sys.argv.index("--target") + 1] if "--target" in sys.argv else "artifact"
assert TARGET in ("artifact", "self")

def read(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return f.read()

kit_css = read("kit.css")
KIT_CLASSES = set(re.findall(r"\.([a-zA-Z][\w-]*)", kit_css)) | {"surface", "pair", "callouts", "cap-text"}
meta = json.loads(read("meta.json"))

if AUD == "players":
    PREFIX, ORDER = "p", ["home", "session", "table", "after"]
    TITLE = "Quest Board for Players"
    EYEBROW = "for players"
    HEADLINE = "Seven ways Quest Board could work for you"
    DEK = ("Ryan is redesigning Quest Board and wants the player side to be decided by the people who play. "
           "Below are seven different ways the app could be organised, drawn as grey sketches so the question is "
           "\"how does this work\" rather than \"is it pretty\", plus the app as it is today for comparison.")
    HOW1 = " Each version has four screens: your home screen, a session, the game night itself, and afterwards, each drawn for a phone and for a laptop. On a phone, tap through the screens one at a time; tap Full size on a laptop drawing to look at it properly."
    HOW2 = " Under every version there is a five-point scale and a box. A word or two is plenty; \"I'd never open that tab\" is exactly the kind of thing that helps."
    HOW3 = " At the end: pick your two favourites and answer four short questions about how you actually use it now. Ten to fifteen minutes; you can stop and come back, it saves as you go."
    LEGEND_EXTRA = ""
    OVERALL_INTRO = "Two picks, four questions, your name, and you are done. Everything here is about how you play, not about how the app is built."
    QUESTIONS = [
        ("q1", "How do you find out when we're playing today, and does that work?", "Discord, the app, someone texting you, memory."),
        ("q2", "During a game, do you have your phone open? What do you look at, and what do you wish you could?", "Notes, the map, the revealed cards, nothing at all."),
        ("q3", "What would make you open Quest Board between games, without being asked to?", "The recap, the wiki, checking when the next one is, nothing."),
        ("q4", "What is the one thing about Quest Board you would fix first?", ""),
    ]
    NARR = "player"
else:
    PREFIX, ORDER = "c", ["home", "campaign", "session", "prep", "table", "review"]
    TITLE = "Quest Board for GMs"
    EYEBROW = "for GMs"
    HEADLINE = "Seven ways Quest Board could work for the GM"
    DEK = ("Seven different ways the app could be organised, drawn as grey sketches so the question is structure, "
           "not style, plus today's app for comparison. Every version shows the six screens a GM lives in: home, "
           "the campaign, a session, Prep, the table, and review. Regions only a GM sees are tagged GM.")
    HOW1 = " Six screens per version, desktop on the left and phone on the right, plus a seventh: the shared screen everyone would look at if the table were in one room. On a phone, tap through the screens one at a time. The dashed line is where the first screen ends; what sits below it is scrolling."
    HOW2 = " Under every version there is a five-point scale and a box. Say what you would use and what would get in your way at the table."
    HOW3 = " At the end: pick your two favourites and answer four short questions about how you run a game now. Twenty minutes, thirty if you read every callout."
    LEGEND_EXTRA = ('<span><span class="gm" style="font:8px var(--mono)">GM</span> only GMs see this</span>'
                    '<span><span class="cond" style="font:8px var(--mono)">if …</span> only in that state</span>')
    OVERALL_INTRO = "Two picks, four questions, your name. Each version also says where its shared screen would live if the table were in one room; say whether that matches how you would run it."
    QUESTIONS = [
        ("q1", "Where do you lose time between sessions today: scheduling, prep, or reviewing what the app produced?", ""),
        ("q2", "At the table, what do you need to glance at, and what do you need to press? What must never be more than one tap away?", ""),
        ("q3", "If your table were in one room, what would you run from a laptop, a tablet, or a phone, and what would go on a shared screen?", "Recording from a microphone on the table is later work; assume it exists."),
        ("q4", "Which of the borrowable pieces matter to you: a queue of everything awaiting approval, a live card while recording, opening the transcript beside the events it was built from, an index of who appears in a session?", ""),
    ]
    NARR = "gm"

def lint(k, frag):
    problems = []
    surfaces = re.findall(r'<section class="surface" data-surface="([a-z]+)"', frag)
    if surfaces != ORDER:
        problems.append(f"surfaces are {surfaces}, expected {ORDER}")
    if re.search(r"<(style|script|html|head|body)\b", frag):
        problems.append("contains style/script/html/head/body")
    for s in ORDER:
        m = re.search(r'<section class="surface" data-surface="%s".*?</section>' % s, frag, re.S)
        if not m:
            continue
        block = m.group(0)
        d, p, folds = block.count('class="frame desktop'), block.count('class="frame phone'), block.count('class="fold"')
        if d != 1 or p != 1:
            problems.append(f"{s}: {d} desktop / {p} phone frames")
        if folds < 2:
            problems.append(f"{s}: only {folds} fold(s)")
    used = set()
    for cls in re.findall(r'class="([^"]+)"', frag):
        used |= set(cls.split())
    unknown = sorted(used - KIT_CLASSES)
    if unknown:
        problems.append("unknown classes: " + ", ".join(unknown))
    for tag in ("div", "section", "ul", "ol", "li", "span"):
        o = len(re.findall(r"<%s\b" % tag, frag)); c = frag.count("</%s>" % tag)
        if o != c:
            problems.append(f"<{tag}> open {o} / close {c}")
    return problems

FRAME_RE = re.compile(r'<div class="frame desktop">.*?<div class="fold"></div>\s*</div>', re.S)
MARK_RE = re.compile(r'<span class="n">(\d+)</span>')
LI_RE = re.compile(r'<li>.*?</li>', re.S)

def _renumber(html_block, keep):
    """Renumber the callout markers in `keep` order (old numbers) to 1..k."""
    mapping = {old: i + 1 for i, old in enumerate(keep)}
    return MARK_RE.sub(lambda m: '<span class="n">%d</span>' % mapping[int(m.group(1))], html_block)

def split_table(frag):
    """From a player fragment's `table` surface: (phone-only section, shared-screen section pieces)."""
    m = re.search(r'<section class="surface" data-surface="table".*?</section>', frag, re.S)
    sec = m.group(0)
    desk = FRAME_RE.search(sec).group(0)
    callouts_html = re.search(r'<ol class="callouts">(.*?)</ol>', sec, re.S).group(1)
    lis = LI_RE.findall(callouts_html)
    d_marks = [int(x) for x in MARK_RE.findall(desk)]
    rest = sec.replace(desk, "")
    p_marks = [int(x) for x in MARK_RE.findall(rest)]
    def ol(marks):
        return '<ol class="callouts">' + "".join(lis[n - 1] for n in marks if 0 < n <= len(lis)) + '</ol>'
    phone_sec = re.sub(r'<ol class="callouts">.*?</ol>', lambda _: ol(p_marks), rest, flags=re.S)
    phone_sec = _renumber(phone_sec, p_marks)
    phone_sec = re.sub(r'<p class="cap-text">.*?</p>', '<p class="cap-text">Game night, on your own phone.</p>', phone_sec, count=1, flags=re.S)
    desk_sec = _renumber(desk, d_marks)
    return phone_sec, desk_sec, ol(d_marks) if d_marks else ""

SCALE = [(1, "Wouldn't want it"), (2, "Not for me"), (3, "Fine"), (4, "I'd like it"), (5, "I'd love it")]

blocks, chips, tops, report = [], [], [], {}
for c in meta:
    k = c["k"]; kl = k.lower()
    path = os.path.join(HERE, "fragments", f"{PREFIX}{kl[1:]}.html")
    if os.path.exists(path):
        frag = read(os.path.basename(path)); report[k] = lint(k, frag)
    else:
        frag = f'<p class="cap-text">(drawings for {k} not rendered yet)</p>'; report[k] = ["MISSING FILE"]
    extra = ""
    ppath = os.path.join(os.path.dirname(path), f"p{kl[1:]}.html")
    if AUD == "players" and os.path.exists(path):
        phone_sec, _, _ = split_table(frag)
        frag = re.sub(r'<section class="surface" data-surface="table".*?</section>', lambda _: phone_sec, frag, flags=re.S)
    elif AUD == "gms" and os.path.exists(ppath):
        _, desk_sec, desk_callouts = split_table(read(os.path.basename(ppath)))
        extra = (f'<section class="surface" data-surface="inperson"><header><h4>The shared screen, if the table is in one room</h4>'
                 f'<p class="cap-text">{html.escape(c["inperson"])}</p></header><div class="pair">{desk_sec}</div>{desk_callouts}</section>')
        frag = frag.replace("</section>", "</section>" + extra, frag.count("</section>")) if False else frag
        # place it after the GM `table` surface
        m = re.search(r'<section class="surface" data-surface="table".*?</section>', frag, re.S)
        if m:
            frag = frag[:m.end()] + extra + frag[m.end():]
    scale = "".join(
        f'<label><input type="radio" name="rate-{k}" value="{v}"><span>{html.escape(t)}</span><span class="v">{v}</span></label>'
        for v, t in SCALE)
    cls = "concept baseline" if k == "C0" else "concept"
    inperson = f'<p class="inperson"><b>If the table is in one room:</b> {html.escape(c["inperson"])}</p>' if AUD == "gms" else ""
    blocks.append(f'''
<section class="block {cls}" id="{kl}" data-k="{k}">
  <header>
    <div class="k">{k}</div>
    <div><h2>{html.escape(c["name"])}</h2><p class="what">{html.escape(c[NARR])}</p>{inperson}</div>
  </header>
  {frag}
  <div class="take">
    <h4>Your take on {k} {html.escape(c["name"])}</h4>
    <div class="scale">{scale}</div>
    <textarea name="comment-{k}" placeholder="What would you use? What would you never touch? What is missing?"></textarea>
  </div>
</section>''')
    chips.append(f'<a href="#{kl}" data-k="{k}">{k} {html.escape(c["name"])}</a>')
    tops.append(f'<label><input type="checkbox" name="top" value="{k}">{k} {html.escape(c["name"])}</label>')
chips.append('<a href="#overall">Overall</a>')

questions = "".join(
    f'<div class="q"><label class="ql" for="{q}">{html.escape(t)}</label>'
    + (f'<div class="hint">{html.escape(h)}</div>' if h else "")
    + f'<textarea id="{q}" data-q="{q}"></textarea></div>'
    for q, t, h in QUESTIONS)

if TARGET == "self":
    SCRIPT = read("script-self.js")
    SAVENOTE = ("Your answers save as you go, under the name you give at the bottom, using the key on the link "
                "Ryan sent you. Come back on this device any time to change them. If saving is unavailable, a "
                "\"Copy my answers\" button appears instead.")
else:
    SCRIPT = read("script-artifact.js")
    SAVENOTE = ("Your answers save as you go, under the name you give at the bottom. Come back any time on this "
                "device to change them. If saving is unavailable, a \"Copy my answers\" button appears instead.")

page = read("audience.html")
for a, b in [
    ("{{TITLE}}", TITLE), ("{{AUDIENCE_EYEBROW}}", EYEBROW), ("{{HEADLINE}}", HEADLINE), ("{{DEK}}", DEK),
    ("{{HOW1}}", HOW1), ("{{HOW2}}", HOW2), ("{{HOW3}}", HOW3), ("{{LEGEND_EXTRA}}", LEGEND_EXTRA),
    ("{{OVERALL_INTRO}}", OVERALL_INTRO), ("{{KIT_CSS}}", kit_css), ("{{CHIPS}}", "\n  ".join(chips)),
    ("{{CONCEPTS}}", "\n".join(blocks)), ("{{TOPS}}", "".join(tops)), ("{{QUESTIONS}}", questions),
    ("{{SCRIPT}}", SCRIPT), ("{{SAVENOTE}}", SAVENOTE),
    ("{{AUDIENCE_JSON}}", json.dumps(AUD)), ("{{KEYS_JSON}}", json.dumps([c["k"] for c in meta])),
    ("{{PHONE_FIRST}}", "true" if AUD == "players" else "false"),
]:
    page = page.replace(a, b)
assert "{{" not in page, re.findall(r"\{\{[A-Z_]+\}\}", page)

if TARGET == "self":
    # The artifact viewer wraps a fragment; the self-hosted server does not.
    head_end = page.index('<div class="wrap">')
    doc_head = "\n".join([
        "<!doctype html>", '<html lang="en">', "<head>", '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="robots" content="noindex">', "",
    ])
    page = doc_head + page[:head_end] + "</head>\n<body>\n" + page[head_end:] + "\n</body>\n</html>\n"
    out = os.environ.get("FEEDBACK_SITE_STATIC") or os.path.join(
        os.path.expanduser("~"), "coding", "Quest-Board", "tools", "feedback-site", "static", f"{AUD}.html")
else:
    out = os.path.join(os.path.dirname(HERE), f"{AUD}.html")
with open(out, "w", encoding="utf-8") as f:
    f.write(page)
print(f"wrote {out} ({len(page)//1024} KB)")
for k, probs in report.items():
    print(k, "OK" if not probs else "; ".join(probs))
