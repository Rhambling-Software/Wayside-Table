/* Wayside Table redesign — threads and the audience picker (lane 6, #659).
 *
 * Built once, here, because the catalogue says so twice over: CAMP-20's
 * "build the who-can-see-this picker once and reuse it everywhere" (GM
 * blocks, visibility blocks, map markers, reveals, handouts, discussions),
 * and WIKI-4's "design one thread UI, not two" (the board, an article's Talk
 * tab and a session's Talk tab are the same thread).
 *
 * D59 (owner, 19 September): threads are forum style -- an opening post and
 * replies beneath it, oldest first. A Question can have one reply marked as
 * its answer; a Rumour gets the GM's confirm or deny.
 *
 * The audience model is #593's, settled there for the whole product: the GM
 * plus everyone / the party / chosen players / chosen characters, checked on
 * the server. A player's new thread defaults to the narrowest -- just them and
 * the GM -- which is the one CAMP-19 warns is easy to invert by accident.
 *
 * API: window.QBT = { THREADS, PEOPLE, audText, audPhrase, audPill, audMenu,
 *                     threadRow, board, thread, post, replyBox, typeChip, sees }
 */
(function (root) {
  'use strict';
  const QB = root.QB;
  const { esc, ic, disc } = root.QBS;

  /* ── People ─────────────────────────────────────────────────────────────
     Every name on a post is a PERSON, with the person's own pronouns (#653);
     the character they play sits in the meta line, with its own. */
  const GM = { player: QB.gm.name, pron: QB.gm.pron, gm: true };
  const PEOPLE = [GM].concat(QB.party.map(p => ({ player: p.player, pron: p.playerPron, char: p.char, charPron: p.pron })));
  const person = name => PEOPLE.find(p => p.player === name) || { player: name, pron: '' };
  const first = list => list.length < 2 ? list.join('') : `${list.slice(0, -1).join(', ')} and ${list[list.length - 1]}`;

  /* ── Audiences ──────────────────────────────────────────────────────────
     { k: 'table' }                     everyone at the table
     { k: 'party' }                     the players of the party's characters
     { k: 'mine', with: 'Priya' }       a player and the GM (a player's default)
     { k: 'chosen', who: [...], by: 'players'|'characters' }
     { k: 'gm' }                        GMs only
     The GM is always inside every audience: that is the model, not a policy
     the page could choose to relax. */
  const AUD_ICON = { table: 'members', party: 'party', mine: 'lock', chosen: 'people', gm: 'gm' };
  function audText(a, viewer) {
    const me = viewer || GM.player;
    if (a.k === 'table') return 'Everyone at the table';
    if (a.k === 'party') return 'The party';
    if (a.k === 'gm') return 'GMs only';
    if (a.k === 'mine') return a.with === me ? `Just you and ${GM.player}` : me === GM.player ? `${a.with} and you` : `${a.with} and ${GM.player}`;
    const names = a.who.map(n => (n === me ? 'you' : n));
    const s = first(names.concat(me === GM.player ? 'you' : GM.player));
    return s[0].toUpperCase() + s.slice(1);
  }
  /* The same, mid-sentence: the generic ones lower-cased, names left alone. */
  function audPhrase(a, viewer) {
    const s = audText(a, viewer);
    return a.k === 'table' || a.k === 'party' || /^(Just|You)\b/.test(s) ? s[0].toLowerCase() + s.slice(1) : s;
  }
  /* A pill that says who can see something. `open` draws it as the control it
     is; without, it is a plain label on a post that is narrower than its
     thread. */
  function audPill(a, o) {
    o = o || {};
    const body = `${ic(AUD_ICON[a.k])}<span>${esc(audText(a, o.viewer))}</span>`;
    return o.control
      ? `<button type="button" class="audpill audpill--${a.k}" aria-haspopup="dialog">${body}<span class="audpill__caret" aria-hidden="true">&#9662;</span></button>`
      : `<span class="audpill audpill--${a.k} audpill--label">${body}</span>`;
  }
  /* The picker. `use` says what the audience is for: a new thread (a player's
     default is just them and the GM), a note inside a thread (players first,
     IS-126), or an article (characters first -- used by the wiki lanes). */
  function audMenu(o) {
    o = o || {};
    const gm = o.viewer === GM.player || o.gm;
    const cur = o.current || (gm ? { k: 'table' } : { k: 'mine', with: o.viewer });
    const byChars = o.use === 'article' ? o.by !== 'players' : o.by === 'characters';
    const opts = [
      ['table', 'Everyone at the table', 'All six of you.'],
      ['party', 'The party', 'Whoever plays one of the party’s characters. Here that is everyone but Dana.'],
      gm ? null : ['mine', `Just you and ${GM.player}`, 'Nobody else, until one of you widens it.'],
      ['chosen', 'Chosen people', byChars ? 'Pick characters: whoever plays them now sees it.' : 'Pick who.'],
      gm ? ['gm', 'GMs only', 'You, and any other GM of this campaign.'] : null,
    ].filter(Boolean);
    const chosen = cur.k === 'chosen';
    const picks = byChars
      ? QB.party.map(p => [p.char, `played by ${p.player}`])
      : QB.party.map(p => [p.player, `plays ${p.char}`]);
    return `<div class="menu audmenu" role="dialog" aria-label="Who can see this">
      <div class="menu__head"><b>Who can see this</b>${o.use === 'note' ? '<span class="faint" style="font-size: var(--step--1)">A note for fewer people</span>' : ''}</div>
      <ul class="audmenu__list">${opts.map(([k, t, d]) => `<li><label class="audmenu__opt${cur.k === k ? ' is-on' : ''}">
        <input type="radio" name="aud-${esc(o.id || 'x')}"${cur.k === k ? ' checked' : ''}>${ic(AUD_ICON[k])}
        <span><b>${esc(t)}</b><span class="faint">${esc(d)}</span></span></label></li>`).join('')}</ul>
      ${chosen ? `<div class="audmenu__pick">
        <div class="seg" role="group" aria-label="Choose by"><button type="button" class="seg__btn" aria-pressed="${!byChars}">Players</button><button type="button" class="seg__btn" aria-pressed="${byChars}">Characters</button></div>
        <ul class="audmenu__people">${picks.map(([n, sub]) => `<li><label><input type="checkbox"${(cur.who || []).indexOf(n) !== -1 ? ' checked' : ''}> <b>${esc(n)}</b> <span class="faint">${esc(sub)}</span></label></li>`).join('')}</ul>
      </div>` : ''}
      <div class="menu__foot faint" style="font-size: var(--step--1)">${esc(GM.player)}, as GM, is always included.</div>
    </div>`;
  }

  /* ── Threads ────────────────────────────────────────────────────────────
     The shared fiction's threads. `on` is what a thread is attached to --
     nothing (the board), an article, a session or a quest -- which is also
     which Talk tab lists it. */
  const THREADS = [
    { id: 'split-key', type: 'question', state: 'open', by: 'Marcus', when: '20 minutes ago', aud: { k: 'table' },
      title: 'Did anyone actually keep the brass split-key?', replies: 2, fresh: 2,
      posts: [
        ['Marcus', '20 minutes ago', 'Wren remembers Bastian picking it up in the Drowned Halls, but nobody wrote it down. If it went into the river with the bridge, that is a problem for Monday.'],
        ['Priya', '14 minutes ago', 'It’s on the party page under What we carry — “a brass split-key”. Ossian has it, I think.'],
        ['Tomás', '6 minutes ago', 'Bastian definitely handed it over. Ossian was the only one with a dry pocket.'],
      ] },
    { id: 'twelfth', type: 'question', state: 'answered', by: 'Priya', when: 'Monday', aud: { k: 'table' }, on: ['article', 'The Tidewatch Ledger'],
      title: 'What did the ledger say about the twelfth landing?', replies: 4,
      posts: [
        ['Priya', 'Monday', 'Ossian read the page aloud but I only caught “twelfth landing” and a date. Did it say what was landed?'],
        ['Ines', 'Monday', 'Nix thinks it was cargo, not people — the column was weights.'],
        ['Dana', 'Tuesday', 'It was weights. Forty stone of “assayed silver”, stamped with the split-key, landed at night and never weighed again.', 'answer'],
        ['Marcus', 'Tuesday', 'So the silver is the thing the Accord is hiding.'],
        ['Ines', '2 hours ago', 'Or the silver was never silver.'],
      ] },
    { id: 'wren-key', type: 'question', state: 'open', by: 'Marcus', when: 'this morning', aud: { k: 'table' }, on: ['article', 'The Tidewatch Ledger'],
      title: 'Who pressed the wren-and-key into the back board?', replies: 1,
      posts: [
        ['Marcus', 'this morning', 'Wren would notice a mark like that on a book. Is it the Company’s, or somebody signing their work?'],
        ['Ade', 'this morning', 'Quill’s order uses a wren. Just saying.'],
      ] },
    { id: 'quill', type: 'rumour', state: 'open', by: 'Ade', when: 'yesterday', aud: { k: 'table' }, on: ['quest', 'Where Sister Quill has been'],
      title: 'Someone saw Quill at the assay office the week she went missing',
      replies: 1,
      posts: [
        ['Ade', 'yesterday', 'Heard at the ferry: a sister in grey asked the assayer’s clerk for “the other half”. Quill wasn’t with us that week.'],
        ['Ines', 'yesterday', 'That would explain the scrap in the camp.'],
      ] },
    { id: 'debt', type: 'discussion', by: 'Priya', when: 'last week', aud: { k: 'mine', with: 'Priya' },
      title: 'Ossian’s debt: how much, and to whom?', replies: 1,
      posts: [
        ['Priya', 'last week', 'I’d like the debt to come due this arc. Could it be to someone at the Survey Office?'],
        ['Dana', 'last week', 'Yes, and they already know where he sleeps. I’ll put Odile on it.'],
      ] },
    { id: 'before', type: 'question', state: 'open', by: 'Dana', when: '3 days ago', aud: { k: 'chosen', who: ['Tomás', 'Ines'], by: 'players' },
      title: 'Did Bastian and Nix know each other before Lowmoor?', replies: 1,
      posts: [
        ['Dana', '3 days ago', 'Nothing depends on it, but I’d like to know before Monday. Yes, no, or “it’s complicated”?'],
        ['Tomás', '2 days ago', 'Complicated. Bastian owes Nix a favour and would rather not talk about it.'],
      ] },
    { id: 'manifest', type: 'discussion', by: 'Tomás', when: '9 days ago', aud: { k: 'table' }, on: ['session', 'Session 13'],
      title: 'Who is holding the manifest now?', replies: 5 },
    { id: 'sea-wall', type: 'rumour', state: 'open', by: 'Tomás', when: '2 days ago', aud: { k: 'table' }, on: ['quest', 'The Tidewatch Ledger'],
      title: 'The ferrymen say one landing is under the Amberwake sea wall', replies: 1,
      posts: [
        ['Tomás', '2 days ago', 'The ferryman who took the crate said the old Company boats tied up under the sea wall, not beside it. Bastian didn’t believe him.'],
        ['Marcus', 'yesterday', 'Wren would check the tide tables before calling it nonsense.'],
      ] },
  ];

  const TYPE = {
    question: { open: ['Question', 'chip--warn', 'maybe'], answered: ['Answered', 'chip--on', 'good'] },
    discussion: { _: ['Discussion', '', 'discussions'] },
    rumour: { open: ['Rumour', 'chip--warn', 'lore'], confirmed: ['Rumour · confirmed', 'chip--on', 'good'], denied: ['Rumour · denied', '', 'no'] },
  };
  function typeChip(t) {
    const set = TYPE[t.type];
    const [label, cls, icon] = set[t.state] || set._;
    return `<span class="chip ${cls}">${ic(icon)} ${esc(label)}</span>`;
  }
  /* Who may read a thread: the GM always; a player when the audience reaches
     them. The server is what enforces it -- this only proves the mock does. */
  function sees(t, viewer) {
    if (viewer === GM.player) return true;
    const a = t.aud;
    if (a.k === 'table' || a.k === 'party') return true;
    if (a.k === 'mine') return a.with === viewer;
    if (a.k === 'chosen') return a.by === 'players' ? a.who.indexOf(viewer) !== -1 : a.who.indexOf((person(viewer) || {}).char) !== -1;
    return false;
  }
  function threadRow(t, o) {
    o = o || {};
    const on = t.on && !o.hideOn ? `<span class="trow__on">${ic(t.on[0] === 'article' ? 'wiki' : t.on[0] === 'session' ? 'sessions' : 'quests')} ${esc(t.on[1])}</span>` : '';
    const narrow = t.aud.k !== 'table' && t.aud.k !== 'party';
    return `<li class="trow${t.fresh && o.viewer !== GM.player ? ' trow--new' : ''}">
      <div class="trow__main">
        <div class="trow__top">${typeChip(t)}<a class="trow__title" href="#">${esc(t.title)}</a></div>
        <div class="trow__meta">${esc(t.by === (o.viewer || GM.player) ? 'You' : t.by)} · ${esc(t.when)} · ${t.replies} ${t.replies === 1 ? 'reply' : 'replies'}${on ? ' · ' + on : ''}</div>
      </div>
      <div class="trow__side">${narrow ? audPill(t.aud, { viewer: o.viewer }) : ''}${t.fresh && o.viewer !== GM.player ? `<span class="trow__new">${t.fresh} new</span>` : ''}</div>
    </li>`;
  }
  /* The list, filtered to what `viewer` may read and, for a Talk tab, to what
     the thread is attached to. */
  function board(o) {
    o = o || {};
    const viewer = o.viewer || GM.player;
    let list = THREADS.filter(t => sees(t, viewer));
    if (o.on) list = list.filter(t => t.on && t.on[1] === o.on);
    if (o.only) list = list.filter(t => o.only.indexOf(t.id) !== -1);
    if (!list.length) return `<p class="muted" style="margin: 0; max-width: 56ch">${esc(o.empty || 'Nothing here yet.')}</p>`;
    return `<ul class="tlist">${list.map(t => threadRow(t, Object.assign({}, o, { viewer }))).join('')}</ul>`;
  }

  /* ── One post ───────────────────────────────────────────────────────────
     `kind`: 'answer' (the marked answer), 'note' (a GM note narrower than the
     thread, carrying its own audience), 'hidden' (moderated). */
  function post(p, o) {
    o = o || {};
    const [name, when, text, kind, aud] = p;
    const who = person(name);
    const me = o.viewer || GM.player;
    const gmViewer = me === GM.player;
    if (kind === 'hidden' && !gmViewer) {
      return `<article class="post post--gone"><p class="faint" style="margin: 0">${ic('no')} A post was hidden by ${esc(GM.player)}.</p></article>`;
    }
    const meta = who.gm ? 'runs the table' : `plays ${who.char}`;
    return `<article class="post${kind ? ' post--' + kind : ''}${o.isNew ? ' post--new' : ''}">
      <header class="post__head">
        ${disc(name[0], who.gm ? 'who__disc--gm' : '', who.gm ? { name } : { name: who.char, player: name })}
        <span class="post__who"><b>${esc(name === me ? `${name} (you)` : name)}</b> <span class="faint">${esc(who.pron)} · ${esc(meta)}</span></span>
        ${o.isNew ? '<span class="post__new"><span class="post__newdot" aria-hidden="true"></span>New</span>' : ''}
        <span class="post__when faint">${esc(when)}</span>
        ${kind === 'note' && aud ? audPill(aud, { viewer: me }) : ''}
        ${o.gmTools && gmViewer ? `<button type="button" class="btn btn--ghost btn--sm post__more" aria-label="Moderate this post">${ic('more')}</button>` : ''}
      </header>
      ${kind === 'hidden' ? `<p class="faint" style="margin: 0">${ic('no')} Hidden from everyone else. <button type="button" class="linkish">Show it again</button></p>` : ''}
      <div class="post__body">${esc(text)}</div>
      ${kind === 'answer' ? `<p class="post__answer">${ic('good')} The answer${o.canon ? ` · now canon on <a href="#">${esc(o.canon)}</a>` : ''}</p>` : ''}
      ${o.markable && !kind && !o.opening ? `<div class="post__acts"><button type="button" class="linkish">Mark as the answer</button></div>` : ''}
    </article>`;
  }

  /* ── The reply box ──────────────────────────────────────────────────────
     A reply reaches everyone who can read the thread. A GM can instead make
     it a note for fewer people (IS-144); nobody can make it reach further. */
  function replyBox(t, o) {
    o = o || {};
    const me = o.viewer || GM.player;
    if (o.locked) return `<p class="treply__locked faint">${ic('lock')} ${esc(GM.player)} locked this thread on 18 September. It can still be read.</p>`;
    return `<div class="treply">
      <textarea class="field" rows="3" placeholder="Reply">${esc(o.text || '')}</textarea>
      <div class="treply__foot">
        <span class="faint" style="font-size: var(--step--1)">${o.noteAud ? `A note for ${esc(audPhrase(o.noteAud, me))}${o.noteAud.k === 'table' || o.noteAud.k === 'gm' ? '' : ' only'}` : `Seen by everyone who can read this thread: ${esc(audPhrase(t.aud, me))}`}</span>
        ${me === GM.player ? `<button type="button" class="linkish">${o.noteAud ? 'Make it a reply to everyone' : 'Make it a note for fewer people'}</button>` : ''}
        <span style="margin-left: auto"><button type="button" class="btn btn--primary btn--sm"${o.busy ? ' disabled' : ''}>${o.busy ? 'Posting…' : o.noteAud ? 'Post the note' : 'Reply'}</button></span>
      </div>
      ${o.refused ? `<p class="form__err" style="margin: var(--sp-2) 0 0">${ic('warning')} ${esc(o.refused)}</p>` : ''}
    </div>`;
  }

  /* ── A whole thread ─────────────────────────────────────────────────────
     Header (type, title, who can see it, follow), the posts oldest first, and
     the reply box. `gm` tools: the audience is a control, posts have a
     moderation menu, and a Question's replies can be marked as the answer. */
  function thread(id, o) {
    o = o || {};
    const t = Object.assign({}, THREADS.find(x => x.id === id), o.patch || {});
    const me = o.viewer || GM.player;
    const gm = me === GM.player;
    const posts = (o.posts || t.posts || []);
    /* Whoever asked, or a GM, marks the reply that settles it -- never the
       question itself. */
    const markable = (gm || t.by === me) && t.type === 'question' && t.state === 'open';
    return `<div class="thread">
      <header class="thread__head">
        <div class="thread__top">${typeChip(t)}${t.on ? `<span class="trow__on">${ic(t.on[0] === 'article' ? 'wiki' : t.on[0] === 'session' ? 'sessions' : 'quests')} on <a href="#">${esc(t.on[1])}</a></span>` : ''}</div>
        <h2 class="thread__title">${esc(t.title)}</h2>
        <div class="thread__meta">
          ${audPill(t.aud, { viewer: me, control: gm && !o.lockedAud })}
          <span class="faint">Started by ${esc(t.by === me ? 'you' : t.by)} · ${esc(t.when)}</span>
          <span style="margin-left: auto" class="row-wrap">
            ${t.type === 'rumour' && gm && t.state === 'open' ? `<button type="button" class="btn btn--sm">${ic('good')} Confirm it</button><button type="button" class="btn btn--sm">${ic('no')} Deny it</button>` : ''}
            <button type="button" class="btn btn--sm${o.following ? '' : ' btn--ghost'}" aria-pressed="${!!o.following}">${o.following ? `${ic('bell')} Following` : 'Follow'}</button>
            ${gm ? `<button type="button" class="btn btn--ghost btn--sm" aria-label="More">${ic('more')}</button>` : ''}
          </span>
        </div>
        ${t.type === 'rumour' && t.state !== 'open' ? `<p class="thread__verdict thread__verdict--${t.state}">${ic(t.state === 'confirmed' ? 'good' : 'no')} ${esc(GM.player)} ${t.state === 'confirmed' ? 'confirmed this. It is true in the story.' : 'denied this. It is not true — though somebody in the story may still believe it.'}</p>` : ''}
      </header>
      <div class="thread__posts">${posts.map((p, i) => {
        /* #1020 (IS-481): `newFrom` is the index of the first post that was unread when the thread was opened;
           everything from there on, that is not the reader's own, is marked, with a line above the first. */
        const isNew = o.newFrom != null && i >= o.newFrom && p[0] !== me;
        return (isNew && i === o.newFrom ? '<div class="thread__since">New since you were last here</div>' : '') +
          post(p, { viewer: me, gmTools: gm && o.gmTools, markable, opening: i === 0, canon: o.canon, isNew });
      }).join('')}</div>
      ${o.noReply ? '' : replyBox(t, Object.assign({ viewer: me }, o.reply || {}))}
    </div>`;
  }

  root.QBT = { THREADS, PEOPLE, audText, audPhrase, audPill, audMenu, threadRow, board, thread, post, replyBox, typeChip, sees };
})(window);
