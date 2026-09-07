"""Assemble the concept gallery: shell + kit + concept fragments + brief facts.

Also lints each fragment: six surfaces in order, two frames each, a fold in
every frame, no style/script, and no class outside the kit.
"""
import re, sys, os, json, datetime, html

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "concepts.html")

def read(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return f.read()

kit_css = read("kit.css")
KIT_CLASSES = set(re.findall(r"\.([a-zA-Z][\w-]*)", kit_css))
# classes the shell defines for fragments
KIT_CLASSES |= {"surface", "pair", "callouts", "cap-text"}

ORDER = ["home", "campaign", "session", "prep", "table", "review"]

def lint(name, frag):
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
        d = block.count('class="frame desktop')
        p = block.count('class="frame phone')
        folds = block.count('class="fold"')
        if d != 1 or p != 1:
            problems.append(f"{s}: {d} desktop / {p} phone frames")
        if folds < 2:
            problems.append(f"{s}: only {folds} fold(s)")
        if not re.search(r'<ol class="callouts">', block):
            problems.append(f"{s}: no callouts")
    used = set()
    for cls in re.findall(r'class="([^"]+)"', frag):
        used |= set(cls.split())
    unknown = sorted(used - KIT_CLASSES)
    if unknown:
        problems.append("unknown classes: " + ", ".join(unknown))
    inline = re.findall(r'style="([^"]+)"', frag)
    bad = [s for s in inline if not re.fullmatch(r"\s*(width|left|top)\s*:[^;]+;?(\s*(left|top)\s*:[^;]+;?)?\s*", s)]
    if bad:
        problems.append(f"{len(bad)} disallowed inline style(s): {bad[:3]}")
    # crude tag balance for a few containers
    for tag in ("div", "section", "ul", "ol", "li", "span"):
        o = len(re.findall(r"<%s\b" % tag, frag)); c = frag.count("</%s>" % tag)
        if o != c:
            problems.append(f"<{tag}> open {o} / close {c}")
    return problems

CONCEPT_META = json.loads(read("meta.json"))

blocks = []
report = {}
for c in CONCEPT_META:
    k = c["k"].lower()
    path = os.path.join(HERE, "fragments", f"{k}.html")
    if not os.path.exists(path):
        report[c["k"]] = ["MISSING FILE"]
        frag = f'<p class="cap-text">(frames for {c["k"]} not rendered yet)</p>'
    else:
        frag = read(f"{k}.html")
        report[c["k"]] = lint(c["k"], frag)
    pos = "".join(f'<div><b>{html.escape(a)}</b>{html.escape(v)}</div>' for a, v in c["position"])
    journeys = "".join(f'<li><b>{html.escape(j)}</b>{html.escape(t)}</li>' for j, t in c["journeys"])
    trade = "".join(f"<li>{html.escape(t)}</li>" for t in c["tradeoffs"])
    borrow = "".join(f"<li>{html.escape(t)}</li>" for t in c["borrow"])
    secondary = html.escape(c["secondary"])
    cls = "concept baseline" if c["k"] == "C0" else "concept"
    blocks.append(f'''
<section class="{cls}" id="{k}" data-k="{c["k"]}" data-name="{html.escape(c["name"])}">
  <header>
    <div class="k">{c["k"]}</div>
    <div><h2>{html.escape(c["name"])}</h2><p class="thesis">{html.escape(c["thesis"])}</p></div>
  </header>
  <div class="pos">{pos}</div>
  {frag}
  <div class="after">
    <div><h4>The six journeys</h4><ol class="journeys">{journeys}</ol></div>
    <div><h4>Trade-offs</h4><ul>{trade}</ul><h4 style="margin-top:14px">Worth borrowing</h4><ul>{borrow}</ul><h4 style="margin-top:14px">Secondary surfaces</h4><p style="font-size:14.5px">{secondary}</p></div>
  </div>
</section>''')

FIT = {"g": "●", "m": "◐", "p": "○"}
matrix_rows = []
for c in CONCEPT_META:
    cells = "".join(f'<td class="f"><span class="{v}">{FIT[v]}</span></td>' for v in c["fit"])
    matrix_rows.append(f'<tr><td><b>{c["k"]}</b> {html.escape(c["name"])}</td>{cells}<td>{html.escape(c["cost"])}</td><td>{html.escape(c["backend"])}</td></tr>')

facts = json.loads(read("facts.json"))
wrong = "".join(f"<li>{w}</li>" for w in facts["wrong_today"])
inv_rows = "".join(
    f'<tr><td><code>{html.escape(r["path"])}</code></td><td>{html.escape(r["purpose"])}</td><td>{html.escape(r["audience"])}</td><td>{html.escape(r["reached"])}</td><td class="num">{html.escape(str(r["depth"]))}</td><td class="num">{r["loc"]}</td></tr>'
    for r in facts["routes"])
inv_table = f'<table class="t"><tr><th>Route</th><th>Purpose</th><th>Audience</th><th>Reached from</th><th>Clicks</th><th>Lines</th></tr>{inv_rows}</table>'

page = read("shell.html")
page = page.replace("{{KIT_CSS}}", kit_css)
page = page.replace("{{CONCEPTS}}", "\n".join(blocks))
page = page.replace("{{MATRIX}}", "\n".join(matrix_rows))
page = page.replace("{{WRONG_TODAY}}", wrong)
page = page.replace("{{INVENTORY_TABLE}}", inv_table)
page = page.replace("{{DATE}}", datetime.date.today().isoformat())

with open(OUT, "w", encoding="utf-8") as f:
    f.write(page)

print(f"wrote {OUT} ({len(page)//1024} KB)")
for k, probs in report.items():
    print(k, "OK" if not probs else "; ".join(probs))
