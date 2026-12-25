/* Wayside Table v4.4.0 mockups — shared wiki components (window.QBW).
 *
 * Both mockups render their wiki screens with these functions, so the wiki
 * itself (links, GM blocks, stat blocks, maps, the party, quests, handouts)
 * reads identically in both and the designs differ only in STRUCTURE: which
 * of these pieces a screen shows, and how you move between them.
 *
 * Plain ES2019, no libraries, no build step, no network. Every renderer is a
 * pure function of (window.QB, opts) that returns an HTML string; nothing is
 * rendered until you put the string in the page. Interactivity comes from
 * QBW.mount(rootEl), which wires event delegation inside rootEl.
 *
 * ── Common opts (every renderer) ────────────────────────────────────────
 *   view      'gm' | 'player'   default 'player' (the safe default: secrets hidden)
 *   viewer    character name in player view, default 'Wren Halloway'
 *   compact   true for the phone layout (bottom sheets, stacked panes)
 *   idPrefix  prefix for heading ids in md()/body() (phone + desktop frames
 *             of one screen on one page otherwise repeat ids)
 *
 * Visibility is enforced HERE, not by CSS: player-view output never contains
 * GM-only text (GM blocks, GM fields, hidden objectives, GM markers, the
 * ring's true name, unrevealed handouts, other players' private notes).
 *
 * ── API ─────────────────────────────────────────────────────────────────
 *   Text
 *   QBW.md(src, opts)                 Markdown subset + wiki extensions → HTML
 *       # headings (ids), paragraphs, **bold**, *italic*, ~~strike~~, `code`,
 *       - / 1. lists, - [ ] task lists, > quotes, | pipe | tables |, ```code```.
 *       [[Title]] [[Title|text]] [[Title#Section]] resolve by title or alias,
 *       ignoring case. Missing target → wanted link. Rules entry → tagged
 *       rules link. GM-only target in player view → plain text.
 *       :::gm … ::: → GM block in gm view; omitted ENTIRELY in player view.
 *       :::for Ossian Vale, Nix Tallow … ::: → a visibility block (IS-127): the
 *       GM and whoever plays a named character see it; omitted for everyone else.
 *       Links carry data-preview="<id> | rule:<id> | wanted:<title>".
 *   QBW.link(title, text?, opts)      one wiki link, resolved like [[title|text]]; to a
 *                                     page the viewer can't see: `text` if given, else ''
 *   QBW.body(id, opts)                an article's body through md()
 *   QBW.card(ref, opts)               hover-card HTML for a data-preview ref
 *
 *   Articles (id = article id, e.g. 'odile-marsh')
 *   QBW.articleHead(id, opts)         eyebrow, title, aliases, summary, status chips
 *                                     opts.level: heading level (default 1)
 *   QBW.infobox(id, opts)             sidebar fields (per-field visibility); orgs add
 *                                     members, sub-groups, rival, holdings; items add
 *                                     holder; places add their map
 *   QBW.statBlock(id, opts)           PF2e-style stat block from a Foundry-shaped
 *                                     actor; hidden from players unless shared
 *   QBW.relationships(id, opts)       typed links with session spans
 *   QBW.appearances(id, opts)         sessions the article appeared in
 *   QBW.mentionedIn(id, opts)         backlinks from other articles' bodies
 *   QBW.timeline(idOrCampaign, opts)  two clocks: in-world date and session learned.
 *                                     'campaign' merges everything. opts.sort:
 *                                     'world' (default) | 'table'
 *   QBW.list(group, opts)             article rows for a group ('People', …, or 'all')
 *
 *   Editor
 *   QBW.editor(id, opts)              opts.state: 'plain' | 'autocomplete' |
 *                                     'conflict' | 'section'; opts.layout: 'split' |
 *                                     'write' | 'preview' (compact never splits);
 *                                     opts.section: heading for state 'section'
 *
 *   Map
 *   QBW.map(opts)                     interactive atlas. opts.start: map id
 *                                     ('coast' | 'amberwake' | 'halls' | 'glass');
 *                                     opts.height: max height in px; the whole map
 *                                     scales to fit (default 560 on desktop, none
 *                                     when compact), so nothing is cropped;
 *                                     opts.sel: marker id to open; opts.off: array
 *                                     of hidden filter kinds
 *
 *   Party, quests, handouts
 *   QBW.party(partyId, opts)          base, fund + movements, XP, allies/enemies, quests
 *   QBW.members(partyId, opts)        current then former members as bars over sessions
 *   QBW.items(partyId, opts)          notable items (custody expands) + ledger lines
 *   QBW.reputation(orgIdOrAll, opts)  7-step track, current level, history ('all')
 *   QBW.questLog(opts)                rumours awaiting the GM, then quests by arc/status
 *   QBW.quest(id, opts)               status, giver, reward, objectives, markers,
 *                                     timeline; opts.body (default true) adds the body
 *   QBW.handouts(opts)                tiles by session; players see only their reveals
 *
 *   Finding things
 *   QBW.search(query, opts)           wiki + rules results, tagged, visibility-aware
 *   QBW.health(opts)                  GM wiki-health lists
 *   QBW.recent(opts)                  recently revealed / updated (opts.limit)
 *   QBW.peopleMet(opts)               NPCs met, with last-seen session
 *
 *   Helpers
 *   QBW.title(id, opts)   the title this viewer sees: an unidentified item's
 *                         apparent name to players; '' for a page the viewer
 *                         can't see (GM-only, or a handout revealed to others)
 *   QBW.get(id)           the raw record, GM-level (unchanged, for reading
 *                         structure); never render its text to a player
 *   QBW.get(id, opts)     visibility-aware: null if the viewer can't see it,
 *                         raw in gm view, a copy without GM material to players
 *   QBW.can(vis, opts)  QBW.esc(s)
 *
 *   Behaviour
 *   QBW.mount(rootEl)                 idempotent; safe on several roots per page.
 *       Wires: map zoom / travel / crumbs / filters / popovers, hover and
 *       long-press preview cards, editor Write/Preview, toolbar, autocomplete
 *       insert, expanders, timeline order. Components re-render in place.
 *       Opening a wiki page is the host's job: links and "Open" buttons fire a
 *       bubbling  'qbw:navigate'  CustomEvent with detail
 *       {article, section, rule, wanted, map, marker, edit}. Listen for it.
 *       (edit is true for "Start writing it" on a page with no text.)
 *       An open preview card is closed AND emptied on navigate, when the link
 *       that opened it is re-rendered away, or when a view attribute changes,
 *       so text from a gm-view card never outlives its render.
 *
 * ── Data ids (see shared/data.js) ───────────────────────────────────────
 *   Showcase articles: odile-marsh, tidewatch-company, kettlebridge,
 *     drowned-halls, split-key, drowned-tide-ring, garrow, blackfen-adder
 *   Quests: QB.quests (showcase: tidewatch-ledger)   Handouts: QB.handouts
 *   Parties: lowmoor-irregulars, tuesday-watch        Rules: QB.rules (rule-*)
 *   Maps: coast (L1), amberwake (L2), halls (L3) in atlas amber-coast;
 *         glass in atlas glass-archipelago (GM only)
 */
