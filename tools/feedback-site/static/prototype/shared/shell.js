/* Wayside Table app shell (#661): the runtime pieces behind the Book (rail +
 * document), the phone Contents sheet, and the appbar.
 *
 * Extracted verbatim from look.html's inline <script> (#661), which keeps
 * its own copy so the approved look page can never be broken by a change
 * made here. tocList/tocBody read SECTIONS, GM_SECTIONS, SUB, PARENT and
 * wikiToc off QBS.config instead of module-local globals, since those are
 * look.html's own content and a lane page needs to supply its own — set
 * QBS.config before calling anything else here. QB (shared/data.js) is
 * genuinely shared fiction and is still read directly off window.QB, same
 * as look.html does.
 *
 * Load after shared/data.js (window.QB) and shared/icons.js (window.QBI).
 *
 * API: QBS.esc, QBS.ic, QBS.disc, QBS.dot, QBS.tocList, QBS.tocBody,
 * QBS.rail, QBS.sheet, QBS.appbar, QBS.config.
 */
(function () {
  'use strict';

  var QB = window.QB;

  const esc =s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const ic = (n, cls = '') => (window.QBI ? window.QBI.svg(n, { cls }) : '');

  /* ── Small pieces ─────────────────────────────────────────────────────── */
  /* People colours (#661): the GM, then the party, in order, map to pc-1..6.
     Called sites that know a name or a player pass it through; a disc that
     can't be identified that way (a stray initial) gets a small stable hash
     instead, so it is still consistently coloured, just not necessarily
     matched to the right person. Discs that are deliberately neutral
     (who__disc--off, an absent seat) never get a colour at all. */
  const PC_BY_NAME = { [QB.gm.name]: 1 };
  const PC_BY_PLAYER = { [QB.gm.name]: 1 };
  QB.party.forEach((p, i) => { PC_BY_NAME[p.char] = i + 2; PC_BY_PLAYER[p.player] = i + 2; });
  function pcHash(initial) {
    let h = 0; const s = String(initial || '?');
    for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
    return (h % 6) + 1;
  }
  function pcFor(person) {
    if (!person) return null;
    if (person.name && PC_BY_NAME[person.name]) return PC_BY_NAME[person.name];
    if (person.player && PC_BY_PLAYER[person.player]) return PC_BY_PLAYER[person.player];
    return pcHash(person.initial);
  }
  const disc = (initial, cls = '', person) => {
    const neutral = /(^|\s)who__disc--off(\s|$)/.test(cls);
    const pc = neutral ? null : pcFor(Object.assign({ initial }, person));
    return `<span class="who__disc ${cls}"${pc ? ` data-pc="${pc}"` : ''} aria-hidden="true">${esc(initial)}</span>`;
  };
  const dot = state => `<span class="dot dot--${state}" aria-hidden="true"></span>`;

  /* Contents icons (#661): one per entry, found by the row's own key. A few
     keys are reused across contexts with a different meaning (Home's
     "Campaigns" list reuses 'thisweek'/'other' as campaign links, not "This
     week" sections), so a tuple's own 5th element wins over this map. */
  const ICON_BY_KEY = {
    thisweek: 'this-week', sessions: 'sessions', highlights: 'highlights', storyline: 'storyline',
    analytics: 'analytics', settings: 'settings', prep: 'prep', suggestions: 'suggestions',
    wiki: 'wiki', 'w-People': 'people', 'w-Places': 'places', 'w-Groups': 'groups', 'w-Things': 'things', 'w-Events': 'events', 'w-Lore': 'lore',
    'w-quests': 'quests', 'w-map': 'map', 'w-party': 'party', 'w-handouts': 'handouts', 'w-rules': 'rules',
    'w-health': 'wiki-health', home: 'home', needs: 'needs-you', profile: 'members', help: 'help',
  };

  /* o (the frame's state) can name a parent chapter and a list of anchors for
     pages that aren't in the Contents themselves, e.g. an article marks its
     group and lists its own sections. */
  function tocList(items, active, o) {
    const parent = window.QBS.config.parent[active] || (o && o.parent);
    const sub = window.QBS.config.sub[active] || (o && o.sub);
    return `<ul class="toc">${items.map(([key, label, count, tag, icon]) => {
      const on = active === key || parent === key;
      const iconHtml = ic(icon || ICON_BY_KEY[key]);
      let html = `<li><button type="button" data-go="${key}" ${on ? 'aria-current="page"' : ''}><span>${iconHtml}${esc(label)}${tag ? `<span class="toc__tag">${esc(tag)}</span>` : ''}</span>${count != null ? `<span class="toc__count">${count}</span>` : ''}</button>`;
      if (on && sub && sub.length) {
        /* o.subHead wins: look.html's session page is always session 13, but a
           lane drawing session 14 would otherwise be labelled 13 in its own
           Contents. */
        const headText = (o && o.subHead) || (active === 'session13' ? `Session ${QB.last.n}` : null);
        const head = headText ? `<li><span class="label" style="display:block;margin:.3rem .6rem .1rem">${esc(headText)}</span></li>` : '';
        /* An article's sub-list is its own headings, so landing at the top
           makes the first one current. Settings' sub-list is nine separate
           pages (IS-310), where the current one is wherever you are -- so
           o.subActive names it, and the first-item default stands when it
           doesn't. */
        const cur = (o && o.subActive) || (sub[0] && sub[0][0]);
        html += `<ul class="toc toc--sub">${head}${sub.map(([a, l]) => `<li><button type="button" data-anchor="${a}" ${a === cur ? 'aria-current="location"' : ''}>${esc(l)}</button></li>`).join('')}</ul>`;
      }
      return html + '</li>';
    }).join('')}</ul>`;
  }
  function tocBody(active, o) {
    if (active === 'home') {
      /* No "You" group here any more: on desktop the identity disc owns it,
         and on a phone the sheet appends the full one (youGroup). Two
         half-copies of the account menu was one too many. */
      /* SH-018, SH-019: one campaign is still a row, and none says so --
         never a dropdown that hides the list until there are two. */
      const n = o && o.camps != null ? o.camps : 2;
      const camps = [['thisweek', QB.campaign.name, null, null, 'campaigns'], ['other', QB.other.name, null, null, 'campaigns']].slice(0, n);
      return `<span class="label">Contents</span>${tocList([['home', 'Home'], ['needs', 'Needs you', n ? QB.needs.length : null]], 'home')}
        <div class="rail__group"><span class="label">Campaigns</span>${n ? tocList(camps, '')
          : '<p class="faint" style="font-size: var(--step--1); margin: var(--sp-1) var(--sp-3) 0">None yet. Start one from Home, or open an invite link.</p>'}</div>`;
    }
    return `<span class="label">Contents</span>${tocList(window.QBS.config.sections, active, o)}
      ${window.QBS.config.wikiToc(active, o)}
      ${o.viewer !== 'player' ? `<div class="rail__group"><span class="label">Running it</span>${tocList(window.QBS.config.gmSections, active, o)}</div>` : ''}
      <div class="rail__back">${tocList([['home', 'All campaigns', null, null, 'back']], '')}</div>`;
  }
  function rail(active, o) {
    const head = active === 'home'
      ? `<div class="rail__title">${esc(QB.gm.name)}</div><div class="rail__meta">${o && o.camps === 0 ? 'No campaigns yet' : o && o.camps === 1 ? '1 campaign' : '2 campaigns'}</div>`
      : `<div class="rail__title">${esc(QB.campaign.name)}</div><div class="rail__meta">${esc(QB.campaign.system)} · ${QB.campaign.members} members<br>${o.viewer === 'player' ? `You play ${esc(String(o.wviewer || 'Ossian Vale').split(' ')[0])}` : 'You run it'}</div>`;
    return `<nav class="rail" aria-label="Contents">${head}${tocBody(active, o)}</nav>`;
  }
  function sheet(active, o) {
    return `<div class="sheet" data-sheet-panel hidden>
      <button type="button" class="sheet__scrim" data-sheet="close" aria-label="Close contents"></button>
      <nav class="sheet__panel" aria-label="Contents"><div class="sheet__grip" aria-hidden="true"></div>
        <div class="spread" style="margin-bottom: var(--sp-2)"><span class="rail__title">${esc(active === 'home' ? 'Wayside Table' : QB.campaign.name)}</span><button type="button" class="btn btn--sm" data-sheet="close">Close</button></div>
        ${tocBody(active, o)}
        ${window.QBS.youGroup(o)}
      </nav></div>`;
  }

  /* SH-4 on a phone (decided 15 September). There is no identity disc in the
     phone bar, so the Contents sheet carries the account menu as its last
     group: the same five entries, under the person's own name and pronouns.
     It is here on every sheet, not only Home's — otherwise signing out from
     inside a campaign would mean going Home first.

     The desktop rail has no "You" group at all, because the disc is two
     inches away on every page and a second copy is just a second place to
     keep in step. */
  function youGroup(o) {
    const me = viewerOf(o);
    const theme = ['auto', 'light', 'dark'];
    const item = (icon, label) => `<li><button type="button"><span>${ic(icon)}${esc(label)}</span></button></li>`;
    return `<div class="rail__group you">
      <div class="you__me">
        ${disc(me.initial, me.runs ? 'who__disc--gm' : '', { name: me.name, player: me.name })}
        <div><div class="you__name">${esc(me.name)}</div><div class="you__pron">${esc(me.pron || '')}</div></div>
      </div>
      <ul class="toc">
        ${item('members', 'Profile')}
        ${o && o.billing ? item('owner', 'Plan & billing') : ''}
        ${item('help', 'Help')}
        ${o.admin ? item('settings', 'Admin') : ''}
      </ul>
      <div class="you__theme" role="group" aria-label="Theme">
        <span class="label">${ic('theme')} Theme</span>
        <div class="seg">${theme.map(t => `<button type="button" class="seg__btn" aria-pressed="${(o.theme || 'auto') === t}">${t[0].toUpperCase() + t.slice(1)}</button>`).join('')}</div>
      </div>
      <ul class="toc">${item('sign-out', 'Sign out')}</ul>
    </div>`;
  }
  function appbar(o, crumb) {
    const brand = `<span class="appbar__brand">Wayside <span>Table</span></span>`;
    const bell = `<button type="button" class="btn btn--sm btn--ghost appbar__bell" aria-label="Notifications" data-bell>${ic('bell')}<span class="appbar__badge" aria-hidden="true">2</span></button>`;
    if (o.phone) return `<header class="appbar">${brand}<div class="grow" style="min-width:0"><div class="appbar__title">${crumb}</div><div class="appbar__sub" data-phone-sub>${o.pane === 'home' ? '' : esc(QB.campaign.name)}</div></div>${bell}<button type="button" class="btn btn--sm" data-sheet="open" aria-expanded="false" aria-haspopup="dialog">${ic('contents')} Contents</button></header>`;
    return `<header class="appbar">${brand}<span class="crumb">${crumb}</span><span class="grow"></span>${bell}<span class="who" title="${esc(o.viewer === 'player' ? 'Priya' : QB.gm.name)}">${disc(o.viewer === 'player' ? 'P' : QB.gm.initial, 'who__disc--gm', o.viewer === 'player' ? { player: 'Priya' } : { name: QB.gm.name })}</span></header>`;
  }

  /* ══ Lane 1 (#659) ═══════════════════════════════════════════════════════
     Everything below is NEW, not extracted. look.html has no equivalent, so
     these are the first drawings of the account menu (#656), the bell (#655)
     and campaign search (#667). appbar2 is a widened appbar rather than an
     edit to the one above, because the one above is the approved drawing and
     a lane page has to be able to render it unchanged for comparison.
     ───────────────────────────────────────────────────────────────────────── */

  /* Who is looking. Lane 1 draws the same shell as a player, as the GM, and
     as an instance admin, so every caller passes a person rather than the
     shell assuming Dana. */
  function viewerOf(o) {
    if (o.person) return o.person;
    if (o.viewer === 'player') {
      const p = QB.party[0];
      /* playerPron, not pron: this names the PERSON, and Priya's character's
         pronouns are not Priya's (#653). */
      return { name: p.player, initial: p.player[0], pron: p.playerPron, plays: p.char };
    }
    return { name: QB.gm.name, initial: QB.gm.initial, pron: QB.gm.pron, runs: true };
  }

  /* SH-9 (#667). This searches ONE campaign and never crosses between them,
     which is why the input only exists inside a campaign. The placeholder
     says "this campaign" and that is the whole of the scoping: the owner's
     view is that the limit is what anyone would assume, so repeating it on
     every set of results would be noise. */
  function appsearch(o) {
    const q = o.q || '';
    return `<form class="appsearch" role="search" data-appsearch onsubmit="return false">
      ${ic('search', 'appsearch__icon')}
      <label class="vh" for="${o.idp || ''}q">Search ${esc(QB.campaign.name)}</label>
      <input id="${o.idp || ''}q" class="appsearch__input" type="search" value="${esc(q)}"
        placeholder="Search this campaign" autocomplete="off" data-search-input>
    </form>`;
  }

  function appbar2(o, crumb) {
    const me = viewerOf(o);
    const inCampaign = o.pane !== 'home' && o.pane !== 'public';
    const unread = o.unread == null ? 3 : o.unread;
    const brand = `<span class="appbar__brand">Wayside <span>Table</span></span>`;
    const bell = `<button type="button" class="btn btn--sm btn--ghost appbar__bell" aria-label="Notifications${unread ? `, ${unread} unread` : ''}" data-bell aria-expanded="${o.open === 'bell' ? 'true' : 'false'}" aria-haspopup="dialog">${ic('bell')}${unread ? `<span class="appbar__badge">${unread}</span>` : ''}</button>`;
    const me_ = `<button type="button" class="appbar__me" data-account aria-expanded="${o.open === 'account' ? 'true' : 'false'}" aria-haspopup="menu" aria-label="${esc(me.name)} — account menu">${disc(me.initial, me.runs ? 'who__disc--gm' : '', { name: me.name, player: me.name })}</button>`;

    if (o.phone) {
      /* Decided 15 September: inside a campaign the phone bar carries a real
         search box, not an icon. It costs the wordmark and the page title —
         the page's own heading says where you are, and the Contents says it
         again, so the bar was the third place saying it.

         Outside a campaign there is nothing to search, so the title comes
         back and the bar reads as it always did. `phoneAlt` still draws the
         rejected icon version, for the record on the lane page. */
      const contents = `<button type="button" class="btn btn--sm" data-sheet="open" aria-expanded="false" aria-haspopup="dialog" aria-label="Contents">${ic('contents')}</button>`;
      const mark = `<span class="appbar__brand appbar__brand--mark">Q<span>B</span></span>`;
      if (inCampaign && !o.phoneAlt) {
        return `<header class="appbar appbar--phone"><div class="grow" style="min-width:0">${appsearch(Object.assign({}, o, { phone: true }))}</div>${bell}${contents}</header>`;
      }
      const searchBtn = inCampaign
        ? `<button type="button" class="btn btn--sm btn--ghost" data-search-open aria-label="Search ${esc(QB.campaign.name)}">${ic('search')}</button>`
        : '';
      return `<header class="appbar appbar--phone">${mark}<div class="grow" style="min-width:0"><div class="appbar__title">${crumb}</div><div class="appbar__sub" data-phone-sub>${inCampaign ? esc(QB.campaign.name) : ''}</div></div>${searchBtn}${bell}${contents}</header>`;
    }
    return `<header class="appbar">${brand}<span class="crumb">${crumb}</span><span class="grow"></span>${inCampaign ? appsearch(o) : ''}${bell}${me_}</header>`;
  }

  /* SH-4 (#656). The disc opens this. Pronouns sit under the name because
     #653 asks for them wherever a person is named, and this is the one place
     a person is named to themselves. Theme is three choices, not a toggle,
     so it is drawn as three — a two-state toggle cannot say "follow the
     system", which is the default. */
  function accountMenu(o) {
    const me = viewerOf(o);
    const item = (icon, label, attrs) => `<li><button type="button" role="menuitem" ${attrs || ''}>${ic(icon)}${esc(label)}</button></li>`;
    const theme = ['auto', 'light', 'dark'];
    return `<div class="menu" data-account-panel ${o.open === 'account' ? '' : 'hidden'} role="menu" aria-label="Account">
      <div class="menu__me">
        ${disc(me.initial, me.runs ? 'who__disc--gm' : '', { name: me.name, player: me.name })}
        <div>
          <div class="menu__name">${esc(me.name)}</div>
          <div class="menu__pron">${esc(me.pron || '')}</div>
        </div>
      </div>
      <ul class="menu__list">
        ${item('members', 'Profile')}
        ${o && o.billing ? item('owner', 'Plan & billing') : ''}
        ${item('help', 'Help')}
        ${o.admin ? item('settings', 'Admin') : ''}
      </ul>
      <div class="menu__theme" role="group" aria-label="Theme">
        <span class="label">${ic('theme')} Theme</span>
        <div class="seg">${theme.map(t => `<button type="button" class="seg__btn" data-theme-pick="${t}" aria-pressed="${(o.theme || 'auto') === t}">${t[0].toUpperCase() + t.slice(1)}</button>`).join('')}</div>
      </div>
      <ul class="menu__list menu__list--last">${item('sign-out', 'Sign out')}</ul>
    </div>`;
  }

  /* SH-5 (#655). Unread is carried by a dot AND by weight, never by colour
     alone (IS-295). A row whose subject the reader may no longer see keeps
     its place and loses its text (IS-162) — deleting the row instead would
     make the count wrong and look like a bug. */
  const NOTE_ICON = {
    question: 'discussions', reply: 'discussions', canon: 'lore', suggestions: 'suggestions',
    vote: 'vote', rsvp: 'attendance', transcript: 'recap', session: 'sessions',
  };
  function bellPanel(o) {
    const rows = (o.notifications || QB.notifications || []);
    const known = rows.filter(n => NOTE_ICON[n.kind]); /* IS-048: an unknown kind is dropped, not drawn wrong */
    const unread = known.filter(n => n.unread).length;
    const body = !known.length
      ? `<p class="menu__empty">Nothing waiting.<br><span class="faint">Questions, votes and finished summaries turn up here.</span></p>`
      : `<div class="menu__scroll"><ul class="notes">${known.map(n => `<li class="notes__row ${n.unread ? 'notes__row--unread' : ''}">
          <span class="notes__mark">${n.unread ? '<span class="notes__dot" aria-hidden="true"></span>' : ''}</span>
          ${ic(NOTE_ICON[n.kind], 'notes__icon')}
          <span class="notes__body">
            <span class="notes__what">${n.gone ? '<em class="faint">This is no longer available to you.</em>' : esc(n.what)}</span>
            <span class="notes__meta">${esc(n.where)} · ${esc(n.when)}${n.unread ? '<span class="vh"> — unread</span>' : ''}</span>
          </span>
          ${n.unread ? `<button type="button" class="btn btn--ghost btn--sm notes__read" aria-label="Mark as read">${ic('yes')}</button>` : ''}
        </li>`).join('')}</ul></div>`;
    return `<div class="menu menu--wide" data-bell-panel ${o.open === 'bell' ? '' : 'hidden'} role="dialog" aria-label="Notifications">
      <div class="menu__head">
        <b>Notifications</b>
        ${unread ? `<button type="button" class="btn btn--sm btn--ghost">Mark all read</button>` : `<span class="faint" style="font-size: var(--step--1)">All read</span>`}
      </div>
      ${body}
      <div class="menu__foot"><button type="button" class="btn btn--sm btn--ghost">${ic('settings')} Notification settings</button></div>
    </div>`;
  }

  /* SH-9's corpus (#667): the four kinds the owner named, all drawn from the
     one campaign. Rules are sampled here because the shared fiction predates
     content packs and carries none. `gm` marks a record a player never gets
     back from the server — it is filtered here to prove the mockup respects
     it, not merely hidden in the panel. */
  const RULES = [
    { name: 'Frightened', kind: 'Condition', line: 'A status penalty to checks and DCs, reduced by 1 at the end of each turn.', pack: 'Pathfinder 2e core rules' },
    { name: 'Blackfen adder', kind: 'Creature 4', line: 'AC 19 · HP 45 · Perception +12 · poison, then patience.', pack: 'Amberwake homebrew', gm: true },
    { name: 'Drowning and Suffocation', kind: 'Rule', line: 'You can hold your breath for rounds equal to 5 + Constitution modifier.', pack: 'Pathfinder 2e core rules' },
    { name: 'Tidewatch press-gang', kind: 'Creature 2', line: 'AC 16 · HP 30 · comes in fours and does not chase far.', pack: 'Amberwake homebrew', gm: true },
  ];
  function searchIndex() {
    const out = [];
    QB.sessions.forEach(s => out.push({
      group: 'Sessions', icon: 'sessions',
      title: s.title ? `Session ${s.n} — ${s.title}` : `Session ${s.n}`,
      /* A played session's line starts with the day it was played (CA-096). */
      line: s.line ? `${s.when} · ${s.line}` : (s.state === 'confirmed' ? `${s.when} · not yet played` : `${s.when} · ${s.state}`),
      hay: [s.title, s.line, 'session ' + s.n, s.when].join(' '),
    }));
    out.push({ group: 'People', icon: 'gm', title: QB.gm.name, line: `Runs the table · ${QB.gm.pron}`, hay: QB.gm.name });
    QB.party.forEach(p => out.push({
      group: 'People', icon: 'people', title: p.char,
      /* Both sets of pronouns, each next to whom they belong to (#653). */
      line: `${p.cls} · ${p.pron} · played by ${p.player} (${p.playerPron})`,
      hay: [p.char, p.player, p.cls, p.pron].join(' '),
    }));
    QB.wiki.recent.forEach(a => out.push({
      group: 'Wiki', icon: 'wiki', title: a.title, line: `${a.type} · ${a.line}`, hay: [a.title, a.type, a.line].join(' '),
    }));
    RULES.forEach(r => out.push({
      group: 'Rules', icon: 'rules', title: r.name, line: `${r.kind} · ${r.line}`,
      pack: r.pack, gm: r.gm, hay: [r.name, r.kind, r.line].join(' '),
    }));
    return out;
  }
  /* D16 (owner, 16 September). The sessions list keeps a *filter* and this box
     becomes the campaign's only search — so CA-094, the GM-only transcript
     search that lived in that list's panel, has to live here or be lost. It is
     the only transcript search in the product.

     Lines from Session 13, invented like the rest of the fiction. GM-only by
     definition: a player's search never reaches a transcript, and the server
     is what enforces that, not the panel. */
  const TRANSCRIPT = [
    { title: `Session ${QB.last.n} — ${QB.last.title}`, at: '00:19', who: 'Marcus (Wren)',
      said: 'The tide has turned. That passage is under four feet of black water and the arrows are gone with it.' },
    { title: `Session ${QB.last.n} — ${QB.last.title}`, at: '02:41', who: 'Dana',
      said: 'The ledger opens on a coastal map. A dozen landings, and not one of them is named.' },
    { title: 'Session 12 — Low Tide at Sallow Reach', at: '01:07', who: 'Tomás (Bastian)',
      said: 'He would not take coin. That is the part I keep coming back to — he would not take coin.' },
  ];
  function searchFor(q, o) {
    const needle = String(q || '').trim().toLowerCase();
    if (!needle) return [];
    const gm = (o && o.viewer) !== 'player';
    const hits = searchIndex()
      .filter(r => !r.gm || gm)                    /* the server never sends a player a GM-only record */
      .filter(r => r.hay.toLowerCase().includes(needle));
    if (gm && o && o.transcripts === 'on') {
      TRANSCRIPT
        .filter(t => t.said.toLowerCase().includes(needle))
        .forEach(t => hits.push({
          group: 'Sessions', icon: 'recap', gm: true, spoken: true,
          title: t.title,
          line: `“${t.said}” — ${t.who}, ${t.at}`,
          hay: t.said,
        }));
    }
    return hits;
  }

  /* Grouped by kind, decided by the owner on 15 September.
     No standing "searching this campaign only" line either: the scope is
     what anyone would assume, so saying it on every search is noise. The
     nothing-found message still names the campaign, because there the name
     is the useful part of the sentence rather than a disclaimer. */
  const GROUP_ORDER = ['Sessions', 'People', 'Wiki', 'Rules'];
  /* CA-096: the match is marked where it falls, in the title and in the line,
     so a result says why it was found. Marked after escaping, so the mark is
     the only markup that can get in. */
  function marked(text, q) {
    const t = esc(text);
    const n = esc(String(q || '').trim());
    if (!n) return t;
    const re = new RegExp(n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi');
    return t.replace(re, m => `<mark class="sr__mark">${m}</mark>`);
  }
  function searchPanel(o) {
    const q = o.q || '';
    if (o.state === 'loading') return `<div class="menu menu--wide" data-search-panel><p class="menu__empty">Searching…</p></div>`;
    if (o.state === 'error') return `<div class="menu menu--wide" data-search-panel><p class="menu__empty" style="color: var(--warn)">Search is not answering.<br><button type="button" class="btn btn--sm" style="margin-top:.5rem">Try again</button></p></div>`;
    if (!q.trim()) return `<div class="menu menu--wide" data-search-panel><p class="menu__empty">A name, a place, a session or a rule.</p></div>`;
    /* CA-095: it waits for a second letter. One matches most of a campaign. */
    if (q.trim().length === 1) return `<div class="menu menu--wide" data-search-panel><p class="menu__empty">One more letter. A single one matches most of the campaign.</p></div>`;
    const hits = searchFor(q, o);
    if (!hits.length) return `<div class="menu menu--wide" data-search-panel><p class="menu__empty">Nothing in ${esc(QB.campaign.name)} for “${esc(q)}”.</p></div>`;
    const row = r => `<li class="sr__row"><button type="button">
      ${ic(r.icon, 'sr__icon')}
      <span class="sr__body">
        <span class="sr__title"><span>${marked(r.title, q)}</span>${o.flat ? `<span class="sr__kind">${esc(r.group)}</span>` : ''}${r.spoken ? `<span class="chip">${ic('record')}Spoken</span>` : ''}${r.gm ? `<span class="chip qbw-chip qbw-chip--gm">${ic('gm-only')}GM only</span>` : ''}</span>
        <span class="sr__line">${marked(r.line, q)}</span>
      </span></button></li>`;
    const body = o.flat /* kept only so the rejected alternative can still be shown beside the chosen one */
      ? `<ul class="sr">${hits.slice(0, 7).map(row).join('')}</ul>`
      : GROUP_ORDER.filter(g => hits.some(h => h.group === g)).map(g => {
          const inG = hits.filter(h => h.group === g);
          return `<div class="sr__group"><span class="label">${esc(g)} · ${inG.length}</span><ul class="sr">${inG.slice(0, 3).map(row).join('')}</ul>${inG.length > 3 ? `<button type="button" class="btn btn--sm btn--ghost sr__all">All ${inG.length} in ${esc(g)}</button>` : ''}</div>`;
        }).join('');
    /* One hit needs no "see all" — it is already all of them. */
    const foot = hits.length > 1
      ? `<div class="menu__foot"><button type="button" class="btn btn--sm btn--ghost">See all ${hits.length} results</button></div>`
      : '';
    /* D16's switch. A switch on the one search, not a second box — and off by
       default, because most searches are for a name and reading a hundred
       hours of speech is slower and noisier. Absent entirely for a player:
       there is nothing behind it they are allowed to have. */
    const transcripts = o.viewer !== 'player' && o.transcripts
      ? `<div class="menu__foot sr__tog">
          <button type="button" class="tog__sw" aria-pressed="${o.transcripts === 'on'}" aria-label="Look inside transcripts"></button>
          <span class="sr__tog__label"><b>Look inside transcripts</b><br><span class="faint">What people actually said, not just the summaries. Yours alone — a player's results never reach them.</span></span>
        </div>`
      : '';
    /* Same rule as the bell: the results scroll, "See all" stays reachable. */
    return `<div class="menu menu--wide" data-search-panel><div class="menu__scroll">${body}</div>${foot}${transcripts}</div>`;
  }

  /* The footer (#659, lane 1). The case for having one is not that pages
     ought to have footers; it is that two surfaces in the catalogue have no
     door anywhere in the app:

       PUB-10  the accessibility statement (decision D4, from #367)
       PUB-6   rules licences and notices (#553)

     Both are pages someone has to be able to reach without being told a URL,
     and neither belongs in the Contents, which is for the campaign you are
     reading. A footer is where a self-hosted app usually keeps exactly this.

     The version is there for a different reason: this is software people run
     themselves, and "what are you running?" is the first question any bug
     report needs answered. Help joins them because it is currently linked
     ad hoc from the bottom of Home and of each guide, which is a footer in
     all but name.

     Not shown in Table mode, where the screen is furniture at a table and
     nobody wants a licence link.

     Round three (D15, 16 September): the owner added a link to the project.
     It sits beside the version rather than out at the end, because the two
     answer the same question — the person reading either one is on their way
     to filing a bug. */
  function footer(o) {
    o = o || {};
    const sep = '<span class="foot__sep" aria-hidden="true">·</span>';
    return `<footer class="foot">
      <span class="foot__v">Wayside Table ${esc(o.version || '4.4.0')}</span>${sep}
      <a href="#">The project</a>${sep}
      <a href="#">Help</a>${sep}
      <a href="#">Accessibility</a>${sep}
      <a href="#">Privacy</a>${sep}
      <a href="#">Licences &amp; notices</a>
    </footer>`;
  }

  /* ══ Lane 2 (#659) ═══════════════════════════════════════════════════════
     The live-session bar and the campaign banners: the two pieces of shell
     chrome that belong to a campaign rather than to the app.
     ───────────────────────────────────────────────────────────────────────── */

  /* SH-6 (IS-304..309). Nothing was placed on this surface until this lane;
     the six rows behind it were written on 16 September while drawing it.

     The state that matters is IS-306: a session's status and whether the bot
     is recording are INDEPENDENT. A bar that says "recording" whenever a
     session is in progress will eventually lie to a table that forgot to
     start the bot — and worse, will keep saying it after the bot drops. So
     there are three, each with its own words, not one with three colours.

       live      in progress and recording, elapsed time running
       quiet     in progress, nothing being recorded
       stale     was recording, the reading is old (IS-001's honesty rule)

     `elsewhere` is the open question (IS-308): Design A says the bar appears
     "on campaign pages", which leaves a live session invisible from Home and
     from the other campaign you are in. Drawn so the owner can see the gap. */
  function liveBar(o) {
    o = o || {};
    const state = o.state || 'live';
    const n = (o.session || QB.next).n;
    const clock = `<span class="clock" data-clock>${esc(o.elapsed || '1:42:17')}</span>`;
    const back = `<button type="button" class="btn btn--primary btn--sm">${ic('table')} ${o.phone ? 'Table' : 'Back to the table'}</button>`;
    /* The state goes in the TITLE, not the meta line.
       On a phone the meta line is dropped — there is one row of chrome and it
       is shared with the app bar — so anything carried only in the meta is
       carried, on a phone, by the bar's colour alone. That is precisely what
       IS-295 forbids, and it fails in the worst direction: two bars that mean
       "you are being recorded" and "you are not" would differ by a tint.
       So each state names itself in words that survive the phone, and the
       meta line only ever holds detail you can lose. */
    const bar = (cls, icon, title, meta, btn) => `<div class="livebar ${cls}">${ic(icon)}
      <span class="livebar__body">
        <b>${title}</b>
        <span class="livebar__meta">${meta}</span>
      </span>${btn}</div>`;
    if (state === 'elsewhere') {
      return bar('livebar--quiet', 'live',
        `${esc(QB.campaign.name)} is playing`,
        `Session ${n}, 1h 42m in · you are reading ${esc(QB.other.name)}`,
        `<button type="button" class="btn btn--sm">${ic('table')} Go there</button>`);
    }
    if (state === 'quiet') {
      /* Deliberately NOT the live colour. Nothing is being captured, and a
         red bar that means "playing" teaches people to read red as "fine". */
      return bar('livebar--quiet', 'table',
        `Session ${n} · not being recorded`,
        `In progress since 8:04 PM${o.viewer === 'player' ? '' : ' — start the bot from the table'}`, back);
    }
    if (state === 'stale') {
      return bar('livebar--stale', 'warning',
        `Session ${n} · recording may have stopped`,
        `Last heard from the bot 4 minutes ago, at ${clock}`, back);
    }
    return bar('', 'live', `Session ${n} · recording ${clock}`,
      `In progress since 8:04 PM ${esc(QB.campaign.tzLabel)}`, back);
  }

  /* SH-8. Five of these can independently apply to one campaign at once and
     the ledger never said how they stack — the summary explicitly hands that
     to the mockup. This is the answer: sorted worst-first, ONE is shown, and
     the rest fold into a line that names them rather than a count.

     The order is by what it costs you to miss it: an archived campaign (the
     page is read-only and you need to know why) > a decision only you can
     make (an ownership offer is addressed to one person) > a thing that is
     silently broken (Discord) > a thing that is merely unfinished. */
  const BANNER = {
    archived: {
      cls: 'banner--quiet', icon: 'lock', rank: 1, name: 'this campaign is archived',
      t: 'This campaign is archived',
      d: 'It is hidden from your active list and reminders have stopped. Everything in it is kept and still readable. Archived on 2 August by Dana.',
      acts: o => o.canRestore ? ['Restore campaign'] : [],
      busy: 'Restoring…',
      /* Someone who cannot restore is told who can, rather than shown a
         button that refuses them. */
      foot: o => o.canRestore ? '' : 'Dana, who owns it, can bring it back.',
    },
    offer: {
      cls: 'banner--gm', icon: 'owner', rank: 3, name: 'an ownership offer for you',
      t: 'Dana has offered you this campaign',
      d: 'Owning it means you can archive, delete and transfer it. It does not make you a GM, and it does not change who runs the table. The offer expires on 23 September.',
      acts: () => ['Accept', 'Decline'],
      busy: 'Accepting…',
    },
    offerPending: {
      cls: 'banner--quiet', icon: 'owner', rank: 6, name: 'your ownership offer to Priya',
      t: 'You have offered this campaign to Priya',
      d: 'Waiting for her to accept. The offer expires on 23 September.',
      acts: () => ['Cancel offer'],
    },
    discord: {
      cls: 'banner--warn', icon: 'warning', rank: 5, name: 'Discord is not receiving notices',
      t: 'Discord is not receiving this campaign’s notices',
      /* Shown to every member on purpose, not only the GM: the payload holds
         no secrets and a player who stopped getting reminders is owed the
         reason. Only the fix is GM-gated. */
      d: 'The channel was not found. Last tried 14 minutes ago. Reminders and recaps are not arriving — everything else is working.',
      acts: o => o.viewer === 'player' ? [] : ['Fix the channel'],
      foot: o => o.viewer === 'player' ? 'Dana can fix this in Settings.' : '',
    },
    noGm: {
      cls: 'banner--warn', icon: 'gm', rank: 4, name: 'nobody is GM',
      t: 'This campaign has no GM',
      /* Shown to everyone, not just the owner (owner decision, 16 September).
         A player whose campaign has quietly stopped working is owed the
         reason, and the reason is not their fault — so the sentence names
         who can put it right rather than leaving them to guess or to ask.
         Same shape as the Discord banner: everyone sees it, one person acts. */
      d: 'Nobody can schedule sessions, run prep or start a recording until someone is.',
      acts: o => o.isOwner ? ['Make someone GM'] : [],
      foot: o => o.isOwner
        ? 'You own it, so you can make the change.'
        : 'Dana owns this campaign and can make someone GM.',
    },
    lapsed: {
      cls: 'banner--warn', icon: 'lock', rank: 2, name: 'the plan has lapsed',
      t: 'This campaign is read-only',
      d: 'The plan behind it lapsed on 9 September. Everything is kept, and nothing in it can change until it is renewed. If it is not, it is archived on 30 September.',
      /* Renewing is the owner's; a copy is anyone's who can already export. A
         player is told who can put it right, as with the other banners. */
      acts: o => o.isOwner ? ['Renew', 'Export a copy'] : o.viewer === 'player' ? [] : ['Export a copy'],
      foot: o => o.isOwner ? '' : 'Dana, who owns it, can renew it.',
      busy: 'Renewing…',
    },
  };
  function banners(o) {
    o = o || {};
    const keys = (o.show || []).filter(k => BANNER[k]);
    if (!keys.length) return '';
    const sorted = keys.slice().sort((a, b) => BANNER[a].rank - BANNER[b].rank);
    const top = BANNER[sorted[0]];
    const rest = sorted.slice(1).map(k => BANNER[k].name);
    const acts = (top.acts ? top.acts(o) : []);
    const foot = top.foot ? top.foot(o) : '';
    const more = rest.length
      ? `<button type="button" class="banner__more">Also: ${esc(rest.join('; '))}</button>`
      : '';
    return `<div class="banners">
      <div class="banner ${top.cls}">${ic(top.icon)}
        <span class="banner__body">
          <span class="banner__t">${top.t}</span>
          <span class="banner__d">${top.d}${foot ? ` <b>${esc(foot)}</b>` : ''}</span>
          ${acts.length ? `<span class="banner__acts">${acts.map((a, i) => `<button type="button" class="btn btn--sm ${i === 0 ? 'btn--primary' : ''}"${o.busy ? ' disabled' : ''}>${esc(o.busy && i === 0 && top.busy ? top.busy : a)}</button>`).join('')}</span>` : ''}
        </span>
      </div>${more}</div>`;
  }

  /* The RSVP roster. It lives on SESS-2 in the ledger and is drawn on This
     week by Design A's screen 2 — a contradiction found while scoping this
     lane and fixed in the catalogue (SE-025..027 now also sit on CAMP-1).
     It is here rather than in the lane page because SESS-2 needs the same
     one when lane 3 draws it.

     Pronouns are the CHARACTER's here (IS-231 asks for them in this roster),
     and the player's name is given plainly beneath — never the two mixed. */
  const RSVP_WORD = { yes: 'In', maybe: 'Maybe', no: 'Out', none: 'No answer' };
  function roster(o) {
    o = o || {};
    /* o.pending names the characters who have not answered at all, which is a
       different thing from "no" and has to read as one (SE-027's "No answer"
       pill). The shared fiction has everyone answered, so a surface that must
       draw the un-answered state asks for it by name. */
    const pending = o.pending || [];
    const rows = QB.party.map(p => {
      const state = o.none || pending.indexOf(p.char) !== -1 ? 'none' : p.rsvp;
      return `<li>${disc(p.initial, state === 'none' || state === 'no' ? 'who__disc--off' : '', { name: p.char, player: p.player })}
        <div class="list__main">
          <div class="roster__char">${esc(p.char)} <span class="mem__pron">${esc(p.pron)}</span></div>
          <div class="list__sub">${esc(p.player)} · ${esc(p.cls)}</div>
        </div>
        <span class="list__end">${dot(state)}${RSVP_WORD[state]}</span></li>`;
    });
    if (o.gm !== false) {
      rows.unshift(`<li>${disc(QB.gm.initial, 'who__disc--gm', { name: QB.gm.name })}
        <div class="list__main">
          <div class="roster__char">${esc(QB.gm.name)} <span class="mem__pron">${esc(QB.gm.pron)}</span></div>
          <div class="list__sub">runs the table</div>
        </div>
        <span class="list__end">${dot('yes')}In</span></li>`);
    }
    return `<ul class="list">${rows.join('')}</ul>`;
  }

  window.QBS = {
    esc: esc,
    ic: ic,
    disc: disc,
    dot: dot,
    tocList: tocList,
    tocBody: tocBody,
    rail: rail,
    sheet: sheet,
    appbar: appbar,
    appbar2: appbar2,
    appsearch: appsearch,
    accountMenu: accountMenu,
    bellPanel: bellPanel,
    searchPanel: searchPanel,
    searchFor: searchFor,
    viewerOf: viewerOf,
    youGroup: youGroup,
    footer: footer,
    liveBar: liveBar,
    banners: banners,
    roster: roster,
    config: {
      sections: [],
      gmSections: [],
      sub: {},
      parent: {},
      wikiToc: function () { return ''; }
    }
  };
})();
