/* Quest Board app shell (#661): the runtime pieces behind the Book (rail +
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
    wiki: 'wiki', 'w-People': 'people', 'w-Places': 'places', 'w-Groups': 'groups', 'w-Things': 'things',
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
        const headText = active === 'session13' ? `Session ${QB.last.n}` : o && o.subHead;
        const head = headText ? `<li><span class="label" style="display:block;margin:.3rem .6rem .1rem">${esc(headText)}</span></li>` : '';
        html += `<ul class="toc toc--sub">${head}${sub.map(([a, l], i) => `<li><button type="button" data-anchor="${a}" ${i === 0 ? 'aria-current="location"' : ''}>${esc(l)}</button></li>`).join('')}</ul>`;
      }
      return html + '</li>';
    }).join('')}</ul>`;
  }
  function tocBody(active, o) {
    if (active === 'home') {
      /* No "You" group here any more: on desktop the identity disc owns it,
         and on a phone the sheet appends the full one (youGroup). Two
         half-copies of the account menu was one too many. */
      return `<span class="label">Contents</span>${tocList([['home', 'Home'], ['needs', 'Needs you', QB.needs.length]], 'home')}
        <div class="rail__group"><span class="label">Campaigns</span>${tocList([['thisweek', QB.campaign.name, null, null, 'campaigns'], ['other', QB.other.name, null, null, 'campaigns']], '')}</div>`;
    }
    return `<span class="label">Contents</span>${tocList(window.QBS.config.sections, active, o)}
      ${window.QBS.config.wikiToc(active, o)}
      ${o.viewer !== 'player' ? `<div class="rail__group"><span class="label">Running it</span>${tocList(window.QBS.config.gmSections, active, o)}</div>` : ''}
      <div class="rail__back">${tocList([['home', 'All campaigns', null, null, 'back']], '')}</div>`;
  }
  function rail(active, o) {
    const head = active === 'home'
      ? `<div class="rail__title">${esc(QB.gm.name)}</div><div class="rail__meta">2 campaigns</div>`
      : `<div class="rail__title">${esc(QB.campaign.name)}</div><div class="rail__meta">${esc(QB.campaign.system)} · ${QB.campaign.members} members<br>${o.viewer === 'player' ? `You play ${esc(String(o.wviewer || 'Ossian Vale').split(' ')[0])}` : 'You run it'}</div>`;
    return `<nav class="rail" aria-label="Contents">${head}${tocBody(active, o)}</nav>`;
  }
  function sheet(active, o) {
    return `<div class="sheet" data-sheet-panel hidden>
      <button type="button" class="sheet__scrim" data-sheet="close" aria-label="Close contents"></button>
      <nav class="sheet__panel" aria-label="Contents"><div class="sheet__grip" aria-hidden="true"></div>
        <div class="spread" style="margin-bottom: var(--sp-2)"><span class="rail__title">${esc(active === 'home' ? 'Quest Board' : QB.campaign.name)}</span><button type="button" class="btn btn--sm" data-sheet="close">Close</button></div>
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
    const brand = `<span class="appbar__brand">Quest <span>Board</span></span>`;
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
    const brand = `<span class="appbar__brand">Quest <span>Board</span></span>`;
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
      line: s.line || (s.state === 'confirmed' ? `${s.when} · not yet played` : `${s.when} · ${s.state}`),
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
  function searchFor(q, o) {
    const needle = String(q || '').trim().toLowerCase();
    if (!needle) return [];
    const gm = (o && o.viewer) !== 'player';
    return searchIndex()
      .filter(r => !r.gm || gm)                    /* the server never sends a player a GM-only record */
      .filter(r => r.hay.toLowerCase().includes(needle));
  }

  /* Grouped by kind, decided by the owner on 15 September.
     No standing "searching this campaign only" line either: the scope is
     what anyone would assume, so saying it on every search is noise. The
     nothing-found message still names the campaign, because there the name
     is the useful part of the sentence rather than a disclaimer. */
  const GROUP_ORDER = ['Sessions', 'People', 'Wiki', 'Rules'];
  function searchPanel(o) {
    const q = o.q || '';
    if (o.state === 'loading') return `<div class="menu menu--wide" data-search-panel><p class="menu__empty">Searching…</p></div>`;
    if (o.state === 'error') return `<div class="menu menu--wide" data-search-panel><p class="menu__empty" style="color: var(--warn)">Search is not answering.<br><button type="button" class="btn btn--sm" style="margin-top:.5rem">Try again</button></p></div>`;
    if (!q.trim()) return `<div class="menu menu--wide" data-search-panel><p class="menu__empty">A name, a place, a session or a rule.</p></div>`;
    const hits = searchFor(q, o);
    if (!hits.length) return `<div class="menu menu--wide" data-search-panel><p class="menu__empty">Nothing in ${esc(QB.campaign.name)} for “${esc(q)}”.</p></div>`;
    const row = r => `<li class="sr__row"><button type="button">
      ${ic(r.icon, 'sr__icon')}
      <span class="sr__body">
        <span class="sr__title">${esc(r.title)}${o.flat ? `<span class="sr__kind">${esc(r.group)}</span>` : ''}${r.gm ? `<span class="chip qbw-chip qbw-chip--gm">${ic('gm-only')}GM only</span>` : ''}</span>
        <span class="sr__line">${esc(r.line)}</span>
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
    /* Same rule as the bell: the results scroll, "See all" stays reachable. */
    return `<div class="menu menu--wide" data-search-panel><div class="menu__scroll">${body}</div>${foot}</div>`;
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
     nobody wants a licence link. */
  function footer(o) {
    o = o || {};
    const sep = '<span class="foot__sep" aria-hidden="true">·</span>';
    return `<footer class="foot">
      <span class="foot__v">Quest Board ${esc(o.version || '4.4.0')}</span>${sep}
      <a href="#">Help</a>${sep}
      <a href="#">Accessibility</a>${sep}
      <a href="#">Licences &amp; notices</a>
    </footer>`;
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
    config: {
      sections: [],
      gmSections: [],
      sub: {},
      parent: {},
      wikiToc: function () { return ''; }
    }
  };
})();