(function (root) {
  'use strict';

  const QBW = {};
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const DB = () => root.QB;
  const norm = (s) => String(s == null ? '' : s).toLowerCase().replace(/[’‘]/g, "'").replace(/\s+/g, ' ').trim();
  const slug = (s) => norm(s).replace(/[^a-z0-9 -]/g, '').replace(/ +/g, '-').replace(/-+/g, '-');
  const first = (name) => (/^sister /i.test(name) ? name : String(name).split(' ')[0]);

  /* ── Look directions (#661): the six wiki-group "kinds" that carry a colour ──
   * Quests is a seventh wiki group with no kind colour of its own (see
   * DIRECTIONS.md), so slug('Quests') deliberately falls through to null: no
   * data-kind attribute, no top rule, no drop cap tint — it just reads plain. */
  const KIND_GROUPS = new Set(['people', 'places', 'groups', 'things', 'events', 'lore']);
  const kindOf = (a) => { const k = slug((a && a.group) || ''); return KIND_GROUPS.has(k) ? k : null; };
  /* A group's rtag span, now doubling as its kind mark when the group carries a colour. */
  const rtagAttrs = (a) => { const k = kindOf(a); return `class="qbw-rtag qbw-rtag--${esc(slug(a.group))}${k ? ' kind-mark' : ''}"${k ? ` data-kind="${k}"` : ''}`; };

  function O(opts) {
    const o = Object.assign({ view: 'player', viewer: 'Wren Halloway', compact: false }, opts || {});
    o.gm = o.view === 'gm';
    return o;
  }
  const attrs = (o) => ` data-qbw-view="${o.gm ? 'gm' : 'player'}" data-qbw-viewer="${esc(o.viewer)}"${o.compact ? ' data-qbw-compact="1"' : ''}`;
  /* State for components that re-render in place. */
  function stateAttrs(name, arg, o) {
    const keep = {};
    Object.keys(o).forEach((k) => { if (k !== 'gm' && k !== 'qb') keep[k] = o[k]; });
    keep._arg = arg === undefined ? null : arg;
    return ` data-qbw="${name}" data-qbw-opts="${esc(JSON.stringify(keep))}"${attrs(o)}`;
  }

  /* ── Lookup ─────────────────────────────────────────────────────────── */
  let cache = null;
  function idx() {
    const Q = DB();
    const arts = (Q.wiki && Q.wiki.articles) || [];
    if (cache && cache.src === arts && cache.n === arts.length && cache.rsrc === Q.rules) return cache;
    const byId = {}, byName = {}, rules = {}, rulesByName = {};
    arts.forEach((a) => {
      byId[a.id] = a;
      [a.title, a.playerTitle].concat(a.aliases || []).forEach((t) => { if (t && !byName[norm(t)]) byName[norm(t)] = a; });
    });
    (Q.rules || []).forEach((r) => {
      rules[r.id] = r;
      [r.title].concat(r.aliases || []).forEach((t) => { if (!rulesByName[norm(t)]) rulesByName[norm(t)] = r; });
    });
    cache = { src: arts, n: arts.length, rsrc: Q.rules, byId, byName, rules, rulesByName };
    return cache;
  }
  const art = (id) => idx().byId[id] || null;
  const rule = (id) => idx().rules[id] || null;
  function resolve(title) {
    const k = norm(title), I = idx();
    if (I.byName[k]) return { kind: 'article', a: I.byName[k] };
    if (I.rulesByName[k]) return { kind: 'rule', r: I.rulesByName[k] };
    return null;
  }
  const mainParty = () => (DB().parties || []).find((p) => p.main) || (DB().parties || [])[0];
  const isCurrent = (m) => { const s = m.spans[m.spans.length - 1]; return s && s.to == null; };
  function inParty(name, partyId) {
    const p = partyId ? (DB().parties || []).find((x) => x.id === partyId) : mainParty();
    return !!p && p.members.some((m) => m.name === name && isCurrent(m));
  }

  /* ── Visibility ─────────────────────────────────────────────────────── */
  function can(vis, o) {
    if (o.gm) return true;
    if (!vis || vis === 'all' || vis === 'everyone') return true;
    if (vis === 'gm') return false;
    if (vis === 'party') return inParty(o.viewer);
    if (vis.only) return vis.only.indexOf(o.viewer) >= 0;
    if (vis.party) return inParty(o.viewer, vis.party);
    return false;
  }
  function artVis(a) {
    if (a.handout) {
      const r = a.handout.reveal;
      if (!r) return 'gm';
      return r.to === 'everyone' ? 'all' : { only: r.to };
    }
    return a.vis || 'all';
  }
  const seeArt = (a, o) => !!a && can(artVis(a), o);
  function visLabel(vis) {
    if (!vis || vis === 'all' || vis === 'everyone') return 'Everyone';
    if (vis === 'gm') return 'GM only';
    if (vis === 'party') return `${mainParty().name} and the GM`;
    if (vis.only) return `Only ${vis.only.map(first).join(' and ')} and the GM`;
    return 'Some players';
  }
  const T = (a, o) => (o.gm || !a.playerTitle ? a.title : a.playerTitle);
  /* IS-235: a person's pronouns sit beside their name, in an article's head
     and in its preview card -- from the page's own Pronouns field, or for a
     party member, the character's. Never on an item nobody has named. */
  const pronOf = (a) => {
    if (a.unidentified) return '';
    const f = (a.fields || []).find((x) => x.k === 'Pronouns' && !x.vis);
    if (f) return f.v;
    const p = (DB().party || []).find((x) => x.char === a.title);
    return p ? p.pron : '';
  };
  /* The custom icon set (#661) is optional: icons.js may not be loaded (or
   * may not know a name), so every call is guarded and falls back to no icon
   * at all rather than throwing. */
  const qi = (name) => (root.QBI ? root.QBI.svg(name, { cls: 'qi' }) : '');
  const gmTag = (text) => `<span class="qbw-gmtag">${qi('gm-only')}${esc(text || 'GM only')}</span>`;
  const GM_LABEL = 'GM only · players can’t see this';
  const gmBlock = (inner) => `<aside class="qbw-gm" aria-label="GM only"><div class="qbw-gm__label">${qi('gm-only') || '<span class="qbw-gm__icon" aria-hidden="true">◈</span>'}${GM_LABEL}</div>${inner}</aside>`;
  /* IS-127: a GM block is one case of a block for some people. The label says
     who, so a reader always knows the block is narrower than the page. */
  const forBlock = (who, inner) => `<aside class="qbw-gm qbw-for" aria-label="For ${esc(who.join(', '))} and the GM"><div class="qbw-gm__label">${qi('lock') || ''}For ${esc(who.join(', '))} and the GM</div>${inner}</aside>`;

  /* ── Sessions and dates ─────────────────────────────────────────────── */
  const sess = (n) => DB().sessions.find((s) => s.n === n);
  const sessTitle = (n) => { const s = sess(n); return s && s.title ? s.title : ''; };
  const wdate = (n, which) => { const c = DB().calendar.sessions[n]; return c ? c[which || 'start'] : null; };
  const sessName = (n) => (n === 0 ? 'Before play' : `Session ${n}`);
  function spanText(from, to) {
    if (to != null) return from === 0 ? `Before play – Session ${to}` : (from === to ? `Session ${from}` : `Sessions ${from}–${to}`);
    return from === 0 ? 'Since before play' : `Since Session ${from}`;
  }

  /* ── Links ──────────────────────────────────────────────────────────── */
  function artLink(a, o, text, section) {
    const shown = text || T(a, o);
    const secSlug = section ? slug(section) : '';
    const gm = artVis(a) === 'gm';
    return `<a href="#${esc(a.id)}${secSlug ? '/' + esc(secSlug) : ''}" class="qbw-link${gm ? ' qbw-link--gm' : ''}" data-qbw-article="${esc(a.id)}"${secSlug ? ` data-qbw-section="${esc(secSlug)}"` : ''} data-preview="${esc(a.id)}">${esc(shown)}${!text && section ? `<span class="qbw-link__sec"> › ${esc(section)}</span>` : ''}${gm ? '<span class="qbw-vh"> (GM only)</span>' : ''}</a>`;
  }
  const ruleLink = (r, text) => `<a href="#${esc(r.id)}" class="qbw-link qbw-link--rules" data-qbw-rule="${esc(r.id)}" data-preview="rule:${esc(r.id)}">${esc(text || r.title)}<span class="qbw-rtag" aria-hidden="true">Rules</span><span class="qbw-vh"> (rules entry)</span></a>`;
  const wantedLink = (title, text) => `<a href="#new/${esc(slug(title))}" class="qbw-link qbw-link--wanted" data-qbw-wanted="${esc(title)}" data-preview="wanted:${esc(title)}">${esc(text || title)}<span class="qbw-new" aria-hidden="true">new</span><span class="qbw-vh"> (no page yet)</span></a>`;
  function linkHtml(target, text, section, o) {
    const r = resolve(target);
    if (r && r.kind === 'article') {
      if (!seeArt(r.a, o)) return esc(text || target);
      const named = norm(target) === norm(r.a.title) || norm(target) === norm(r.a.playerTitle || '');
      return artLink(r.a, o, text || (named ? '' : target), section);
    }
    if (r && r.kind === 'rule') return ruleLink(r.r, text);
    return wantedLink(target, text);
  }
  /* A reference in data: an article id, a party id ('party:<id>'), or a title. */
  function refLink(target, o) {
    if (String(target).indexOf('party:') === 0) {
      const p = (DB().parties || []).find((x) => x.id === target.slice(6));
      return p ? `<span class="qbw-party-ref">${esc(p.name)}</span>` : '';
    }
    const a = art(target);
    if (a) return seeArt(a, o) ? artLink(a, o) : '';
    const rr = rule(target);
    if (rr) return ruleLink(rr);
    return linkHtml(target, null, null, o);
  }
  const refVisible = (target, o) => { const a = art(target); return !a || seeArt(a, o); };
  function parseLink(inner) {
    const bar = inner.indexOf('|');
    const tgt = bar >= 0 ? inner.slice(0, bar) : inner;
    const text = bar >= 0 ? inner.slice(bar + 1).trim() : '';
    const hash = tgt.indexOf('#');
    return { title: (hash >= 0 ? tgt.slice(0, hash) : tgt).trim(), section: hash >= 0 ? tgt.slice(hash + 1).trim() : '', text };
  }

  /* ── Markdown ───────────────────────────────────────────────────────── */
  function inline(src, o) {
    const keep = [];
    const PH = String.fromCharCode(0xE000);
    const put = (html) => PH + (keep.push(html) - 1) + PH;
    let s = String(src == null ? '' : src);
    s = s.replace(/`([^`]+)`/g, (m, c) => put(`<code>${esc(c)}</code>`));
    s = s.replace(/\[\[([^\]\n]+?)\]\]/g, (m, inner) => { const L = parseLink(inner); return put(linkHtml(L.title, L.text, L.section, o)); });
    s = esc(s)
      .replace(/\*\*(?=\S)(.+?)\*\*/g, '<strong>$1</strong>')
      .replace(/~~(?=\S)(.+?)~~/g, '<del>$1</del>')
      .replace(/(^|[^*\w])\*(?=\S)(.+?)\*(?!\w)/g, '$1<em>$2</em>')
      .replace(/(^|[^\w])_(?=\S)(.+?)_(?!\w)/g, '$1<em>$2</em>');
    return s.split(PH).map((part, i) => (i % 2 ? keep[+part] : part)).join('');
  }
  const stripGm = (src, viewer) => String(src || '').replace(/\r\n?/g, '\n').replace(/^[ \t]*:::[ \t]*(gm|for[ \t]([^\n]*))[ \t]*\n[\s\S]*?\n[ \t]*:::[ \t]*(\n|$)/gim,
    (m, kind, who) => (who && viewer && who.split(/\s*,\s*/).some((w) => norm(w) === norm(viewer)) ? m : ''));
  function plain(src, o) {
    return String(src || '').replace(/\[\[([^\]\n]+?)\]\]/g, (m, inner) => {
      const L = parseLink(inner);
      if (L.text) return L.text;
      const r = resolve(L.title);
      return r && r.kind === 'article' && seeArt(r.a, o) && norm(L.title) === norm(r.a.title) ? T(r.a, o) : L.title;
    }).replace(/:::\s*gm|:::/gi, ' ').replace(/[*_~`#>]/g, '').replace(/\s+/g, ' ').trim();
  }
  function splitRow(line) {
    const PH2 = String.fromCharCode(0xE001);
    const safe = line.trim().replace(/\[\[[^\]]*\]\]/g, (m) => m.split('|').join(PH2)).replace(/^\||\|$/g, '');
    return safe.split('|').map((c) => c.split(PH2).join('|').trim());
  }
  const LIST_RE = /^([-*+]|\d+[.)])\s+(.*)$/;
  function blocks(lines, o, prefix) {
    let out = '', i = 0;
    const para = [];
    const flush = () => { if (para.length) { out += `<p>${inline(para.join(' '), o)}</p>`; para.length = 0; } };
    while (i < lines.length) {
      const t = lines[i].trim();
      let m;
      if (/^:::\s*gm\s*$/i.test(t)) {
        flush();
        const inner = [];
        i++;
        while (i < lines.length && lines[i].trim() !== ':::') inner.push(lines[i++]);
        i++;
        if (o.gm) out += gmBlock(blocks(inner, o, prefix));
        continue;
      }
      if ((m = /^:::\s*for\s+(.+?)\s*$/i.exec(t))) {
        flush();
        const who = m[1].split(/\s*,\s*/).filter(Boolean);
        const inner = [];
        i++;
        while (i < lines.length && lines[i].trim() !== ':::') inner.push(lines[i++]);
        i++;
        if (o.gm || who.some((w) => norm(w) === norm(o.viewer))) out += forBlock(who, blocks(inner, o, prefix));
        continue;
      }
      if (!t) { flush(); i++; continue; }
      if ((m = /^(#{1,6})\s+(.+?)\s*#*$/.exec(t))) {
        flush();
        const lvl = Math.min(6, Math.max(o.minHeading || 2, m[1].length));
        out += `<h${lvl} id="${esc(prefix + slug(m[2]))}" data-qbw-heading="${esc(slug(m[2]))}">${inline(m[2], o)}</h${lvl}>`;
        i++; continue;
      }
      if (/^(-{3,}|\*{3,})$/.test(t)) { flush(); out += '<hr>'; i++; continue; }
      if (/^```/.test(t)) {
        flush();
        const code = [];
        i++;
        while (i < lines.length && !/^```/.test(lines[i].trim())) code.push(lines[i++]);
        i++;
        out += `<pre class="qbw-code"><code>${esc(code.join('\n'))}</code></pre>`;
        continue;
      }
      if (/^>/.test(t)) {
        flush();
        const q = [];
        while (i < lines.length && /^>/.test(lines[i].trim())) q.push(lines[i++].trim().replace(/^>\s?/, ''));
        out += `<blockquote>${blocks(q, o, prefix)}</blockquote>`;
        continue;
      }
      if (/^\|.*\|$/.test(t) && i + 1 < lines.length && /^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?$/.test(lines[i + 1].trim())) {
        flush();
        const head = splitRow(t);
        const align = splitRow(lines[i + 1]).map((c) => (/^:-+:$/.test(c) ? 'center' : /-:$/.test(c) ? 'right' : ''));
        const al = (j) => (align[j] ? ` style="text-align:${align[j]}"` : '');
        i += 2;
        const rows = [];
        while (i < lines.length && /^\|.*\|$/.test(lines[i].trim())) rows.push(splitRow(lines[i++]));
        out += `<div class="qbw-table-wrap"><table><thead><tr>${head.map((c, j) => `<th${al(j)}>${inline(c, o)}</th>`).join('')}</tr></thead><tbody>${rows.map((r) => `<tr>${head.map((h, j) => `<td${al(j)}>${inline(r[j] || '', o)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
        continue;
      }
      if ((m = LIST_RE.exec(t))) {
        flush();
        const ordered = /\d/.test(m[1]);
        const items = [];
        while (i < lines.length) {
          const tt = lines[i].trim();
          const mm = LIST_RE.exec(tt);
          if (mm && /\d/.test(mm[1]) === ordered) { items.push(mm[2]); i++; continue; }
          if (tt && !mm && /^\s{2,}/.test(lines[i]) && items.length) { items[items.length - 1] += ' ' + tt; i++; continue; }
          break;
        }
        const isTask = items.some((x) => /^\[[ xX]\]\s/.test(x));
        out += `<${ordered ? 'ol' : 'ul'}${isTask ? ' class="qbw-tasks"' : ''}>${items.map((x) => {
          const tm = /^\[([ xX])\]\s+(.*)$/.exec(x);
          if (tm) {
            const done = tm[1] !== ' ';
            return `<li class="qbw-task${done ? ' qbw-task--done' : ''}"><span class="qbw-task__box" role="img" aria-label="${done ? 'Done' : 'Not done'}">${done ? '✓' : ''}</span><span>${inline(tm[2], o)}</span></li>`;
          }
          return `<li>${inline(x, o)}</li>`;
        }).join('')}</${ordered ? 'ol' : 'ul'}>`;
        continue;
      }
      para.push(t);
      i++;
    }
    flush();
    return out;
  }
  QBW.md = (src, opts) => {
    const o = O(opts);
    const lines = String(src == null ? '' : src).replace(/\r\n?/g, '\n').split('\n');
    return `<div class="qbw qbw-md"${attrs(o)}>${blocks(lines, o, o.idPrefix || '')}</div>`;
  };
  /* One link, resolved like [[title|text]]. Unlike md(), where the words are
   * the author's, a helper call names its target itself, so a page this
   * viewer can't see renders as the explicit `text` if one was given, else as
   * nothing (''): the title never comes back. */
  QBW.link = (title, text, opts) => {
    const o = O(typeof text === 'object' && text ? text : opts);
    const L = parseLink(String(title));
    const shown = typeof text === 'string' ? text : L.text;
    const r = resolve(L.title);
    if (r && r.kind === 'article' && !seeArt(r.a, o)) return shown ? esc(shown) : '';
    return linkHtml(L.title, shown, L.section, o);
  };
  QBW.esc = esc;
  QBW.can = (vis, opts) => can(vis, O(opts));
  /* What a player may see of a record: GM blocks, GM-only fields,
   * relationships, members, timeline items, objectives and markers removed,
   * unshared stats dropped, an unidentified item under its apparent name. */
  function playerCopy(a, o) {
    const c = JSON.parse(JSON.stringify(a));
    if (a.playerTitle) c.title = a.playerTitle;
    if (a.body) c.body = stripGm(a.body);
    ['fields', 'relationships', 'members', 'timeline'].forEach((k) => {
      if (Array.isArray(c[k])) c[k] = c[k].filter((x) => can(x.vis, o) && (!x.target || refVisible(x.target, o)));
    });
    if (c.quest) {
      c.quest.objectives = (c.quest.objectives || []).filter((x) => can(x.vis, o));
      c.quest.markers = (c.quest.markers || []).filter((mid) => { const m = markerById(mid); return !!m && can(m.vis, o); });
    }
    if (!a.statShared) { delete c.statblock; delete c.statSource; }
    return c;
  }
  /* get(id)        the raw record, GM-level (kept as it was, for pages that
   *                read structure such as .group or .appearances). Never
   *                render its text to a player.
   * get(id, opts)  what that viewer may see: null for a page they can't see,
   *                the raw record in gm view, a playerCopy() in player view.
   * Rules entries are public and come back the same either way. */
  QBW.get = (id, opts) => {
    const a = art(id);
    if (!a) return rule(id);
    if (opts === undefined) return a;
    const o = O(opts);
    if (!seeArt(a, o)) return null;
    return o.gm ? a : playerCopy(a, o);
  };
  /* The title this viewer sees: an unidentified item's apparent name in
   * player view, and '' (empty) for a page the viewer can't see: GM-only, or
   * a handout revealed to someone else. */
  QBW.title = (id, opts) => { const a = art(id), o = O(opts); return a && seeArt(a, o) ? T(a, o) : ''; };

  /* ── Articles ───────────────────────────────────────────────────────── */
  const hidden = (o, what) => `<div class="qbw qbw-empty"${attrs(o)}>${esc(what || 'The GM hasn’t shared this page.')}</div>`;
  const chip = (label, tone) => `<span class="chip qbw-chip${tone ? ' qbw-chip--' + tone : ''}">${esc(label)}</span>`;
  const unidChip = () => `<span class="chip chip--warn qbw-chip">${qi('warning')}Unidentified</span>`;
  const sessChip = (n, text) => `<span class="qbw-sess" title="${esc(sessTitle(n))}">${esc(text || (n === 0 ? 'Before play' : 'S' + n))}</span>`;

  QBW.body = (id, opts) => {
    const o = O(opts), a = art(id);
    if (!seeArt(a, o)) return hidden(o);
    /* No text (for this viewer): say so quietly and offer to start, rather
     * than repeating the summary articleHead() already shows. */
    if (!String((o.gm ? a.body : stripGm(a.body)) || '').trim()) {
      return `<div class="qbw qbw-body-empty"${attrs(o)}><p>Nobody has written this page yet.</p><button type="button" class="btn btn--sm" data-qbw-article="${esc(a.id)}" data-qbw-edit>Start writing it</button></div>`;
    }
    const html = QBW.md(a.body, Object.assign({}, opts, { idPrefix: o.idPrefix || '' }));
    const kind = kindOf(a);
    /* The initial's drop cap needs the article's kind on the same element md()
     * wraps its prose in, so the CSS var it reads (--kind) resolves here. */
    return html.replace('class="qbw qbw-md"', `class="qbw qbw-md initial"${kind ? ` data-kind="${kind}"` : ''}`);
  };

  QBW.articleHead = (id, opts) => {
    const o = O(opts), a = art(id);
    if (!seeArt(a, o)) return hidden(o);
    const lvl = o.level || 1;
    const gm = artVis(a) === 'gm';
    const aliases = (a.aliases || []).filter((x) => norm(x) !== norm(T(a, o)));
    const chips = (a.status || []).map((s) => chip(s.label, s.tone)).join('');
    const unid = a.unidentified && o.gm
      ? `<p class="qbw-gmrow qbw-unid">${gmTag()} Unidentified. Players see <b>${esc(a.playerTitle)}</b>; the page title above is the truth.</p>` : '';
    const shared = a.handout && a.handout.reveal && a.handout.reveal.to !== 'everyone' && !o.gm
      ? chip(a.handout.reveal.to.length === 1 ? 'Just you' : `Shared with ${a.handout.reveal.to.map(first).join(', ')}`, 'accent') : '';
    const kind = kindOf(a);
    return `<header class="qbw qbw-head kind-head${gm ? ' qbw-head--gm' : ''}"${kind ? ` data-kind="${kind}"` : ''}${attrs(o)}>
      <div class="qbw-head__eyebrow"><span class="label">${esc(a.type)} · ${esc(a.group)}</span>${gm ? gmTag('GM-only page') : ''}</div>
      <h${lvl} class="qbw-head__title">${esc(T(a, o))}${pronOf(a) ? ` <span class="qbw-head__pron">${esc(pronOf(a))}</span>` : ''}</h${lvl}>
      ${aliases.length ? `<p class="qbw-head__aka">Also called ${aliases.map((x) => `<span>${esc(x)}</span>`).join(', ')}</p>` : ''}
      <p class="qbw-head__sum">${inline(a.summary, o)}</p>
      ${chips || shared ? `<div class="qbw-head__chips">${chips}${shared}</div>` : ''}
      ${unid}
    </header>`;
  };

  function holderOf(a) {
    const c = a.custody;
    return c && c.length ? c[c.length - 1] : null;
  }
  function markersFor(id, o) {
    const M = DB().maps;
    return M.markers.filter((m) => (m.article === id || m.org === id) && can(m.vis, o) && can((M.list.find((x) => x.id === m.map) || {}).vis, o));
  }
  const mapName = (id) => { const m = DB().maps.list.find((x) => x.id === id); return m ? m.name : id; };
  const repNow = (orgId) => {
    const R = DB().reputation, tr = R && R.tracks.find((t) => t.org === orgId);
    return tr ? tr.history[tr.history.length - 1] : null;
  };

  QBW.infobox = (id, opts) => {
    const o = O(opts), a = art(id);
    if (!seeArt(a, o)) return hidden(o);
    const rows = (a.fields || []).filter((f) => can(f.vis, o)).map((f) => {
      const g = f.vis === 'gm';
      return `<div class="qbw-info__row${g ? ' qbw-gmrow' : ''}"><dt>${esc(f.k)}${g ? ' ' + gmTag() : ''}</dt><dd>${inline(f.v, o)}</dd></div>`;
    }).join('');
    let extra = '';
    const h = holderOf(a);
    if (h && !(a.fields || []).some((f) => f.k === 'Holder')) extra += `<div class="qbw-info__row"><dt>Held by</dt><dd>${esc(h.who)} · since Session ${h.s}</dd></div>`;
    if (a.members) {
      const ms = a.members.filter((m) => can(m.vis, o) && refVisible(m.target, o));
      const cur = ms.filter((m) => m.to == null), past = ms.filter((m) => m.to != null);
      const row = (m) => `<li class="qbw-info__mem${m.vis === 'gm' ? ' qbw-gmrow' : ''}${m.to != null ? ' qbw-info__mem--former' : ''}">${refLink(m.target, o)}${m.vis === 'gm' ? ' ' + gmTag() : ''}<span class="qbw-info__role">${esc(m.role)}${m.rank ? ' · ' + esc(m.rank) : ''}</span><span class="qbw-info__span">${esc(spanText(m.from, m.to))}${m.reason ? ' · ' + esc((DB().memberReasons || {})[m.reason] || m.reason) : ''}${m.note ? ' · ' + esc(m.note) : ''}</span></li>`;
      extra += `<div class="qbw-info__block"><span class="label">Members · ${cur.length}</span><ul class="qbw-info__list">${cur.map(row).join('')}</ul>${past.length ? `<span class="label">Former members</span><ul class="qbw-info__list">${past.map(row).join('')}</ul>` : ''}</div>`;
    }
    if (a.subgroups && a.subgroups.length) extra += `<div class="qbw-info__row"><dt>Sub-groups</dt><dd>${a.subgroups.map((s) => refLink(s, o)).filter(Boolean).join(', ')}</dd></div>`;
    if (a.parent) extra += `<div class="qbw-info__row"><dt>Part of</dt><dd>${refLink(a.parent, o)}</dd></div>`;
    if (a.rival) extra += `<div class="qbw-info__row"><dt>Rival</dt><dd>${refLink(a.rival, o)}</dd></div>`;
    const rep = repNow(a.id);
    if (rep) extra += `<div class="qbw-info__row"><dt>Party standing</dt><dd>${chip(rep.level, /Dis|Hat|Hun/.test(rep.level) ? 'warn' : 'accent')} since Session ${rep.s}</dd></div>`;
    if (a.rule && rule(a.rule)) extra += `<div class="qbw-info__row"><dt>Based on</dt><dd>Rules entry ${ruleLink(rule(a.rule))}</dd></div>`;
    const mk = markersFor(a.id, o);
    if (a.map || mk.length) {
      const btns = [];
      if (a.map && can((DB().maps.list.find((x) => x.id === a.map) || {}).vis, o)) btns.push(`<button type="button" class="btn btn--sm" data-qbw-nav-map="${esc(a.map)}">Open the ${esc(mapName(a.map))} map</button>`);
      mk.slice(0, 6).forEach((m) => btns.push(`<button type="button" class="qbw-info__mk${m.vis === 'gm' ? ' qbw-gmrow' : ''}" data-qbw-nav-map="${esc(m.map)}" data-qbw-nav-marker="${esc(m.id)}"><span class="qbw-kind qbw-kind--${m.kind}" aria-hidden="true"></span>${esc(m.label)} <span class="faint">· ${esc(mapName(m.map))}</span>${m.vis === 'gm' ? ' ' + gmTag() : ''}</button>`));
      extra += `<div class="qbw-info__block"><span class="label">${a.org || a.members ? 'Holdings on the map' : 'On the map'}</span><div class="qbw-info__mks">${btns.join('')}</div></div>`;
    }
    return `<aside class="qbw qbw-info"${attrs(o)}>
      <div class="qbw-info__title">${esc(T(a, o))}</div>
      <div class="qbw-info__type">${esc(a.type)}</div>
      <dl class="qbw-info__dl">${rows}</dl>${extra}
    </aside>`;
  };

  /* ── Stat block (PF2e layout from a Foundry-shaped actor) ───────────── */
  const SIZE = { tiny: 'Tiny', sm: 'Small', med: 'Medium', lg: 'Large', huge: 'Huge', grg: 'Gargantuan' };
  const sign = (n) => (n >= 0 ? '+' + n : '−' + Math.abs(n));
  const cap = (s) => String(s).charAt(0).toUpperCase() + String(s).slice(1);
  const traitText = (t) => t.replace(/^range-increment-(\d+)$/, 'range increment $1 feet').replace(/^two-hand-(d\d+)$/, 'two-hand $1').replace(/-/g, ' ');
  const GLYPH = { 1: ['◆', 'Single action'], 2: ['◆◆', 'Two actions'], 3: ['◆◆◆', 'Three actions'], reaction: ['⟲', 'Reaction'], free: ['◇', 'Free action'] };
  const glyph = (k) => (GLYPH[k] ? `<span class="qbw-act" role="img" aria-label="${GLYPH[k][1]}">${GLYPH[k][0]}</span>` : '');
  function provenance(a, o) {
    const p = a.statSource;
    if (!p) return '';
    if (p.source === 'foundry-export') return `<div class="qbw-sb__prov"><span class="qbw-sb__src">Foundry export</span> Imported ${esc(p.importedAt)} · ${p.linked ? 'linked: re-imports update it' : 'not linked: edits here stay here'}</div>`;
    const r = rule(p.rule);
    return `<div class="qbw-sb__prov"><span class="qbw-sb__src">Rules entry</span> Based on ${r ? ruleLink(r) : 'a rules entry'} — Make it mine${p.note ? `. ${esc(p.note)}` : ''}</div>`;
  }
  QBW.statBlock = (id, opts) => {
    const o = O(opts), a = art(id);
    if (!seeArt(a, o) || !a.statblock) return '';
    const S = a.statblock, sy = S.system;
    if (!o.gm && !a.statShared) {
      return `<section class="qbw qbw-sb qbw-sb--hidden"${attrs(o)}><div class="qbw-sb__bar"><span class="qbw-sb__name">${esc(T(a, o))}</span></div><p class="qbw-sb__none">The GM hasn’t shared these stats.</p></section>`;
    }
    const tr = sy.traits || {};
    const traits = [];
    if (tr.rarity && tr.rarity !== 'common') traits.push(`<span class="qbw-trait qbw-trait--${esc(tr.rarity)}">${esc(cap(tr.rarity))}</span>`);
    if (tr.size) traits.push(`<span class="qbw-trait qbw-trait--size">${esc(SIZE[tr.size.value] || tr.size.value)}</span>`);
    (tr.value || []).forEach((t) => traits.push(`<span class="qbw-trait">${esc(cap(t))}</span>`));
    const at = sy.attributes;
    const skills = Object.keys(sy.skills || {}).sort().map((k) => `${esc(sy.skills[k].label || cap(k))} ${sign(sy.skills[k].base)}`).join(', ');
    const ab = ['str', 'dex', 'con', 'int', 'wis', 'cha'].map((k) => `<b>${cap(k)}</b> ${sign(sy.abilities[k].mod)}`).join(', ');
    const items = S.items || [];
    const gear = items.filter((i) => i.type === 'equipment').map((i) => esc(i.name)).join(', ');
    const act = (i) => {
      const k = i.system.actionType.value;
      const g = k === 'action' ? glyph(i.system.actions.value) : k === 'passive' ? '' : glyph(k);
      const t = (i.system.traits.value || []).length ? ` (${i.system.traits.value.map(traitText).join(', ')})` : '';
      const d = esc(i.system.description.value).replace(/\b(Trigger|Effect|Saving Throw|Maximum Duration|Stage \d)\b/g, '<b>$1</b>');
      return `<p class="qbw-sb__line qbw-sb__ab"><b>${esc(i.name)}</b> ${g}${esc(t)} ${d}</p>`;
    };
    const defensive = items.filter((i) => i.type === 'action' && ['reaction', 'free', 'passive'].indexOf(i.system.actionType.value) >= 0);
    const offensive = items.filter((i) => i.type === 'action' && i.system.actionType.value === 'action');
    const strikes = items.filter((i) => i.type === 'melee').map((i) => {
      const ranged = !!i.system.range;
      const dmg = i.system.damageRolls.map((d) => `${esc(d.damage)} ${esc(d.damageType)}`).join(' plus ') + ((i.system.attackEffects || []).length ? ' plus ' + i.system.attackEffects.map(esc).join(', ') : '');
      return `<p class="qbw-sb__line"><b>${ranged ? 'Ranged' : 'Melee'}</b> ${glyph(1)} ${esc(i.name)} ${sign(i.system.bonus.value)} (${i.system.traits.value.map(traitText).map(esc).join(', ')}), <b>Damage</b> ${dmg}</p>`;
    }).join('');
    const speeds = [`${at.speed.value} feet`].concat((at.speed.otherSpeeds || []).map((s) => `${s.type} ${s.value} feet`)).join(', ');
    const lang = sy.languages && (sy.languages.value || []).length ? `<p class="qbw-sb__line"><b>Languages</b> ${sy.languages.value.map((x) => esc(cap(x))).join(', ')}${sy.languages.details ? '; ' + esc(sy.languages.details) : ''}</p>` : '';
    return `<section class="qbw qbw-sb"${attrs(o)} aria-label="Stat block: ${esc(S.name)}">
      <div class="qbw-sb__bar"><span class="qbw-sb__name">${esc(S.name)}</span><span class="qbw-sb__lvl">Creature ${esc(sy.details.level.value)}</span></div>
      <div class="qbw-sb__traits">${traits.join('')}</div>
      <p class="qbw-sb__line"><b>Perception</b> ${sign(sy.perception.mod)}${(sy.perception.senses || []).length ? '; ' + sy.perception.senses.map(esc).join(', ') : ''}</p>
      ${lang}
      <p class="qbw-sb__line"><b>Skills</b> ${skills}</p>
      <p class="qbw-sb__line qbw-sb__abil">${ab}</p>
      ${gear ? `<p class="qbw-sb__line"><b>Items</b> ${gear}</p>` : ''}
      <hr class="qbw-sb__rule">
      <p class="qbw-sb__line"><b>AC</b> ${at.ac.value}; <b>Fort</b> ${sign(sy.saves.fortitude.value)}, <b>Ref</b> ${sign(sy.saves.reflex.value)}, <b>Will</b> ${sign(sy.saves.will.value)}</p>
      <p class="qbw-sb__line"><b>HP</b> ${at.hp.max}</p>
      ${defensive.map(act).join('')}
      <hr class="qbw-sb__rule">
      <p class="qbw-sb__line"><b>Speed</b> ${esc(speeds)}</p>
      ${strikes}${offensive.map(act).join('')}
      ${provenance(a, o)}
    </section>`;
  };

  QBW.relationships = (id, opts) => {
    const o = O(opts), a = art(id);
    if (!seeArt(a, o)) return hidden(o);
    const rows = (a.relationships || []).filter((r) => can(r.vis, o) && refVisible(r.target, o));
    if (!rows.length) return `<div class="qbw qbw-empty"${attrs(o)}>No relationships recorded.</div>`;
    return `<ul class="qbw qbw-rels"${attrs(o)}>${rows.map((r) => `<li class="qbw-rel${r.vis === 'gm' ? ' qbw-gmrow' : ''}">
      <span class="qbw-rel__kind">${esc(r.rel)}</span>
      <span class="qbw-rel__who">${refLink(r.target, o)}${r.vis === 'gm' ? ' ' + gmTag() : ''}</span>
      <span class="qbw-rel__span">${esc(spanText(r.from, r.to))}${r.note ? ` · ${esc(r.note)}` : ''}</span></li>`).join('')}</ul>`;
  };

  QBW.appearances = (id, opts) => {
    const o = O(opts), a = art(id);
    if (!seeArt(a, o)) return hidden(o);
    const ap = a.appearances || [];
    if (!ap.length) return `<div class="qbw qbw-empty"${attrs(o)}>Not seen in a session yet.</div>`;
    return `<ol class="qbw qbw-apps"${attrs(o)}>${ap.map((x) => {
      const d = wdate(x.s);
      return `<li class="qbw-app"><span class="qbw-app__n">${x.s}</span><span class="qbw-app__main"><span class="qbw-app__title">${esc(sessTitle(x.s) || sessName(x.s))}</span>${x.note ? `<span class="qbw-app__note">${esc(x.note)}</span>` : ''}</span><span class="qbw-app__when">${d ? esc(d.short) : ''}</span></li>`;
    }).join('')}</ol>`;
  };

  function backlinks(id, o) {
    const out = [];
    DB().wiki.articles.forEach((b) => {
      if (b.id === id || !seeArt(b, o)) return;
      const src = o.gm ? String(b.body || '') : stripGm(b.body);
      const texts = [src].concat((b.fields || []).filter((f) => can(f.vis, o)).map((f) => f.v));
      let hit = null;
      texts.forEach((t) => {
        if (hit) return;
        String(t).split(/(?<=[.!?])\s+|\n+/).forEach((sent) => {
          if (hit) return;
          const re = /\[\[([^\]\n]+?)\]\]/g;
          let m;
          while ((m = re.exec(sent))) {
            const r = resolve(parseLink(m[1]).title);
            if (r && r.kind === 'article' && r.a.id === id) { hit = sent; break; }
          }
        });
      });
      if (hit) out.push({ a: b, snip: plain(hit, o) });
    });
    return out;
  }
  QBW.mentionedIn = (id, opts) => {
    const o = O(opts), a = art(id);
    if (!seeArt(a, o)) return hidden(o);
    const bl = backlinks(id, o);
    if (!bl.length) return `<div class="qbw qbw-empty"${attrs(o)}>Nothing links here yet.</div>`;
    return `<ul class="qbw qbw-backs"${attrs(o)}>${bl.map((x) => `<li class="qbw-back${artVis(x.a) === 'gm' ? ' qbw-gmrow' : ''}">${artLink(x.a, o)} <span ${rtagAttrs(x.a)}>${esc(x.a.type)}</span>${artVis(x.a) === 'gm' ? ' ' + gmTag() : ''}<span class="qbw-back__snip">${esc(x.snip)}</span></li>`).join('')}</ul>`;
  };

  /* ── Timeline: two clocks ───────────────────────────────────────────── */
  function timelineItems(target, o) {
    const Q = DB();
    let items;
    if (target === 'campaign' || !target) {
      items = Q.timeline.slice();
      Q.wiki.articles.forEach((a) => (a.timeline || []).forEach((t) => items.push(Object.assign({ article: a.id }, t))));
      const seen = {};
      items = items.filter((t) => (seen[t.text] ? false : (seen[t.text] = true)));
    } else {
      const a = art(target);
      items = a ? (a.timeline || []).map((t) => Object.assign({ article: a.id }, t)) : [];
    }
    return items.filter((t) => can(t.vis, o) && (!t.article || seeArt(art(t.article), o)));
  }
  QBW.timeline = (target, opts) => {
    const o = O(opts);
    const tgt = target || 'campaign';
    if (tgt !== 'campaign' && !seeArt(art(tgt), o)) return hidden(o);
    const sort = o.sort === 'table' ? 'table' : 'world';
    const items = timelineItems(tgt, o).sort((x, y) => (sort === 'table'
      ? ((x.learned == null ? 999 : x.learned) - (y.learned == null ? 999 : y.learned)) || (x.date.sort - y.date.sort)
      : x.date.sort - y.date.sort));
    const cal = DB().calendar;
    let prev = null;
    const rows = items.map((t) => {
      let gap = '';
      if (sort === 'world' && prev && t.date.sort - prev.date.sort > 360 * 20) {
        const yrs = Math.round((t.date.sort - prev.date.sort) / 360);
        gap = `<li class="qbw-tl__gap" aria-hidden="true"><span>${yrs} years</span></li>`;
      }
      prev = t;
      const g = t.vis === 'gm';
      const link = tgt === 'campaign' && t.article && art(t.article) ? ` <span class="qbw-tl__about">${artLink(art(t.article), o)}</span>` : '';
      return `${gap}<li class="qbw-tl__item${g ? ' qbw-gmrow' : ''}">
        <span class="qbw-tl__date"><span class="qbw-tl__clock" aria-hidden="true">◷</span>${esc(t.date.label)}</span>
        <span class="qbw-tl__text">${esc(t.text)}${link}${g ? ' ' + gmTag() : ''}</span>
        <span class="qbw-tl__learned">${t.learned == null ? '<span class="qbw-sess qbw-sess--none">Not learned yet</span>' : `<span class="qbw-sess" title="${esc(sessTitle(t.learned))}">Learned in Session ${t.learned}</span>`}</span>
      </li>`;
    }).join('');
    return `<section class="qbw qbw-tl${sort === 'table' ? ' qbw-tl--table' : ''}"${stateAttrs('timeline', tgt, o)}>
      <div class="qbw-tl__head">
        <div class="qbw-tl__clocks">
          <span class="qbw-clock"><span class="label">In the world</span><b>${esc(cal.today.label)}</b></span>
          <span class="qbw-clock"><span class="label">At the table</span><b>After Session ${esc(DB().last.n)}</b></span>
        </div>
        <div class="qbw-seg" role="group" aria-label="Order the timeline by">
          <button type="button" data-qbw-tlsort="world" aria-pressed="${sort === 'world'}">When it happened</button>
          <button type="button" data-qbw-tlsort="table" aria-pressed="${sort === 'table'}">When we learned it</button>
        </div>
      </div>
      ${rows ? `<ol class="qbw-tl__list">${rows}</ol>` : '<p class="qbw-empty">Nothing on the timeline yet.</p>'}
    </section>`;
  };

  QBW.list = (group, opts) => {
    const o = O(opts);
    const arts = DB().wiki.articles.filter((a) => (group === 'all' || !group || a.group === group) && seeArt(a, o))
      .sort((x, y) => T(x, o).replace(/^(The|A) /, '').localeCompare(T(y, o).replace(/^(The|A) /, '')));
    return `<ul class="qbw qbw-rows"${attrs(o)}>${arts.map((a) => `<li class="qbw-row${artVis(a) === 'gm' ? ' qbw-gmrow' : ''}">
      <span class="qbw-row__main">${artLink(a, o)} <span ${rtagAttrs(a)}>${esc(a.type)}</span>${artVis(a) === 'gm' ? ' ' + gmTag() : ''}${a.unidentified ? (o.gm ? ` ${gmTag('Players see “' + a.playerTitle + '”')}` : ' ' + unidChip()) : ''}
      <span class="qbw-row__sum">${esc(a.summary)}</span></span></li>`).join('')}</ul>`;
  };

  /* ── Hover card ─────────────────────────────────────────────────────── */
  QBW.card = (ref, opts) => {
    const o = O(opts);
    const s = String(ref || '');
    if (s.indexOf('rule:') === 0) {
      const r = rule(s.slice(5));
      if (!r) return '';
      return `<div class="qbw-hc__in"><div class="qbw-hc__eyebrow"><span class="qbw-rtag">Rules</span> ${esc(r.kind)}</div><div class="qbw-hc__title">${esc(r.title)}</div><p class="qbw-hc__sum">${esc(r.summary)}</p><div class="qbw-hc__foot">${esc(r.source)}</div></div>`;
    }
    if (s.indexOf('wanted:') === 0) {
      const t = s.slice(7);
      return `<div class="qbw-hc__in qbw-hc--wanted"><div class="qbw-hc__eyebrow">No page yet</div><div class="qbw-hc__title">${esc(t)}</div><p class="qbw-hc__sum">Nobody has written this page. Anyone can start it.</p><div class="qbw-hc__foot"><span class="qbw-new">new</span> Create “${esc(t)}”</div></div>`;
    }
    const a = art(s);
    if (!seeArt(a, o)) return '';
    const h = holderOf(a);
    return `<div class="qbw-hc__in"><div class="qbw-hc__eyebrow">${esc(a.type)}${artVis(a) === 'gm' ? ' ' + gmTag() : ''}</div>
      <div class="qbw-hc__title">${esc(T(a, o))}${pronOf(a) ? ` <span class="qbw-hc__pron">${esc(pronOf(a))}</span>` : ''}</div>
      ${a.unidentified && o.gm ? `<div class="qbw-gmrow qbw-hc__unid">${gmTag()} Players see “${esc(a.playerTitle)}”</div>` : ''}
      <p class="qbw-hc__sum">${esc(a.summary)}</p>
      ${(a.status || []).length ? `<div class="qbw-hc__chips">${a.status.slice(0, 2).map((x) => chip(x.label, x.tone)).join('')}</div>` : ''}
      ${h ? `<div class="qbw-hc__foot">Held by ${esc(h.who)}</div>` : ''}</div>`;
  };

  /* ── Map ─────────────────────────────────────────────────────────────── */
  const KIND_NAME = { place: 'Place', event: 'Event', quest: 'Quest marker', holding: 'Tidewatch holding', note: 'Player note', portal: 'Travel link' };
  const filterKey = (m) => (m.kind === 'portal' ? 'place' : m.kind);
  const mapOf = (id) => DB().maps.list.find((x) => x.id === id) || null;
  const atlasOf = (mp) => DB().maps.atlases.find((a) => a.id === mp.atlas) || {};
  const seeMap = (mp, o) => !!mp && can(mp.vis, o) && can(atlasOf(mp).vis, o);
  const markerById = (id) => DB().maps.markers.find((x) => x.id === id) || null;
  const pct = (v, total) => `${(v / total * 100).toFixed(2)}%`;
  const andList = (xs) => (xs.length < 2 ? String(xs[0]) : `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}`);
  function chain(mp) {
    const c = [];
    let m = mp;
    while (m) { c.unshift(m); m = m.parent ? mapOf(m.parent) : null; }
    return c;
  }
  function ptOf(p) {
    if (p.at) { const m = markerById(p.at); return m ? { x: m.x, y: m.y } : null; }
    return { x: p.x, y: p.y };
  }
  function visLinks(m, o) {
    if (!m || !can(m.vis, o)) return [];
    return (m.links || []).map((l, i) => Object.assign({ i }, l)).filter((l) => {
      const t = markerById(l.marker);
      return can(l.vis, o) && seeMap(mapOf(l.map), o) && (!t || can(t.vis, o));
    });
  }
  const zoomTarget = (m, o) => (m.zoom && seeMap(mapOf(m.zoom), o) ? mapOf(m.zoom) : null);

  function markerHtml(m, mp, o, selId, plan) {
    const quiet = (plan && plan[m.id] && plan[m.id].cls) || '';
    const gm = m.vis === 'gm';
    const links = m.kind === 'portal' ? visLinks(m, o) : [];
    const z = zoomTarget(m, o);
    const what = z ? `opens the ${z.name} map`
      : links.length === 1 ? `travel link to ${mapOf(links[0].map).name}`
        : links.length > 1 ? `travel link, ${links.length} destinations` : KIND_NAME[m.kind];
    const note = m.kind === 'note' ? `, note by ${first(m.by)}, visible to ${visLabel(m.vis)}` : '';
    const cls = ['qbw-mk', `qbw-mk--${m.kind}`, m.town ? 'qbw-mk--town' : '', gm ? 'qbw-mk--gm' : '', z ? 'qbw-mk--zoom' : '',
      m.kind === 'note' && m.vis && m.vis.only ? 'qbw-mk--private' : '', quiet, labelUp(m.y, mp) ? 'qbw-mk--up' : '', m.id === selId ? 'is-sel' : '', m.id === o.focus ? 'is-arrived' : ''].filter(Boolean).join(' ');
    return `<button type="button" class="${cls}" style="left:${pct(m.x, mp.w)};top:${pct(m.y, mp.h)}" data-qbw-mk="${esc(m.id)}" data-qbw-key="mk-${esc(m.id)}" aria-label="${esc(m.label)}: ${esc(what)}${gm ? ', GM only' : ''}${esc(note)}"${m.id === selId ? ' aria-expanded="true"' : ''}><span class="qbw-mk__glyph" aria-hidden="true">${z ? '+' : ''}</span><span class="qbw-mk__label" aria-hidden="true">${esc(m.label)}</span></button>`;
  }

  /* The trail, collapsed: one stop per place, listing every session the party
   * was there, and each leg between two places drawn once however often it was
   * walked. A leg into a point marked `via` is the underground hop. */
  function trailModel(mp) {
    const out = [];
    (DB().maps.trail || []).forEach((t, ti) => {
      if (t.map !== mp.id) return;
      const stops = [], byKey = {}, legs = [], seenLeg = {};
      let prev = null;
      t.points.forEach((p, pi) => {
        const pt = ptOf(p);
        if (!pt) return;
        const key = pt.x + ',' + pt.y;
        let st = byKey[key];
        if (!st) { st = byKey[key] = { key, x: pt.x, y: pt.y, at: p.at || null, visits: [] }; stops.push(st); }
        if (p.s != null) st.visits.push({ s: p.s, end: !!p.end, via: p.via || null, days: p.days || null, pi });
        if (prev && prev !== st) {
          const lk = [prev.key, st.key].sort().join('|');
          if (!seenLeg[lk]) { seenLeg[lk] = 1; legs.push({ a: prev, b: st, via: p.via || null }); }
        }
        prev = st;
      });
      out.push({ ti, stops, legs });
    });
    return out;
  }
  function trailSvg(mp) {
    let s = '';
    trailModel(mp).forEach((t) => t.legs.forEach((l) => {
      const a = l.a, b = l.b, k = l.via ? 0.3 : 0.08;
      const cx = (a.x + b.x) / 2 - (b.y - a.y) * k, cy = (a.y + b.y) / 2 + (b.x - a.x) * k;
      s += `<path class="qbw-trail${l.via ? ' qbw-trail--under' : ''}" d="M${a.x} ${a.y}Q${cx.toFixed(1)} ${cy.toFixed(1)} ${b.x} ${b.y}"/>`;
      if (l.via) {
        const mx = 0.25 * a.x + 0.5 * cx + 0.25 * b.x, my = 0.25 * a.y + 0.5 * cy + 0.25 * b.y;
        s += `<g class="qbw-trail__hop" transform="translate(${mx.toFixed(1)} ${my.toFixed(1)})"><circle r="5.5"/><circle r="2.4"/></g>`;
      }
    }));
    return s;
  }
  function trailBadges(mp, sel) {
    let out = '';
    trailModel(mp).forEach((t) => t.stops.forEach((st) => {
      if (!st.visits.length) return;
      const ids = st.visits.map((v) => `trail:${t.ti}:${v.pi}`), id = ids[0];
      const ss = st.visits.map((v) => v.s);
      const cls = ['qbw-wp', ids.indexOf(sel) >= 0 ? 'is-sel' : '', st.visits.some((v) => v.via) ? 'qbw-wp--under' : '', ss.length > 1 ? 'qbw-wp--multi' : ''].filter(Boolean).join(' ');
      out += `<button type="button" class="${cls}" style="left:${pct(st.x, mp.w)};top:${pct(st.y, mp.h)}" data-qbw-trail="${id}" data-qbw-key="${id}" aria-label="Trail: ${ss.length > 1 ? 'Sessions ' + andList(ss) : 'Session ' + ss[0]}">${ss.join('<span class="qbw-wp__sep" aria-hidden="true">·</span>')}</button>`;
    }));
    return out;
  }

  function popHtml(mp, o, sel) {
    if (!sel) return '';
    const M = DB().maps;
    let title = '', kind = '', body = '', extra = '', actions = '', gm = false, x = 0, y = 0;
    if (sel.indexOf('trail:') === 0) {
      const parts = sel.split(':'), ti = +parts[1], pi = +parts[2];
      const t = trailModel(mp).find((q) => q.ti === ti);
      const st = t && t.stops.find((q) => q.visits.some((v) => v.pi === pi));
      if (!st) return '';
      x = st.x; y = st.y; kind = 'Party trail';
      const road = (v) => (v.days ? `${v.days} days on the road` : '');
      const line = (v, bare) => { const d = wdate(v.s, v.end ? 'end' : 'start'); return `Session ${v.s} · ${sessTitle(v.s)}${d ? ' · ' + d.short : ''}${road(v) && !bare ? ' · ' + road(v) : ''}`; };
      const at = st.at ? markerById(st.at) : null;
      const place = at && can(at.vis, o) ? at.label : '';
      if (st.visits.length === 1) {
        title = line(st.visits[0], true);
        body = [place, road(st.visits[0]), st.visits[0].via ? 'Came out here after one night underground, ninety miles from where the party went in.' : ''].filter(Boolean).join('. ');
      } else {
        title = `${place || 'This stop'} · ${st.visits.length} visits`;
        extra += `<ul class="qbw-pop__list">${st.visits.map((v) => `<li>${esc(line(v))}</li>`).join('')}</ul>`;
      }
    } else if (sel === 'here') {
      if (!M.here || M.here.map !== mp.id) return '';
      x = M.here.x; y = M.here.y; kind = 'The party'; title = M.here.label; body = M.here.line;
    } else {
      const m = markerById(sel);
      if (!m || m.map !== mp.id || !can(m.vis, o)) return '';
      x = m.x; y = m.y; gm = m.vis === 'gm';
      const a = m.article ? art(m.article) : null;
      const seeA = a && seeArt(a, o);
      title = m.label;
      kind = m.kind === 'quest' && m.quest && seeArt(art(m.quest), o) ? `Quest · ${T(art(m.quest), o)}` : KIND_NAME[m.kind];
      body = m.line || (seeA ? a.summary : '');
      if (m.s) extra += `<p class="qbw-pop__meta">Session ${m.s} · ${esc(sessTitle(m.s))}</p>`;
      if (m.kind === 'note') extra += `<div class="qbw-pop__vis"><span class="chip qbw-chip${m.vis && m.vis.only ? ' qbw-chip--warn' : ''}">${esc(visLabel(m.vis))}</span><span class="faint">Added by ${esc(first(m.by))}</span></div>`;
      if (m.org && m.kind === 'holding' && seeArt(art(m.org), o) && m.article !== m.org) extra += `<p class="qbw-pop__meta">Held by ${artLink(art(m.org), o)}</p>`;
      const z = zoomTarget(m, o);
      if (z) actions += `<button type="button" class="btn btn--sm btn--primary" data-qbw-zoom="${esc(z.id)}" data-qbw-from="${esc(m.id)}">Open the ${esc(z.name)} map</button>`;
      visLinks(m, o).forEach((l) => {
        actions += `<button type="button" class="btn btn--sm${l.vis === 'gm' ? ' qbw-gmrow' : ''}" data-qbw-travel="${esc(m.id)}" data-qbw-link="${l.i}">Travel to ${esc(mapOf(l.map).name)}${l.vis === 'gm' ? ' · GM only' : ''}</button>`;
      });
      if (seeA) actions += `<button type="button" class="btn btn--sm" data-qbw-article="${esc(a.id)}">Open ${esc(T(a, o))}</button>`;
      if (seeA && !z && m.town) extra += '<p class="qbw-pop__meta">No map of this place yet. Its marker opens the page.</p>';
    }
    const px = x / mp.w, py = y / mp.h;
    const cls = o.compact ? 'qbw-pop qbw-pop--sheet'
      : `qbw-pop${py < 0.45 ? ' qbw-pop--below' : ''}${px > 0.66 ? ' qbw-pop--left' : px < 0.34 ? ' qbw-pop--right' : ''}`;
    return `<div class="${cls}${gm ? ' qbw-pop--gm' : ''}" role="dialog" aria-label="${esc(title)}"${o.compact ? '' : ` style="left:${pct(x, mp.w)};top:${pct(y, mp.h)}"`}>
      ${o.compact ? '<div class="qbw-pop__grip" aria-hidden="true"></div>' : ''}
      <div class="qbw-pop__head"><span class="label">${esc(kind)}</span>${gm ? gmTag() : ''}<button type="button" class="qbw-pop__x" data-qbw-mkclose aria-label="Close">×</button></div>
      <div class="qbw-pop__title">${esc(title)}</div>
      ${body ? `<p class="qbw-pop__body">${esc(body)}</p>` : ''}${extra}
      ${actions ? `<div class="qbw-pop__actions">${actions}</div>` : ''}
    </div>`;
  }

  function noteBar(o) {
    const n = o.note;
    if (!n || !n.from) return '';
    const m = markerById(n.from);
    if (!m || !can(m.vis, o)) return '';
    if (n.type === 'travel') {
      const l = visLinks(m, o).find((x) => x.i === (n.link || 0));
      if (!l) return '';
      return `<div class="qbw-map__note${l.vis === 'gm' || m.vis === 'gm' ? ' qbw-gmrow' : ''}" role="status"><span class="qbw-map__noteic" aria-hidden="true">⤳</span><span>${esc(l.note)}</span></div>`;
    }
    const z = zoomTarget(m, o);
    if (!z) return '';
    const a = m.article && seeArt(art(m.article), o) ? art(m.article) : null;
    return `<div class="qbw-map__note" role="status"><span class="qbw-map__noteic" aria-hidden="true">⊕</span><span><b>${esc(z.name)}</b>${a ? ` · ${esc(a.summary)}` : ''}</span>${a ? `<button type="button" class="btn btn--sm btn--ghost" data-qbw-article="${esc(a.id)}">Open page</button>` : ''}</div>`;
  }

  const LEGEND = [['place', 'Place'], ['event', 'Event'], ['quest', 'Quest'], ['holding', 'Tidewatch holding'], ['note', 'Player note'], ['portal', 'Travel link'], ['party', 'The party'], ['trail', 'Party trail']];

  /* Always-on labels (the party, towns, travel links) must not collide.
   * The party label absorbs a town it is standing in ("The party is here ·
   * Fogshore"). The rest are placed in priority order and tested at two
   * scales, since labels are fixed-size text on a map that scales: one that
   * collides at desktop size (1.6 px per map unit) only shows on hover or
   * focus (qbw-mk--quiet); one that collides only at phone size (0.8 px per
   * unit) hides while the stage is narrower than 1.6 px per unit
   * (qbw-mk--quiet-sm, a container query). Overlap shrinks monotonically as
   * the map grows, so passing at 0.8 means passing at every larger size. */
  /* Labels sit under their marker, except in the bottom band of a map, where
   * they go above so they are never clipped by the map's lower edge. */
  const labelUp = (y, mp) => y / mp.h > 0.86;
  function labelPlan(markers, H, compact, mp) {
    const plan = {};
    const towns = markers.filter((m) => m.town), portals = markers.filter((m) => m.kind === 'portal');
    const order = [];
    if (H) {
      const near = towns.filter((m) => Math.abs(m.x - H.x) + Math.abs(m.y - H.y) < 32)[0];
      plan.here = { text: near ? `${H.label} · ${near.label}` : H.label };
      if (near) plan[near.id] = { cls: 'qbw-mk--quiet' };
      order.push({ id: 'here', x: H.x, y: H.y, text: plan.here.text });
    }
    towns.concat(portals).forEach((m) => { if (!plan[m.id]) order.push({ id: m.id, x: m.x, y: m.y, text: m.label }); });
    const drop = compact ? 12 : 9;
    [[1.6, 'qbw-mk--quiet'], [0.8, 'qbw-mk--quiet-sm']].forEach(([s, cls]) => {
      const placed = [];
      order.forEach((L) => {
        if (plan[L.id] && plan[L.id].cls) return;
        const w = (L.text.length * 6.3 + 12) / s, h = 18 / s, top = labelUp(L.y, mp) ? L.y - (drop + 18) / s : L.y + drop / s;
        const box = { l: L.x - w / 2, r: L.x + w / 2, t: top, b: top + h };
        if (placed.some((p) => box.l < p.r && box.r > p.l && box.t < p.b && box.b > p.t)) plan[L.id] = Object.assign(plan[L.id] || {}, { cls });
        else placed.push(box);
      });
    });
    return plan;
  }
  /* The whole map always fits its box: the stage keeps the map's aspect
   * ratio at the box's width, and never grows taller than `height` (default
   * 560px on desktop, none when compact); narrower than the box, it sits
   * centred like a sheet on a desk. Nothing is cropped at any width, and "The
   * party is here" is in view without scrolling. */
  QBW.map = (opts) => {
    const o = O(opts);
    const M = DB().maps;
    let mp = mapOf(o.map || o.start || 'coast');
    if (!seeMap(mp, o)) mp = mapOf('coast');
    o.map = mp.id;
    const off = o.off || [];
    const sel = o.sel || null;
    const atlas = atlasOf(mp);
    const atlases = M.atlases.filter((a) => can(a.vis, o));
    const maxH = o.height != null && o.height !== '' ? +o.height : (o.compact ? 0 : 560);
    const crumbs = chain(mp).map((c, i, arr) => (i === arr.length - 1
      ? `<span class="qbw-crumb is-here" aria-current="page"><span class="qbw-crumb__lvl">${esc(c.scale)}</span>${esc(c.name)}</span>`
      : `<button type="button" class="qbw-crumb" data-qbw-crumb="${esc(c.id)}" data-qbw-key="crumb-${esc(c.id)}"><span class="qbw-crumb__lvl">${esc(c.scale)}</span>${esc(c.name)}</button>`)).join('<span class="qbw-crumb__sep" aria-hidden="true">›</span>');
    const markers = M.markers.filter((m) => m.map === mp.id && can(m.vis, o) && off.indexOf(filterKey(m)) < 0);
    /* Counts what is drawn, so filters change it; no badge at zero. */
    const gmCount = o.gm ? markers.filter((m) => m.vis === 'gm').length : 0;
    const showTrail = off.indexOf('trail') < 0;
    const H = M.here && M.here.map === mp.id ? M.here : null;
    const plan = labelPlan(markers, H, o.compact, mp);
    const hereText = H ? plan.here.text : '';
    const here = H ? `<button type="button" class="qbw-mk qbw-mk--party${labelUp(H.y, mp) ? ' qbw-mk--up' : ''}${sel === 'here' ? ' is-sel' : ''}" style="left:${pct(H.x, mp.w)};top:${pct(H.y, mp.h)}" data-qbw-mk="here" data-qbw-key="mk-here" aria-label="${esc(hereText)}"><span class="qbw-mk__glyph" aria-hidden="true"></span><span class="qbw-mk__label" aria-hidden="true">${esc(hereText)}</span></button>` : '';
    const shapes = mp.shapes.map((s) => (s.k === 'text'
      ? `<text class="qbw-map__txt${s.small ? ' qbw-map__txt--sm' : ''}" x="${s.x}" y="${s.y}" text-anchor="middle">${esc(s.t)}</text>`
      : `<path class="qbw-map__${esc(s.k)}" d="${esc(s.d)}"/>`)).join('');
    const b = mp.bar;
    const svg = `<svg class="qbw-map__svg" viewBox="0 0 ${mp.w} ${mp.h}" preserveAspectRatio="xMidYMid meet" aria-hidden="true" focusable="false">${shapes}${showTrail ? trailSvg(mp) : ''}
      <g class="qbw-map__scale"><path d="M14 ${mp.h - 14}h${b.px}M14 ${mp.h - 18}v8M${14 + b.px} ${mp.h - 18}v8"/><text x="14" y="${mp.h - 22}">${esc(b.label)}</text></g>
      <g class="qbw-map__compass" transform="translate(${mp.w - 20} 30)"><path d="M0 -12L4 0 0 12 -4 0Z"/><text y="-15" text-anchor="middle">N</text></g></svg>`;
    const filters = M.filters.map(([k, l]) => `<button type="button" class="chip chip--btn qbw-fchip" data-qbw-mapfilter="${k}" data-qbw-key="f-${k}" aria-pressed="${off.indexOf(k) < 0}"><span class="qbw-kind qbw-kind--${k}" aria-hidden="true"></span>${esc(l)}</button>`).join('');
    const atlasSw = atlases.length > 1 ? `<div class="qbw-map__atlases" role="group" aria-label="Atlas">${atlases.map((a) => `<button type="button" class="chip chip--btn${a.vis === 'gm' ? ' qbw-chip--gm' : ''}" data-qbw-atlas="${esc(a.id)}" data-qbw-key="atlas-${esc(a.id)}" aria-pressed="${a.id === mp.atlas}">${esc(a.name)}${a.vis === 'gm' ? ' · GM only' : ''}${a.note ? ` · ${esc(a.note)}` : ''}</button>`).join('')}</div>` : '';
    const pop = popHtml(mp, o, sel);
    return `<div class="qbw qbw-map${o.compact ? ' qbw-map--compact' : ''}"${stateAttrs('map', null, o)}>
      <div class="qbw-map__top">
        <div class="qbw-map__where"><span class="label">Atlas · ${esc(atlas.name)}</span>${atlas.vis === 'gm' ? gmTag() : ''}
          <nav class="qbw-crumbs" aria-label="Map levels">${crumbs}</nav></div>
        ${gmCount ? `<span class="qbw-map__gmnote">GM view · ${gmCount} GM-only marker${gmCount > 1 ? 's' : ''} shown</span>` : ''}
      </div>
      ${atlasSw}
      <div class="qbw-map__filters" role="group" aria-label="Show on the map">${filters}</div>
      ${noteBar(o)}
      <div class="qbw-map__frame">
        <div class="qbw-map__scroll"${maxH ? ` style="max-height:${maxH}px"` : ''}>
          <div class="qbw-map__stage" style="--qbw-ratio:${(mp.h / mp.w * 100).toFixed(2)}%${maxH ? `;max-width:${Math.round(maxH * mp.w / mp.h)}px` : ''}">
            ${svg}${markers.map((m) => markerHtml(m, mp, o, sel, plan)).join('')}${here}${showTrail ? trailBadges(mp, sel) : ''}
            ${o.compact ? '' : pop}
          </div>
        </div>
        ${o.compact ? pop : ''}
      </div>
      <div class="qbw-map__legend" aria-hidden="true">${LEGEND.map(([k, l]) => `<span><span class="qbw-kind qbw-kind--${k}"></span>${l}</span>`).join('')}${o.gm ? '<span><span class="qbw-kind qbw-kind--gm"></span>GM only</span>' : ''}<span class="qbw-map__lvl">${esc(mp.scale)} · scale bar ${esc(b.label)}</span></div>
    </div>`;
  };

  /* ── Party ───────────────────────────────────────────────────────────── */
  const partyById = (id) => (DB().parties || []).find((p) => p.id === (id || (mainParty() || {}).id)) || null;
  const reason = (k) => (DB().memberReasons || {})[k] || k;
  const maxSession = () => Math.max.apply(null, DB().sessions.map((s) => s.n));
  const fmt = (n) => String(Math.abs(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  const exp = (label, panel, cls) => `<div class="qbw-expwrap" data-qbw-exp><button type="button" class="qbw-exp" data-qbw-toggle aria-expanded="false"><span class="qbw-exp__chev" aria-hidden="true">▸</span>${label}</button><div class="qbw-exp__panel${cls ? ' ' + cls : ''}" data-qbw-panel hidden>${panel}</div></div>`;

  QBW.party = (partyId, opts) => {
    const o = O(opts), p = partyById(partyId);
    if (!p) return '';
    const base = p.base || {};
    const baseArt = base.article && seeArt(art(base.article), o) ? art(base.article) : null;
    const moves = (p.fund && p.fund.moves) || [];
    const xp = p.xp || {};
    const rel = (list) => (list || []).filter((x) => can(x.vis, o) && refVisible(x.target, o)).map((x) => `<li class="${x.vis === 'gm' ? 'qbw-gmrow' : ''}">${refLink(x.target, o)}${x.vis === 'gm' ? ' ' + gmTag() : ''}${x.note ? ` <span class="faint">· ${esc(x.note)}</span>` : ''}</li>`).join('');
    const allies = rel(p.allies), enemies = rel(p.enemies);
    const quests = (p.quests || []).map(art).filter((a) => seeArt(a, o));
    return `<section class="qbw qbw-party"${attrs(o)}>
      <div class="qbw-party__name">${esc(p.name)}</div>
      ${p.note ? `<p class="qbw-party__note">${esc(p.note)}</p>` : ''}
      <div class="qbw-party__grid">
        <div class="qbw-party__cell"><span class="label">Home base</span><div class="qbw-party__big">${esc(base.label || '—')}</div>${baseArt ? `<div class="qbw-party__note">${artLink(baseArt, o)}${base.note ? ' · ' + esc(base.note) : ''}</div>` : ''}</div>
        <div class="qbw-party__cell"><span class="label">Party fund</span><div class="qbw-party__big tnum">${fmt(p.fund.balance)} ${esc(p.fund.unit)}</div>
          ${moves.length ? exp(`Ledger movements · ${moves.length}`, `<ol class="qbw-fund">${moves.map((m) => `<li><span class="qbw-sess">S${m.s}</span><span class="qbw-fund__what">${esc(m.what)}</span><span class="qbw-amt${m.amt < 0 ? ' is-neg' : ''} tnum">${m.amt < 0 ? '−' : '+'}${fmt(m.amt)} ${esc(p.fund.unit)}</span></li>`).join('')}</ol>`) : ''}</div>
        <div class="qbw-party__cell"><span class="label">Level ${esc(xp.level)}</span>
          <div class="qbw-xp" role="img" aria-label="${xp.xp} of ${xp.next} XP towards level ${xp.level + 1}"><span style="width:${Math.round(xp.xp / xp.next * 100)}%"></span></div>
          <div class="qbw-party__note tnum">${xp.xp} / ${xp.next} XP${xp.note ? ` · ${esc(xp.note)}` : ''}</div></div>
      </div>
      ${allies || enemies ? `<div class="qbw-party__rel">${allies ? `<div><span class="label">Allies</span><ul class="qbw-party__list">${allies}</ul></div>` : ''}${enemies ? `<div><span class="label">Enemies</span><ul class="qbw-party__list">${enemies}</ul></div>` : ''}</div>` : ''}
      ${quests.length ? `<div><span class="label">Active quests</span><ul class="qbw-party__list">${quests.map((a) => `<li>${artLink(a, o)} <span class="faint">· ${esc(a.summary)}</span></li>`).join('')}</ul></div>` : ''}
    </section>`;
  };

  const END_GLYPH = { died: '†', left: '→', swapped: '⇄', retired: '⌂', captured: '⛓' };
  QBW.members = (partyId, opts) => {
    const o = O(opts), p = partyById(partyId);
    if (!p) return '';
    const N = maxSession();
    const cancelled = DB().sessions.filter((s) => s.state === 'cancelled').map((s) => s.n);
    const cur = p.members.filter(isCurrent), past = p.members.filter((m) => !isCurrent(m));
    const cols = [];
    for (let n = 1; n <= N; n++) cols.push(n);
    const head = `<div class="qbw-mem__row qbw-mem__row--head" aria-hidden="true"><span class="qbw-mem__who"><span class="label">Session</span></span>${cols.map((n) => `<span class="qbw-mem__h${cancelled.indexOf(n) >= 0 ? ' is-x' : ''}${n === N ? ' is-next' : ''}" style="grid-column:${n + 1}">${n}</span>`).join('')}</div>`;
    const row = (m) => {
      const a = m.article && seeArt(art(m.article), o) ? art(m.article) : null;
      const pr = a ? pronOf(a) : '';
      const who = (a ? artLink(a, o, m.name) : esc(m.name)) + (pr ? ` <span class="qbw-mem__pron">${esc(pr)}</span>` : '');
      const kind = m.kind === 'companion' ? `Companion${m.of ? ' of ' + first(m.of) : ''}` : m.kind === 'hireling' ? 'Hireling' : '';
      const meta = [m.cls, m.player ? 'played by ' + m.player : ''].filter(Boolean).join(' · ');
      const xs = cancelled.map((n) => `<span class="qbw-mem__x" style="grid-column:${n + 1}"></span>`).join('');
      const bars = m.spans.map((s) => {
        const to = s.to == null ? N : s.to;
        const end = s.to != null && END_GLYPH[s.out] ? `<span class="qbw-mem__end" aria-hidden="true">${END_GLYPH[s.out]}</span>` : '';
        return `<span class="qbw-mem__bar qbw-mem__bar--${esc(m.kind)}${s.to == null ? ' is-open' : ''}" style="grid-column:${Math.max(1, s.from) + 1} / ${to + 2}">${end}</span>`;
      }).join('');
      const abs = (m.absent || []).map((n) => `<span class="qbw-mem__abs" style="grid-column:${n + 1}" title="Missed Session ${n}"></span>`).join('');
      const story = m.spans.map((s) => [
        `${reason(s.in)} ${s.from === 0 ? 'before play' : 'in Session ' + s.from}${s.where ? ' at ' + s.where : ''}`,
        s.to != null ? `${reason(s.out)} ${s.out === 'died' ? 'in' : 'after'} Session ${s.to}` : '',
        s.note || '',
      ].filter(Boolean).join(' · ')).join('; ') + ((m.absent || []).length ? ` · missed Session ${m.absent.join(', ')}` : '');
      return `<li class="qbw-mem__item${isCurrent(m) ? '' : ' is-former'}">
        <div class="qbw-mem__row"><span class="qbw-mem__who"><span class="qbw-mem__name">${who}</span>${kind ? `<span class="qbw-mem__kind qbw-mem__kind--${esc(m.kind)}">${esc(kind)}</span>` : ''}<span class="qbw-mem__meta">${esc(meta)}</span></span>${xs}${bars}${abs}</div>
        <div class="qbw-mem__story">${esc(story)}</div></li>`;
    };
    return `<section class="qbw qbw-mem"${attrs(o)} aria-label="${esc(p.name)}: members over time">
      <div class="qbw-mem__title"><b>${esc(p.name)}</b> <span class="faint">${cur.length} current · ${past.length} former</span></div>
      <div class="qbw-scroll qbw-mem__scroll"><div class="qbw-mem__grid" style="--qbw-n:${N}">
        ${head}
        <div class="qbw-mem__sec label">Current</div><ol class="qbw-mem__list">${cur.map(row).join('')}</ol>
        ${past.length ? `<div class="qbw-mem__sec label">Former</div><ol class="qbw-mem__list">${past.map(row).join('')}</ol>` : ''}
      </div></div>
      <p class="qbw-mem__key" aria-hidden="true"><span><span class="qbw-mem__k qbw-mem__k--pc"></span>Character</span><span><span class="qbw-mem__k qbw-mem__k--companion"></span>Companion</span><span><span class="qbw-mem__k qbw-mem__k--hireling"></span>Hireling</span><span><span class="qbw-mem__k qbw-mem__k--x"></span>Cancelled</span><span><span class="qbw-mem__k qbw-mem__k--abs"></span>Missed</span><span>† died · → left · ⇄ swapped</span></p>
    </section>`;
  };

  QBW.items = (partyId, opts) => {
    const o = O(opts), p = partyById(partyId);
    if (!p) return '';
    const I = (DB().items || {})[p.id] || { ledger: [], notable: [] };
    const notable = I.notable.map((n) => art(n.article)).filter((a) => seeArt(a, o));
    const card = (a) => {
      const h = holderOf(a), cust = a.custody || [];
      const unid = !a.unidentified ? '' : o.gm
        ? `<div class="qbw-unid"><div class="qbw-unid__seen"><span class="label">Players see</span> <b>${esc(a.playerTitle)}</b> ${unidChip()}</div><div class="qbw-unid__truth qbw-gmrow"><span class="label">Really</span> <b>${esc(a.title)}</b> ${gmTag()}</div></div>`
        : unidChip();
      return `<li class="qbw-item${a.unidentified ? ' qbw-item--unid' : ''}">
        <div class="qbw-item__main">
          <div class="qbw-item__name">${artLink(a, o)}</div>${unid}
          ${a.rule && rule(a.rule) ? `<div class="qbw-item__based">Based on rules entry ${ruleLink(rule(a.rule))}</div>` : ''}
          ${h ? `<div class="qbw-item__holder">Held by <b>${esc(h.who)}</b> · since Session ${h.s}</div>` : ''}
          ${cust.length ? exp(`Custody history · ${cust.length}`, `<ol class="qbw-custody">${cust.map((c) => `<li><span class="qbw-sess">S${c.s}</span><span><b>${esc(c.who)}</b> · ${esc(c.what)}</span></li>`).join('')}</ol>`) : ''}
        </div></li>`;
    };
    const ledger = I.ledger.map((l) => {
      const a = l.article && seeArt(art(l.article), o) ? art(l.article) : null;
      return `<tr><td>${a ? artLink(a, o, l.name) : esc(l.name)}${l.note ? `<span class="qbw-ledger__note">${esc(l.note)}</span>` : ''}</td><td class="tnum">${esc(typeof l.qty === 'number' ? '×' + l.qty : l.qty)}</td><td>${esc(l.holder)}</td><td>${l.s ? 'S' + l.s : ''}</td></tr>`;
    }).join('');
    return `<section class="qbw qbw-items"${attrs(o)}>
      ${notable.length ? `<div class="label">Notable items · ${notable.length}</div><ul class="qbw-items__notable">${notable.map(card).join('')}</ul>` : ''}
      <div class="label">Everything else · ${I.ledger.length} lines</div>
      <div class="qbw-scroll"><table class="qbw-ledger"><thead><tr><th>Item</th><th>Qty</th><th>Held by</th><th>Since</th></tr></thead><tbody>${ledger}</tbody></table></div>
    </section>`;
  };

  QBW.reputation = (orgIdOrAll, opts) => {
    const o = O(opts), R = DB().reputation;
    if (!R) return '';
    const tracks = R.tracks.filter((t) => (!orgIdOrAll || orgIdOrAll === 'all' || t.org === orgIdOrAll) && seeArt(art(t.org), o));
    const one = (t) => {
      const now = t.history[t.history.length - 1], iNow = R.scale.indexOf(now.level);
      const was = {};
      t.history.forEach((h) => { (was[h.level] = was[h.level] || []).push(h.s); });
      const steps = R.scale.map((lvl, i) => `<li class="qbw-rep__step qbw-rep__step--${i}${i === iNow ? ' is-now' : ''}${was[lvl] && i !== iNow ? ' is-was' : ''}"${i === iNow ? ' aria-current="step"' : ''}><span class="qbw-rep__lvl">${esc(lvl)}</span><span class="qbw-rep__was">${was[lvl] ? was[lvl].map((s) => 'S' + s).join(' ') : ''}</span></li>`).join('');
      const hist = t.history.map((h, i) => {
        const from = i ? t.history[i - 1].level : R.start;
        const up = R.scale.indexOf(h.level) < R.scale.indexOf(from);
        return `<li><span class="qbw-sess">S${h.s}</span><span class="qbw-rep__move qbw-rep__move--${up ? 'up' : 'down'}">${esc(from)} → <b>${esc(h.level)}</b></span><span class="qbw-rep__why">${esc(h.why)}</span></li>`;
      }).reverse().join('');
      return `<div class="qbw-rep__org">
        <div class="qbw-rep__head">${refLink(t.org, o)}<span class="qbw-rep__now qbw-rep__now--${iNow}">${esc(now.level)}</span><span class="faint">since Session ${now.s}</span></div>
        <div class="qbw-scroll"><ol class="qbw-rep__track" aria-label="Standing, from best to worst">${steps}</ol></div>
        <ol class="qbw-rep__hist">${hist}</ol></div>`;
    };
    return `<section class="qbw qbw-rep"${attrs(o)}><div class="qbw-rep__preset label">Reputation · ${esc(R.preset)} scale</div>${tracks.map(one).join('') || '<p class="qbw-empty">No standings yet.</p>'}</section>`;
  };

  /* ── Quests ─────────────────────────────────────────────────────────── */
  const QSTAT = { rumoured: 'Rumour', active: 'Active', completed: 'Completed', failed: 'Failed', abandoned: 'Abandoned' };
  const QTONE = { rumoured: 'warn', active: 'accent', completed: 'good', failed: 'live', abandoned: '' };
  const objCount = (q, o) => { const obs = (q.objectives || []).filter((x) => can(x.vis, o)); return [obs.filter((x) => x.done).length, obs.length]; };
  QBW.questLog = (opts) => {
    const o = O(opts);
    const qs = (DB().quests || []).map(art).filter((a) => seeArt(a, o));
    const row = (a) => {
      const q = a.quest, c = objCount(q, o);
      return `<li class="qbw-qrow qbw-qrow--${q.status}"><span class="qbw-qrow__dot" aria-hidden="true"></span><span class="qbw-qrow__main">${artLink(a, o)}<span class="qbw-qrow__sum">${esc(a.summary)}</span></span><span class="qbw-qrow__end">${chip(QSTAT[q.status], QTONE[q.status])}<span class="faint">${c[1] ? `${c[0]} of ${c[1]} done · ` : ''}${q.ended && q.ended !== q.started ? `S${q.started}–${q.ended}` : 'S' + q.started}</span></span></li>`;
    };
    const rumours = qs.filter((a) => a.quest.status === 'rumoured');
    const rum = rumours.length ? `<section class="qbw-qlog__rumours"><div class="qbw-qlog__h"><span class="label">Rumours waiting for the GM · ${rumours.length}</span></div><ul class="qbw-qlist">${rumours.map((a) => `<li class="qbw-qrow qbw-qrow--rumoured"><span class="qbw-qrow__dot" aria-hidden="true"></span><span class="qbw-qrow__main">${artLink(a, o)}<span class="qbw-qrow__sum">${esc(a.summary)}</span><span class="qbw-qrow__by">Posted by ${esc(a.quest.postedBy)} after Session ${a.quest.started} · waiting for ${esc(DB().gm.name)} to confirm</span></span><span class="qbw-qrow__end">${o.gm ? '<button type="button" class="btn btn--sm btn--primary">Confirm as quest</button><button type="button" class="btn btn--sm">Not canon</button>' : chip('Waiting for the GM', 'warn')}</span></li>`).join('')}</ul></section>` : '';
    const arcs = (DB().arcs || []).slice().sort((x, y) => (x.status === 'active' ? -1 : y.status === 'active' ? 1 : y.from - x.from));
    const order = ['active', 'completed', 'failed', 'abandoned'];
    const sec = (arc) => {
      const inArc = qs.filter((a) => a.quest.arc === arc.id && a.quest.status !== 'rumoured');
      if (!inArc.length) return '';
      const groups = order.map((st) => {
        const g = inArc.filter((a) => a.quest.status === st);
        return g.length ? `<div class="qbw-qlog__st"><span class="label">${QSTAT[st]} · ${g.length}</span></div><ul class="qbw-qlist">${g.map(row).join('')}</ul>` : '';
      }).join('');
      return `<section class="qbw-arc${arc.status === 'active' ? ' is-active' : ''}"><header class="qbw-arc__head"><span class="qbw-arc__ch">Chapter ${DB().arcs.indexOf(arc) + 1}</span><span class="qbw-arc__title">${esc(arc.title)}</span><span class="qbw-arc__when">Sessions ${arc.from}–${arc.to || 'now'} · ${arc.status === 'active' ? 'In progress' : 'Concluded'}</span></header><p class="qbw-arc__line">${esc(arc.line)}</p>${groups}</section>`;
    };
    return `<div class="qbw qbw-qlog"${attrs(o)}>${rum}${arcs.map(sec).join('')}</div>`;
  };

  QBW.quest = (id, opts) => {
    const o = O(opts), a = art(id);
    if (!seeArt(a, o) || !a.quest) return hidden(o);
    const q = a.quest, arc = (DB().arcs || []).find((x) => x.id === q.arc);
    const giver = q.giver ? refLink(q.giver, o) : esc(q.giverNote || 'Nobody');
    const rewardNote = o.gm && /:::\s*gm[\s\S]*?Reward/i.test(a.body || '') ? ` ${gmTag('GM note below')}` : '';
    const obs = (q.objectives || []).filter((x) => can(x.vis, o)).map((x) => `<li class="qbw-obj${x.done ? ' is-done' : ''}${x.vis === 'gm' ? ' qbw-gmrow' : ''}"><span class="qbw-obj__box" role="img" aria-label="${x.done ? 'Done' : 'Open'}">${x.done ? '✓' : ''}</span><span class="qbw-obj__text">${esc(x.text)}${x.vis === 'gm' ? ' ' + gmTag('GM only · hidden from players') : ''}${x.done || x.note ? `<span class="qbw-obj__meta">${x.done ? `Done · Session ${x.s}` : ''}${x.note ? (x.done ? ' · ' : '') + esc(x.note) : ''}</span>` : ''}</span></li>`).join('');
    const mks = (q.markers || []).map(markerById).filter((m) => m && can(m.vis, o) && seeMap(mapOf(m.map), o));
    const mkList = mks.length ? `<ul class="qbw-quest__mks">${mks.map((m) => `<li><button type="button" class="qbw-info__mk${m.vis === 'gm' ? ' qbw-gmrow' : ''}" data-qbw-nav-map="${esc(m.map)}" data-qbw-nav-marker="${esc(m.id)}"><span class="qbw-kind qbw-kind--${m.kind}" aria-hidden="true"></span>${esc(m.label)} <span class="faint">· ${esc(mapName(m.map))}</span>${m.vis === 'gm' ? ' ' + gmTag() : ''}</button></li>`).join('')}</ul>` : '<p class="qbw-empty">No map markers yet.</p>';
    return `<section class="qbw qbw-quest"${attrs(o)}>
      <dl class="qbw-quest__facts">
        <div><dt>Status</dt><dd>${chip(QSTAT[q.status], QTONE[q.status])}</dd></div>
        <div><dt>Chapter</dt><dd>${arc ? esc(arc.title) : '—'}</dd></div>
        <div><dt>Given by</dt><dd>${giver}</dd></div>
        <div><dt>Reward</dt><dd>${esc(q.reward || 'Unknown')}${rewardNote}</dd></div>
        <div><dt>Started</dt><dd>Session ${q.started}${q.ended ? ` · ended Session ${q.ended}` : ''}</dd></div>
      </dl>
      ${q.status === 'rumoured' ? `<p class="qbw-quest__rumour">Posted by ${esc(q.postedBy)} · waiting for ${esc(DB().gm.name)} to confirm</p>` : ''}
      <h3 class="qbw-h">Objectives</h3><ol class="qbw-objs">${obs}</ol>
      ${o.body === false || !a.body ? '' : `<div class="qbw-quest__body">${QBW.md(a.body, opts)}</div>`}
      <h3 class="qbw-h">On the map</h3>${mkList}
      ${(a.timeline || []).length ? `<h3 class="qbw-h">Timeline</h3>${QBW.timeline(a.id, opts)}` : ''}
    </section>`;
  };

  /* ── Handouts ───────────────────────────────────────────────────────── */
  const HO_KIND = { image: 'Image', pdf: 'PDF', text: 'Text' };
  function thumb(h) {
    const paper = '<rect class="qbw-th__paper" x="3" y="3" width="42" height="54" rx="2"/>';
    const lines = (y0, n, w) => { let s = ''; for (let i = 0; i < n; i++) s += `<path class="qbw-th__ink" d="M9 ${y0 + i * 5}h${i % 3 === 2 ? w - 10 : w}"/>`; return s; };
    const faces = [11, 17.5, 24, 30.5, 37].map((x) => `<circle class="qbw-th__face" cx="${x}" cy="27" r="2.6"/>`).join('');
    const M = {
      charter: `${paper}<path class="qbw-th__ink qbw-th__bold" d="M11 11h26"/>${lines(18, 5, 30)}<circle class="qbw-th__seal" cx="34" cy="48" r="5"/>`,
      accord: `<rect class="qbw-th__paper qbw-th__back" x="7" y="1" width="38" height="52" rx="2"/>${paper}<path class="qbw-th__ink qbw-th__bold" d="M14 11h20"/>${lines(17, 6, 30)}<text class="qbw-th__lbl" x="24" y="53" text-anchor="middle">PDF</text>`,
      letter: `${paper}<path class="qbw-th__hand" d="M9 14c3-2 5 2 8 0s5 2 8 0 5 2 8 0M9 21c3-2 5 2 8 0s5 2 8 0M9 28c3-2 5 2 8 0s5 2 8 0 5 2 8 0M9 35c3-2 5 2 8 0M30 47c2-3 4 1 6-2"/>`,
      map: `${paper}<path class="qbw-th__sea" d="M3 3h14c-4 10 4 16 0 26s4 18 0 28H3z"/><path class="qbw-th__ink" d="M17 3c-4 10 4 16 0 26s4 18 0 28"/><path class="qbw-th__x" d="M24 14l3 3m0-3l-3 3M31 26l3 3m0-3l-3 3M22 38l3 3m0-3l-3 3M33 46l3 3m0-3l-3 3"/>`,
      warrant: `${paper}<rect class="qbw-th__band" x="3" y="3" width="42" height="9" rx="2"/>${lines(18, 6, 30)}<circle class="qbw-th__seal" cx="14" cy="49" r="5"/><path class="qbw-th__ink" d="M24 50h14"/>`,
      poster: `${paper}<text class="qbw-th__big" x="24" y="16" text-anchor="middle">WANTED</text>${faces}${lines(36, 4, 30)}`,
    };
    return `<svg viewBox="0 0 48 60" focusable="false">${M[h.motif] || paper + lines(12, 8, 30)}</svg>`;
  }
  QBW.handouts = (opts) => {
    const o = O(opts);
    const hs = (DB().handouts || []).map(art).filter((a) => a && seeArt(a, o));
    const groups = {};
    hs.forEach((a) => { const r = a.handout.reveal; const k = r ? String(r.s) : 'prep'; (groups[k] = groups[k] || []).push(a); });
    const keys = Object.keys(groups).sort((x, y) => (x === 'prep' ? -1 : y === 'prep' ? 1 : +y - +x));
    const pcs = DB().party.map((p) => p.char);
    const tile = (a) => {
      const r = a.handout.reveal, k = a.handout.kind;
      let vis;
      if (!r) {
        vis = `<span class="qbw-ho__to">Not revealed</span>${exp('Reveal…', `<div class="qbw-ho__picker" role="group" aria-label="Reveal to"><button type="button" class="chip chip--btn" data-qbw-press aria-pressed="false">Everyone</button>${pcs.map((n) => `<button type="button" class="chip chip--btn" data-qbw-press aria-pressed="false">${esc(first(n))}</button>`).join('')}</div><button type="button" class="btn btn--sm btn--primary">Reveal now</button>`, 'qbw-ho__reveal')}`;
      } else if (r.to === 'everyone') {
        vis = `<span class="qbw-ho__to">${o.gm ? 'Revealed to everyone' : 'Everyone'}</span>`;
      } else if (o.gm) {
        vis = `<span class="qbw-ho__to">Revealed to</span>${r.to.map((n) => `<span class="chip qbw-chip qbw-chip--accent">${esc(first(n))}</span>`).join('')}`;
      } else {
        vis = r.to.length === 1 ? '<span class="chip qbw-chip qbw-chip--accent qbw-ho__just">Just you</span>' : `<span class="chip qbw-chip qbw-chip--accent">You and ${esc(r.to.filter((n) => n !== o.viewer).map(first).join(', '))}</span>`;
      }
      return `<li class="qbw-ho${!r ? ' qbw-ho--hidden qbw-gmrow' : ''}">
        <div class="qbw-ho__thumb qbw-ho__thumb--${esc(k)}" aria-hidden="true">${thumb(a.handout)}</div>
        <div class="qbw-ho__body"><div class="qbw-ho__title">${artLink(a, o)}</div>
          <div class="qbw-ho__meta"><span class="qbw-rtag">${HO_KIND[k]}${a.handout.pages ? ' · ' + a.handout.pages + ' pages' : ''}</span>${!r && a.handout.prep ? ` <span class="faint">${esc(a.handout.prep)}</span>` : ''}</div>
          <div class="qbw-ho__vis">${vis}</div></div></li>`;
    };
    if (!keys.length) return `<div class="qbw qbw-empty"${attrs(o)}>No handouts yet.</div>`;
    return `<div class="qbw qbw-hos"${attrs(o)}>${keys.map((k) => `<section class="qbw-hos__group${k === 'prep' ? ' qbw-hos__group--prep' : ''}"><div class="qbw-hos__h">${k === 'prep' ? `<span class="label">Not revealed yet</span> ${gmTag('GM prep')}` : `<span class="label">Session ${k}${sessTitle(+k) ? ' · ' + esc(sessTitle(+k)) : ' · at the table'}</span>`}</div><ul class="qbw-hos__tiles">${groups[k].map(tile).join('')}</ul></section>`).join('')}</div>`;
  };

  /* ── Search ─────────────────────────────────────────────────────────── */
  function mark(s, query) {
    const q = String(query || '').trim();
    if (!q) return esc(s);
    const re = new RegExp(`(${q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})`, 'ig');
    return String(s).split(re).map((part, i) => (i % 2 ? `<mark>${esc(part)}</mark>` : esc(part))).join('');
  }
  QBW.search = (query, opts) => {
    const o = O(opts), q = norm(query);
    if (!q) return `<div class="qbw qbw-search"${attrs(o)}><p class="qbw-empty">Type a name, a place, a thing or a rule.</p></div>`;
    const has = (s) => norm(s).indexOf(q) >= 0;
    const wiki = [];
    DB().wiki.articles.forEach((a) => {
      if (!seeArt(a, o)) return;
      const title = T(a, o);
      const names = (a.aliases || []).concat(o.gm && a.playerTitle ? [a.playerTitle] : []);
      const body = plain(o.gm ? a.body : stripGm(a.body), o);
      let score = 0, why = '';
      if (norm(title).indexOf(q) === 0) score = 100;
      else if (has(title)) score = 80;
      else if (names.some(has)) { score = 60; why = 'alias'; }
      else if (has(a.summary)) score = 40;
      else if (has(body)) { score = 20; why = 'body'; }
      else if (has(a.type)) score = 10;
      if (score) wiki.push({ a, score, why, body, names });
    });
    wiki.sort((x, y) => y.score - x.score || T(x.a, o).localeCompare(T(y.a, o)));
    const rules = (DB().rules || []).map((r) => {
      const tags = r.tags.filter(has);
      const score = norm(r.title).indexOf(q) === 0 ? 100 : has(r.title) ? 80 : (r.aliases || []).some(has) ? 60 : tags.length ? 50 : has(r.summary) ? 30 : 0;
      return { r, score, tags };
    }).filter((x) => x.score).sort((x, y) => y.score - x.score);
    const snip = (x) => {
      if (x.why === 'alias') return `<span class="faint">Also called ${mark(x.names.filter(has)[0], query)}</span> · ${esc(x.a.summary)}`;
      if (x.why !== 'body') return mark(x.a.summary, query);
      const i = Math.max(0, x.body.toLowerCase().indexOf(String(query).trim().toLowerCase()));
      return `…${mark(x.body.slice(Math.max(0, i - 50), i + 80), query)}…`;
    };
    const w = wiki.map((x) => {
      const a = x.a, gm = artVis(a) === 'gm';
      return `<li class="qbw-sr${gm ? ' qbw-gmrow' : ''}"><div class="qbw-sr__top">${artLink(a, o)}<span ${rtagAttrs(a)}>${esc(a.type)}</span>${gm ? gmTag() : ''}${a.unidentified && o.gm ? gmTag(`Players see “${a.playerTitle}”`) : ''}</div><div class="qbw-sr__snip">${snip(x)}</div></li>`;
    }).join('');
    const r = rules.map((x) => `<li class="qbw-sr qbw-sr--rule"><div class="qbw-sr__top">${ruleLink(x.r)}<span class="qbw-rtag">${esc(x.r.kind)}</span></div><div class="qbw-sr__snip">${mark(x.r.summary, query)}${x.tags.length ? ` <span class="faint">· tagged ${x.tags.map((t) => mark(t, query)).join(', ')}</span>` : ''}</div><div class="qbw-sr__src">${esc(x.r.source)}</div></li>`).join('');
    return `<div class="qbw qbw-search"${attrs(o)}>
      <div class="qbw-sr__h"><span class="label">Wiki · ${wiki.length}</span></div>${w ? `<ul class="qbw-srs">${w}</ul>` : `<p class="qbw-empty">Nothing in the wiki for “${esc(query)}”.</p>`}
      <div class="qbw-sr__h"><span class="label">Rules · ${rules.length}</span></div>${r ? `<ul class="qbw-srs">${r}</ul>` : `<p class="qbw-empty">Nothing in the rules for “${esc(query)}”.</p>`}
    </div>`;
  };

  /* ── Wiki health, recent, people met ───────────────────────────────── */
  QBW.health = (opts) => {
    const o = O(opts);
    if (!o.gm) return `<div class="qbw qbw-empty"${attrs(o)}>Wiki health is for the GM.</div>`;
    const H = DB().wiki.health;
    const L = (id) => (art(id) ? artLink(art(id), o) : esc(id));
    const sec = (title, n, why, rows) => `<section class="qbw-health__sec"><div class="qbw-health__h"><span class="qbw-health__n tnum">${n}</span><span><b>${esc(title)}</b><span class="qbw-health__why">${esc(why)}</span></span></div><ul class="qbw-health__list">${rows}</ul></section>`;
    return `<div class="qbw qbw-health"${attrs(o)}>
      ${sec('Wanted pages', H.wanted.length, 'Linked, but nobody has written them.', H.wanted.map((w) => `<li>${wantedLink(w.title)}<span class="faint">${w.mentions} mention${w.mentions > 1 ? 's' : ''} · from ${w.from.map(L).join(', ')}</span><button type="button" class="btn btn--sm">Create</button></li>`).join(''))}
      ${sec('Unlinked mentions', H.unlinked.count, 'A page’s name appears in text without a link.', H.unlinked.examples.map((u) => `<li><span>“${esc(u.text)}” in ${esc(u.where)} → ${L(u.target)}</span><button type="button" class="btn btn--sm">Link it</button></li>`).join('') + `<li class="faint">and ${H.unlinked.count - H.unlinked.examples.length} more</li>`)}
      ${sec('Orphans', H.orphans.length, 'Nothing links to these pages.', H.orphans.map((id) => `<li>${L(id)}<button type="button" class="btn btn--sm">Find a home</button></li>`).join(''))}
      ${sec('Possible duplicates', H.duplicates.length, 'Two pages that may be one thing.', H.duplicates.map((d) => `<li><span>${L(d.a)} and “${esc(d.b)}” <span class="faint">· ${esc(d.source)}. ${esc(d.why)}</span></span><span class="qbw-health__acts"><button type="button" class="btn btn--sm">Merge</button><button type="button" class="btn btn--sm">Keep both</button></span></li>`).join(''))}
      ${sec('Stale', H.stale.length, 'Not updated in a long while.', H.stale.map((s) => `<li><span>${L(s.id)} <span class="faint">· last updated Session ${s.last}. ${esc(s.note)}</span></span><button type="button" class="btn btn--sm">Review</button></li>`).join(''))}
    </div>`;
  };

  const VERB = { revealed: 'Revealed', updated: 'Updated', created: 'New page', proposed: 'Proposed' };
  QBW.recent = (opts) => {
    const o = O(opts);
    const rows = DB().wiki.changes.filter((c) => can(c.vis, o) && seeArt(art(c.id), o)).slice(0, o.limit || 8);
    return `<ul class="qbw qbw-recent"${attrs(o)}>${rows.map((c) => {
      const a = art(c.id);
      const toYou = !o.gm && c.what === 'revealed' && a.handout && a.handout.reveal && a.handout.reveal.to !== 'everyone';
      const gmOnly = c.vis === 'gm' || artVis(a) === 'gm';
      return `<li class="qbw-recent__row${gmOnly ? ' qbw-gmrow' : ''}"><span class="qbw-verb qbw-verb--${c.what}">${VERB[c.what] || esc(c.what)}</span><span class="qbw-recent__main">${artLink(a, o)}<span class="qbw-recent__meta">${esc(a.type)} · ${esc(c.when)} · ${esc(c.who)}${toYou ? ' · to you' : c.note ? ' · ' + esc(c.note) : ''}</span></span>${gmOnly ? gmTag() : ''}</li>`;
    }).join('')}</ul>`;
  };

  QBW.peopleMet = (opts) => {
    const o = O(opts);
    const ppl = DB().wiki.articles.filter((a) => a.group === 'People' && a.type !== 'PC' && seeArt(a, o) && (a.appearances || []).length)
      .map((a) => ({ a, last: Math.max.apply(null, a.appearances.map((x) => x.s)) }))
      .sort((x, y) => y.last - x.last || T(x.a, o).localeCompare(T(y.a, o)));
    return `<ul class="qbw qbw-people"${attrs(o)}>${ppl.map((x) => {
      const dead = (x.a.status || []).find((s) => s.tone === 'live');
      return `<li class="qbw-person"><span class="who__disc" aria-hidden="true">${esc(T(x.a, o).charAt(0))}</span><span class="qbw-person__main">${artLink(x.a, o)}<span class="qbw-person__sum">${esc(x.a.summary)}</span></span><span class="qbw-person__last">${dead ? chip(dead.label, 'live') : ''}<span>Last seen Session ${x.last}</span><span class="faint">${esc(sessTitle(x.last))}</span></span></li>`;
    }).join('')}</ul>`;
  };

  /* ── Editor ─────────────────────────────────────────────────────────── */
  function sectionOf(src, heading) {
    const lines = src.split('\n');
    let start = -1, lvl = 0;
    for (let i = 0; i < lines.length; i++) {
      const m = /^(#{1,6})\s+(.+?)\s*$/.exec(lines[i]);
      if (m && norm(m[2]) === norm(heading)) { start = i; lvl = m[1].length; break; }
    }
    if (start < 0) return src;
    let end = lines.length;
    for (let i = start + 1; i < lines.length; i++) {
      const m = /^(#{1,6})\s/.exec(lines[i]);
      if (m && m[1].length <= lvl) { end = i; break; }
    }
    return lines.slice(start, end).join('\n').replace(/\s+$/, '');
  }
  /* Light syntax colouring for the source pane. Colour only: weights stay
   * the same so the coloured copy lines up with the textarea on top of it. */
  function hl(src, caret, ac) {
    const CARET = String.fromCharCode(0xE002);
    const LINE = String.fromCharCode(0xE003);
    let s = caret != null ? src.slice(0, caret) + CARET + src.slice(caret) : src;
    if (ac && caret != null) { const ls = s.lastIndexOf('\n', caret - 1) + 1; s = s.slice(0, ls) + LINE + s.slice(ls); }
    let inGm = false;
    const out = s.split('\n').map((raw) => {
      const anchor = raw.indexOf(LINE) >= 0 ? `<span class="qbw-ed__anchor">${ac}</span>` : '';
      const line = raw.replace(LINE, '');
      const t = line.replace(CARET, '').trim();
      let h = esc(line);
      if (/^:::\s*(gm|for\s.+)$/i.test(t)) { inGm = true; return anchor + `<span class="qbw-hl-gm">${h}</span>`; }
      if (t === ':::' && inGm) { inGm = false; return anchor + `<span class="qbw-hl-gm">${h}</span>`; }
      h = h.replace(/\[\[[^\]\n]*\]\]/g, (m) => `<span class="qbw-hl-link">${m}</span>`)
        .replace(/\*\*[^*\n]+\*\*/g, (m) => `<span class="qbw-hl-strong">${m}</span>`);
      if (/^#{1,6}\s/.test(t)) h = `<span class="qbw-hl-h">${h}</span>`;
      else if (/^\s*([-*+]|\d+[.)])\s/.test(line)) h = h.replace(/^(\s*)([-*+]|\d+[.)])/, '$1<span class="qbw-hl-mark">$2</span>');
      else if (/^\s*&gt;/.test(h)) h = `<span class="qbw-hl-quote">${h}</span>`;
      return anchor + (inGm ? `<span class="qbw-hl-gmbody">${h}</span>` : h);
    }).join('\n');
    return out.replace(CARET, '<span class="qbw-ed__caret" data-qbw-caret></span>') + '\n';
  }
  const acQuery = (src, caret) => { const m = /\[\[([^[\]\n|#]{0,40})$/.exec(src.slice(0, caret)); return m ? m[1] : null; };
  function acItems(q, o) {
    const nq = norm(q), out = [], seen = {};
    const push = (key, title, type) => { if (!seen[key]) { seen[key] = 1; out.push({ title, type }); } };
    const starts = (names) => names.some((n) => norm(n).indexOf(nq) === 0);
    DB().wiki.articles.forEach((a) => { if (seeArt(a, o) && starts([T(a, o)].concat(a.aliases || []))) push(a.id, T(a, o), a.type); });
    (DB().rules || []).forEach((r) => { if (starts([r.title].concat(r.aliases || []))) push(r.id, r.title, 'Rules · ' + r.kind); });
    if (nq) DB().wiki.articles.forEach((a) => { if (seeArt(a, o) && norm(T(a, o)).indexOf(nq) > 0) push(a.id, T(a, o), a.type); });
    return out.slice(0, 6);
  }
  /* The list lives inside the aria-hidden coloured copy (so it can sit under
   * the caret with no script); the textarea keeps focus and drives it with
   * the keyboard, and this live text tells screen readers what is offered. */
  const acLiveText = (q, o) => {
    const n = acItems(q, o).length;
    return `${n} page${n === 1 ? '' : 's'} match “${q}”. Enter links the first, arrow keys choose, Escape closes.`;
  };
  function acHtml(q, o, active) {
    const items = acItems(q, o), act = active || 0, qt = q.trim();
    const opt = (title, type, i, isNew) => `<button type="button" tabindex="-1" role="option" class="qbw-ac__opt${isNew ? ' qbw-ac__opt--new' : ''}${i === act ? ' is-active' : ''}" data-qbw-ac="${esc(title)}" aria-selected="${i === act}"><span class="qbw-ac__t">${isNew ? `Create “${esc(title)}…”` : esc(title)}</span><span class="qbw-ac__type">${esc(type)}</span></button>`;
    return `<div class="qbw-ac" role="listbox" aria-label="Link to a page">${items.map((x, i) => opt(x.title, x.type, i)).join('')}${qt ? opt(qt, 'New page', items.length, true) : ''}<div class="qbw-ac__hint" aria-hidden="true">↵ pick · ↑↓ move · Esc close</div></div>`;
  }
  const TOOLS = [['bold', 'B', 'Bold · Ctrl+B'], ['italic', 'I', 'Italic · Ctrl+I'], ['strike', 'S', 'Strikethrough'], ['h2', 'H', 'Heading'], ['link', '[[ ]]', 'Wiki link · Ctrl+K'],
    ['url', '↗', 'Web link'], ['list', '•', 'Bulleted list'], ['olist', '1.', 'Numbered list'], ['task', '☐', 'Task list'], ['quote', '❝', 'Quote'], ['table', '⊞', 'Table'],
    ['img', '▣', 'Picture · or paste one'], ['gm', 'GM', 'GM-only block'], ['for', '◐', 'A block for some people']];
  QBW.editor = (id, opts) => {
    const o = O(opts), a = art(id);
    if (!seeArt(a, o)) return hidden(o);
    const E = DB().wiki.editor || {};
    const state = o.state || 'plain';
    let layout = o.layout || (o.compact ? 'write' : 'split');
    if (o.compact && layout === 'split') layout = 'write';
    o.layout = layout;
    let src = (o.src != null ? String(o.src) : o.gm ? String(a.body || '') : stripGm(a.body || '', o.viewer).replace(/\n{3,}/g, '\n\n').trim()).replace(/\r\n?/g, '\n');
    let caret = null, badge = '', banner = '';
    if (state === 'section') {
      const h = o.section || (E.section && E.section.heading) || 'Secrets';
      src = sectionOf(src, h);
      badge = `<span class="qbw-ed__badge">Editing one section · <b>${esc(h)}</b></span><span class="faint">The rest of the page stays as it is.</span>`;
    }
    if (state === 'autocomplete') {
      /* Typed as a new paragraph under the first one, so the open list is in
       * view without scrolling the source pane, on the phone too. */
      const line = (E.autocomplete && E.autocomplete.line) || 'Making for [[Kettle';
      const cut = src.indexOf('\n\n');
      const at = cut >= 0 ? cut : src.length;
      src = src.slice(0, at) + '\n\n' + line + src.slice(at);
      caret = at + 2 + line.length;
    }
    if (state === 'conflict' && E.conflict) {
      const c = E.conflict;
      const theirs = c.theirs.indexOf(c.yours) === 0 ? `${esc(c.yours)}<ins>${esc(c.theirs.slice(c.yours.length))}</ins>` : `<ins>${esc(c.theirs)}</ins>`;
      banner = `<div class="qbw-ed__conflict" role="alert"><div class="qbw-ed__cmsg"><b>${esc(c.message)}</b> <span>Your changes are safe. Theirs are in “${esc(c.section)}”.</span></div>
        ${exp('See both versions', `<div class="qbw-ed__vers"><div class="qbw-ver"><span class="label">Your version</span><p>${esc(c.yours)}</p></div><div class="qbw-ver qbw-ver--theirs"><span class="label">${esc(c.who)}’s version · saved ${c.minutes} minutes after you opened the page</span><p>${theirs}</p></div></div>`)}
        <div class="qbw-ed__cacts"><button type="button" class="btn btn--sm btn--primary">Merge by hand</button><button type="button" class="btn btn--sm">Use theirs</button><button type="button" class="btn btn--sm">Keep mine</button></div></div>`;
    }
    const q = caret != null ? acQuery(src, caret) : null;
    const tabs = (o.compact ? [['write', 'Write'], ['preview', 'Preview']] : [['split', 'Split'], ['write', 'Write'], ['preview', 'Preview']])
      .map(([k, l]) => `<button type="button" data-qbw-edlayout="${k}" aria-pressed="${layout === k}">${l}</button>`).join('');
    return `<div class="qbw qbw-ed qbw-ed--${layout}${o.compact ? ' qbw-ed--compact' : ''}"${stateAttrs('editor', id, o)}>
      <div class="qbw-ed__head"><div class="qbw-ed__title"><span class="label">${o.title ? 'Writing' : 'Editing'}</span> <b>${esc(o.title || T(a, o))}</b></div>${badge ? `<div class="qbw-ed__sect">${badge}</div>` : ''}</div>
      ${banner}
      ${o.gm ? '' : '<p class="qbw-ed__note">You are editing what players can see. Anything the GM keeps private on this page stays exactly as it is.</p>'}
      <div class="qbw-ed__bar">
        <div class="qbw-ed__tools" role="toolbar" aria-label="Formatting">${TOOLS.filter((t) => o.gm || t[0] !== 'gm').map(([k, g, l]) => `<button type="button" class="qbw-ed__tool qbw-ed__tool--${k}" data-qbw-md="${k}" aria-label="${l}" title="${l}">${esc(g)}</button>`).join('')}</div>
        <div class="qbw-seg qbw-ed__tabs" role="group" aria-label="Show">${tabs}</div>
      </div>
      <div class="qbw-ed__panes">
        <div class="qbw-ed__src"><div class="qbw-ed__code${q != null ? ' has-ac' : ''}"><pre class="qbw-ed__hl" aria-hidden="true">${hl(src, q != null ? caret : null, q != null ? acHtml(q, o) : null)}</pre><textarea class="qbw-ed__ta" spellcheck="false" aria-label="Page source (Markdown)"${caret != null ? ` data-qbw-caret="${caret}"` : ''}>${esc(src)}</textarea><span class="qbw-vh qbw-ed__live" role="status">${q != null ? esc(acLiveText(q, o)) : ''}</span></div></div>
        <div class="qbw-ed__pre" aria-label="Preview">${QBW.md(src, Object.assign({}, opts, { idPrefix: o.idPrefix != null ? o.idPrefix : 'pv-' }))}</div>
      </div>
      <div class="qbw-ed__foot"><span class="faint">Markdown · <code>[[</code> links a page${o.gm ? ' · <code>:::gm</code> starts a GM-only block, <code>:::for</code> a block for some people' : ''} · draft saved</span>${o.noActs ? '' : '<span class="qbw-ed__acts"><button type="button" class="btn btn--sm">Cancel</button><button type="button" class="btn btn--sm btn--primary">Save</button></span>'}</div>
    </div>`;
  };

  /* ── Behaviour ──────────────────────────────────────────────────────── */
  const mounted = new WeakSet();
  function readOpts(el) { try { return JSON.parse(el.getAttribute('data-qbw-opts')) || {}; } catch (e) { return {}; } }
  function rerender(el, patch, focusKey) {
    if (!el) return null;
    const o = Object.assign(readOpts(el), patch);
    const arg = o._arg;
    delete o._arg;
    const name = el.getAttribute('data-qbw');
    const html = name === 'map' ? QBW.map(o) : QBW[name](arg, o);
    const tmp = el.ownerDocument.createElement('div');
    tmp.innerHTML = html;
    const next = tmp.firstElementChild;
    el.replaceWith(next);
    let f = null;
    if (focusKey === 'crumb-here') { f = next.querySelector('.qbw-crumb.is-here'); if (f) f.tabIndex = -1; }
    else if (focusKey) f = next.querySelector(`[data-qbw-key="${focusKey}"]`);
    if (f) f.focus({ preventScroll: true });
    return next;
  }
  function navigate(from, detail) {
    const Ev = root.CustomEvent;
    if (Ev) from.dispatchEvent(new Ev('qbw:navigate', { bubbles: true, detail }));
  }
  function travel(mapEl, m, l) {
    rerender(mapEl, { map: l.map, sel: null, note: { type: 'travel', from: m.id, link: l.i }, focus: l.marker }, 'mk-' + l.marker);
  }
  const closeKey = (sel) => (!sel ? null : sel.indexOf('trail:') === 0 ? sel : 'mk-' + sel);

  const edParts = (ed) => ({ ta: ed.querySelector('.qbw-ed__ta'), code: ed.querySelector('.qbw-ed__code'), pre: ed.querySelector('.qbw-ed__hl'), pv: ed.querySelector('.qbw-ed__pre') });
  const edOpts = (ed) => { const o = readOpts(ed); delete o._arg; return o; };
  function caretOf(ta) {
    if (!ta.__qbwInit && ta.hasAttribute('data-qbw-caret')) return +ta.getAttribute('data-qbw-caret');
    return ta.selectionStart == null ? ta.value.length : ta.selectionStart;
  }
  /* CSS already hangs the list under the caret's line; this refines it to the
   * caret's visual row (long lines wrap) and scrolls the pane to show it. */
  function placeAc(ed) {
    const ac = ed.querySelector('.qbw-ac'), c = ed.querySelector('.qbw-ed__caret'), an = ed.querySelector('.qbw-ed__anchor'), src = ed.querySelector('.qbw-ed__src');
    if (!ac || !c || !an || !src || !src.offsetHeight) return;
    const lh = parseFloat(root.getComputedStyle(ed.querySelector('.qbw-ed__hl')).lineHeight) || 20;
    const top = c.offsetTop - an.offsetTop + lh;
    ac.style.top = `${top}px`;
    const bottom = an.offsetTop + top + ac.offsetHeight + 8;
    if (bottom > src.scrollTop + src.clientHeight) src.scrollTop = bottom - src.clientHeight;
  }
  function edRefresh(ed, noAc) {
    const p = edParts(ed);
    const o = O(edOpts(ed));
    const caret = caretOf(p.ta);
    const q = noAc ? null : acQuery(p.ta.value, caret);
    p.pre.innerHTML = hl(p.ta.value, q != null ? caret : null, q != null ? acHtml(q, o, ed.__qbwAc || 0) : null);
    p.code.classList.toggle('has-ac', q != null);
    const live = p.code.querySelector('.qbw-ed__live');
    if (live) live.textContent = q != null ? acLiveText(q, o) : '';
    if (q != null) placeAc(ed); else ed.__qbwAc = 0;
    if (!ed.classList.contains('qbw-ed--write')) {
      const eo = edOpts(ed);
      if (eo.idPrefix == null) eo.idPrefix = 'pv-';
      p.pv.innerHTML = QBW.md(p.ta.value, eo);
    }
  }
  function acInsert(ed, title) {
    const ta = edParts(ed).ta, v = ta.value, caret = caretOf(ta);
    let start = v.lastIndexOf('[[', caret);
    if (start < 0 || v.slice(start, caret).indexOf(']]') >= 0) start = caret;
    const ins = `[[${title}]]`;
    ta.value = v.slice(0, start) + ins + v.slice(caret);
    ta.__qbwInit = true;
    ta.focus({ preventScroll: true });
    ta.setSelectionRange(start + ins.length, start + ins.length);
    edRefresh(ed, true);
  }
  const WRAP = { bold: ['**', '**', 'bold text'], italic: ['*', '*', 'italic text'], strike: ['~~', '~~', 'struck text'], link: ['[[', ']]', 'Page title'],
    url: ['[', '](https://)', 'link text'], img: ['![', '](https://)', 'what it shows'] };
  const LINE = { h2: '## ', list: '- ', olist: '1. ', task: '- [ ] ', quote: '> ' };
  function tool(ed, k) {
    const ta = edParts(ed).ta, v = ta.value;
    const s = ta.__qbwInit ? ta.selectionStart : v.length, e = ta.__qbwInit ? ta.selectionEnd : v.length;
    let out, a, b;
    if (WRAP[k]) {
      const w = WRAP[k], sel = v.slice(s, e) || w[2];
      out = v.slice(0, s) + w[0] + sel + w[1] + v.slice(e); a = s + w[0].length; b = a + sel.length;
    } else if (LINE[k]) {
      const ls = v.lastIndexOf('\n', s - 1) + 1;
      out = v.slice(0, ls) + LINE[k] + v.slice(ls); a = b = s + LINE[k].length;
    } else if (k === 'table') {
      const t = '\n\n| Column | Column |\n|---|---|\n| | |\n';
      out = v.slice(0, e) + t + v.slice(e); a = b = e + t.length;
    } else if (k === 'gm') {
      const sel = v.slice(s, e) || 'Only the GM sees this.';
      const t = `\n\n:::gm\n${sel}\n:::\n`;
      out = v.slice(0, s) + t + v.slice(e); a = s + 8; b = a + sel.length;
    } else if (k === 'for') {
      /* The product opens lane 6a's picker here, characters first (IS-126). */
      const sel = v.slice(s, e) || 'Only the people named, and the GM, see this.';
      const t = `\n\n:::for Ossian Vale\n${sel}\n:::\n`;
      out = v.slice(0, s) + t + v.slice(e); a = s + 21; b = a + sel.length;
    } else return;
    ta.value = out;
    ta.__qbwInit = true;
    ta.focus({ preventScroll: true });
    ta.setSelectionRange(a, b);
    edRefresh(ed, true);
  }
  function setLayout(ed, k) {
    ['split', 'write', 'preview'].forEach((x) => ed.classList.toggle('qbw-ed--' + x, x === k));
    ed.querySelectorAll('[data-qbw-edlayout]').forEach((b) => b.setAttribute('aria-pressed', String(b.getAttribute('data-qbw-edlayout') === k)));
    const o = readOpts(ed);
    o.layout = k;
    ed.setAttribute('data-qbw-opts', JSON.stringify(o));
    if (k !== 'write') edRefresh(ed, true); else placeAc(ed);
  }

  /* Preview cards: hover (mouse), focus (keyboard), long-press (touch). */
  function cardEl(rootEl) {
    let c = rootEl.__qbwCard;
    if (c && rootEl.contains(c)) return c;
    c = rootEl.ownerDocument.createElement('div');
    c.className = 'qbw qbw-hc';
    c.setAttribute('role', 'tooltip');
    c.hidden = true;
    c.addEventListener('pointerenter', () => clearTimeout(rootEl.__qbwHide));
    c.addEventListener('pointerleave', () => scheduleHide(rootEl));
    rootEl.appendChild(c);
    rootEl.__qbwCard = c;
    return c;
  }
  /* Hidden AND emptied: a card opened in one view must leave no text behind. */
  function hideCard(rootEl) {
    clearTimeout(rootEl.__qbwShow);
    const c = rootEl.__qbwCard;
    if (c) { c.hidden = true; c.innerHTML = ''; }
  }
  function scheduleHide(rootEl) { clearTimeout(rootEl.__qbwHide); rootEl.__qbwHide = setTimeout(() => hideCard(rootEl), 180); }
  function showCard(rootEl, link) {
    const ctx = link.closest('[data-qbw-view]');
    const o = { view: ctx ? ctx.getAttribute('data-qbw-view') : 'player', viewer: (ctx && ctx.getAttribute('data-qbw-viewer')) || 'Wren Halloway' };
    const html = QBW.card(link.getAttribute('data-preview'), o);
    if (!html) return;
    clearTimeout(rootEl.__qbwHide);
    const c = cardEl(rootEl);
    rootEl.__qbwFrom = link;
    c.innerHTML = html;
    c.setAttribute('data-qbw-view', o.view);
    c.setAttribute('data-qbw-viewer', o.viewer);
    c.hidden = false;
    const r = link.getBoundingClientRect(), W = root.innerWidth, H = root.innerHeight;
    const cw = Math.min(300, W - 16);
    c.style.width = cw + 'px';
    let top = r.bottom + 8;
    const ch = c.offsetHeight;
    if (top + ch > H - 8 && r.top - ch - 8 > 8) top = r.top - ch - 8;
    c.style.left = Math.round(Math.min(Math.max(8, r.left), W - cw - 8)) + 'px';
    c.style.top = Math.round(top) + 'px';
  }

  QBW.mount = (rootEl) => {
    if (!rootEl || mounted.has(rootEl)) return rootEl;
    mounted.add(rootEl);
    const mine = (node) => {
      let n = node;
      while (n && n !== rootEl) { if (mounted.has(n)) return false; n = n.parentNode; }
      return n === rootEl;
    };
    const closest = (t, sel) => (t && t.closest ? t.closest(sel) : null);

    rootEl.addEventListener('click', (e) => {
      if (!mine(e.target)) return;
      const card = rootEl.__qbwCard;
      if (card && !card.hidden && !card.contains(e.target) && !closest(e.target, '[data-preview]')) hideCard(rootEl);
      if (e.target.classList && e.target.classList.contains('qbw-ed__ta')) { e.target.__qbwInit = true; edRefresh(closest(e.target, '[data-qbw="editor"]')); return; }
      const t = closest(e.target, 'button, a');
      if (!t || !rootEl.contains(t)) return;
      if (rootEl.__qbwLong) { rootEl.__qbwLong = false; if (t.hasAttribute('data-preview')) { e.preventDefault(); return; } }
      const d = t.dataset;
      const mapEl = closest(t, '[data-qbw="map"]');
      if (mapEl) {
        const o = readOpts(mapEl), oo = O(o);
        if (d.qbwMk) {
          if (d.qbwMk === 'here') { rerender(mapEl, { sel: o.sel === 'here' ? null : 'here', note: null, focus: null }, 'mk-here'); return; }
          const m = markerById(d.qbwMk);
          if (!m) return;
          const z = zoomTarget(m, oo);
          if (z) { rerender(mapEl, { map: z.id, sel: null, note: { type: 'zoom', from: m.id }, focus: null }, 'crumb-' + m.map); return; }
          const links = visLinks(m, oo);
          if (m.kind === 'portal' && links.length === 1) { travel(mapEl, m, links[0]); return; }
          rerender(mapEl, { sel: o.sel === m.id ? null : m.id, focus: null }, 'mk-' + m.id);
          return;
        }
        if (d.qbwZoom) { const from = markerById(d.qbwFrom); rerender(mapEl, { map: d.qbwZoom, sel: null, note: { type: 'zoom', from: d.qbwFrom }, focus: null }, from ? 'crumb-' + from.map : null); return; }
        if (d.qbwTravel) { const m = markerById(d.qbwTravel); const l = visLinks(m, oo).find((x) => x.i === +d.qbwLink); if (l) travel(mapEl, m, l); return; }
        if (d.qbwCrumb) { rerender(mapEl, { map: d.qbwCrumb, sel: null, note: null, focus: null }, 'crumb-here'); return; }
        if (d.qbwAtlas) { const at = DB().maps.atlases.find((x) => x.id === d.qbwAtlas); if (at) rerender(mapEl, { map: at.root, sel: null, note: null, focus: null }, 'atlas-' + at.id); return; }
        if (d.qbwMapfilter) {
          const off = (o.off || []).slice(), i = off.indexOf(d.qbwMapfilter);
          if (i >= 0) off.splice(i, 1); else off.push(d.qbwMapfilter);
          rerender(mapEl, { off, sel: null }, 'f-' + d.qbwMapfilter);
          return;
        }
        if (d.qbwTrail) { rerender(mapEl, { sel: o.sel === d.qbwTrail ? null : d.qbwTrail, focus: null }, d.qbwTrail); return; }
        if (t.hasAttribute('data-qbw-mkclose')) { rerender(mapEl, { sel: null }, closeKey(o.sel)); return; }
      }
      if (d.qbwArticle || d.qbwRule || d.qbwWanted || d.qbwNavMap) {
        e.preventDefault();
        hideCard(rootEl);
        navigate(t, { article: d.qbwArticle || null, section: d.qbwSection || null, rule: d.qbwRule || null, wanted: d.qbwWanted || null, map: d.qbwNavMap || null, marker: d.qbwNavMarker || null, edit: t.hasAttribute('data-qbw-edit') });
        return;
      }
      if (t.hasAttribute('data-qbw-toggle')) {
        const box = closest(t, '[data-qbw-exp]'), p = box && box.querySelector('[data-qbw-panel]');
        if (p) { p.hidden = !p.hidden; t.setAttribute('aria-expanded', String(!p.hidden)); }
        return;
      }
      if (t.hasAttribute('data-qbw-press')) { t.setAttribute('aria-pressed', String(t.getAttribute('aria-pressed') !== 'true')); return; }
      if (d.qbwTlsort) {
        const next = rerender(closest(t, '[data-qbw="timeline"]'), { sort: d.qbwTlsort });
        const b = next && next.querySelector(`[data-qbw-tlsort="${d.qbwTlsort}"]`);
        if (b) b.focus({ preventScroll: true });
        return;
      }
      const ed = closest(t, '[data-qbw="editor"]');
      if (ed) {
        if (d.qbwEdlayout) { setLayout(ed, d.qbwEdlayout); return; }
        if (d.qbwAc != null) { acInsert(ed, d.qbwAc); return; }
        if (d.qbwMd) { tool(ed, d.qbwMd); }
      }
    });

    rootEl.addEventListener('input', (e) => {
      const ta = e.target;
      if (!mine(ta) || !ta.classList || !ta.classList.contains('qbw-ed__ta')) return;
      ta.__qbwInit = true;
      const ed = closest(ta, '[data-qbw="editor"]');
      ed.__qbwAc = 0;
      edRefresh(ed);
    });

    rootEl.addEventListener('keydown', (e) => {
      if (!mine(e.target)) return;
      const ta = e.target;
      const ed = closest(ta, '[data-qbw="editor"]');
      const ac = ed && ed.querySelector('.qbw-ac');
      if (e.key === 'Escape') {
        hideCard(rootEl);
        if (ac) { ac.remove(); e.preventDefault(); return; }
        const mapEl = closest(ta, '[data-qbw="map"]');
        const sel = mapEl && readOpts(mapEl).sel;
        if (sel) { e.preventDefault(); rerender(mapEl, { sel: null }, closeKey(sel)); }
        return;
      }
      if (ac && ta.classList && ta.classList.contains('qbw-ed__ta')) {
        const opts = ac.querySelectorAll('.qbw-ac__opt');
        if (!opts.length) return;
        let i = ed.__qbwAc || 0;
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          e.preventDefault();
          i = (i + (e.key === 'ArrowDown' ? 1 : -1) + opts.length) % opts.length;
          ed.__qbwAc = i;
          opts.forEach((b, j) => { b.classList.toggle('is-active', j === i); b.setAttribute('aria-selected', String(j === i)); });
        } else if (e.key === 'Enter' || e.key === 'Tab') {
          e.preventDefault();
          acInsert(ed, opts[Math.min(i, opts.length - 1)].getAttribute('data-qbw-ac'));
        }
      }
    });
    rootEl.addEventListener('focusin', (e) => {
      if (!mine(e.target)) return;
      if (e.target.classList && e.target.classList.contains('qbw-ed__ta') && !e.target.__qbwInit) {
        const n = caretOf(e.target);
        e.target.__qbwInit = true;
        try { e.target.setSelectionRange(n, n); } catch (err) { /* not focusable yet */ }
      }
      const l = closest(e.target, '[data-preview]');
      if (l) showCard(rootEl, l);
    });
    rootEl.addEventListener('focusout', (e) => { if (closest(e.target, '[data-preview]')) scheduleHide(rootEl); });
    rootEl.addEventListener('pointerover', (e) => {
      if (e.pointerType !== 'mouse' || !mine(e.target)) return;
      const l = closest(e.target, '[data-preview]');
      if (!l) return;
      clearTimeout(rootEl.__qbwHide);
      clearTimeout(rootEl.__qbwShow);
      rootEl.__qbwShow = setTimeout(() => showCard(rootEl, l), 260);
    });
    rootEl.addEventListener('pointerout', (e) => {
      if (e.pointerType !== 'mouse') return;
      const l = closest(e.target, '[data-preview]');
      if (!l || (e.relatedTarget && l.contains(e.relatedTarget))) return;
      clearTimeout(rootEl.__qbwShow);
      scheduleHide(rootEl);
    });
    rootEl.addEventListener('pointerdown', (e) => {
      if (e.pointerType === 'mouse' || !mine(e.target)) return;
      const l = closest(e.target, '[data-preview]');
      rootEl.__qbwLong = false;
      clearTimeout(rootEl.__qbwTimer);
      if (!l) return;
      rootEl.__qbwPress = { x: e.clientX, y: e.clientY };
      rootEl.__qbwTimer = setTimeout(() => { rootEl.__qbwLong = true; showCard(rootEl, l); }, 480);
    });
    rootEl.addEventListener('pointermove', (e) => {
      const p = rootEl.__qbwPress;
      if (p && Math.abs(e.clientX - p.x) + Math.abs(e.clientY - p.y) > 12) clearTimeout(rootEl.__qbwTimer);
    });
    ['pointerup', 'pointercancel'].forEach((ev) => rootEl.addEventListener(ev, () => { clearTimeout(rootEl.__qbwTimer); rootEl.__qbwPress = null; }));
    rootEl.addEventListener('contextmenu', (e) => { if (rootEl.__qbwLong) e.preventDefault(); });
    rootEl.addEventListener('scroll', (e) => { if (!rootEl.__qbwCard || !rootEl.__qbwCard.contains(e.target)) hideCard(rootEl); }, true);
    /* A card must not outlive the render that opened it: close and empty it
     * when its link is re-rendered away or any view attribute changes. Other
     * DOM churn (a ticking clock, say) leaves it alone. */
    if (root.MutationObserver) {
      new root.MutationObserver((recs) => {
        const c = rootEl.__qbwCard, from = rootEl.__qbwFrom;
        if (!c || (c.hidden && !c.innerHTML)) return;
        const flip = recs.some((r) => r.type === 'attributes' && r.target !== c && !c.contains(r.target));
        if (flip || !from || !from.isConnected || !rootEl.contains(from)) hideCard(rootEl);
      }).observe(rootEl, { childList: true, subtree: true, attributes: true, attributeFilter: ['data-qbw-view', 'data-qbw-viewer'] });
    }
    return rootEl;
  };

  root.QBW = QBW;
})(typeof window !== 'undefined' ? window : this);
