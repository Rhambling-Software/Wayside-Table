/* Wayside Table custom icon set (#661).
 *
 * Grid: viewBox 0 0 24 24, drawn inside 2-22. Every icon is one geometry that
 * looks.css renders three ways, so nothing here sets fill, stroke or style.
 *
 * Two layers per icon, each element gets its class when the SVG is built:
 *   p  (.qi-p)  primary: outlines and lines, always stroked, never filled.
 *   s  (.qi-s)  secondary: closed shapes, always filled (solid in Notice Board,
 *               a tint in Game Night and Illuminated). Drawn first, under p.
 *
 * The rule that keeps all three looks legible: a secondary shape never sits
 * under a primary line that carries meaning, because at full opacity the fill
 * swallows it. Detail that has to show inside a filled area is either kept
 * clear of it (at least 2 units) or cut out of the shape as a hole, using a
 * counter-wound subpath (the RSVP discs, the padlock, the key bow).
 *
 * Legibility budget at 16px: about 5 primary strokes, nothing smaller than 2
 * units, no gap between strokes under 2 units, stroke width 1.5 to 2.25.
 *
 * API: QBI.names (every icon, in catalogue order) and QBI.svg(name, {cls, label}).
 */
(function () {
  'use strict';

  var D = {
    /* ── Shell ─────────────────────────────────────────────────────────── */
    home: {
      s: ['<path d="M10 20.5V15h4v5.5z"/>'],
      p: ['<path d="M3 11.5 12 4l9 7.5"/>', '<path d="M5.5 9.5v11h13v-11"/>', '<path d="M10 20.5V15h4v5.5"/>']
    },
    'needs-you': {
      s: ['<circle cx="12" cy="5.5" r="2.5"/>'],
      p: ['<path d="M9 6.5H6.5A1.5 1.5 0 0 0 5 8v11.5A1.5 1.5 0 0 0 6.5 21h11a1.5 1.5 0 0 0 1.5-1.5V8a1.5 1.5 0 0 0-1.5-1.5H15"/>', '<circle cx="12" cy="5.5" r="2.5"/>', '<path d="M8.5 12h7M8.5 16h4.5"/>']
    },
    bell: {
      s: ['<path d="M5.5 17c1.5-1.5 2-3.5 2-6.5a4.5 4.5 0 0 1 9 0c0 3 .5 5 2 6.5z"/>'],
      p: ['<path d="M5.5 17c1.5-1.5 2-3.5 2-6.5a4.5 4.5 0 0 1 9 0c0 3 .5 5 2 6.5z"/>', '<path d="M12 6V2.75"/>', '<path d="M10.5 20.5h3"/>']
    },
    contents: {
      s: ['<path d="M3 5.5h5c2.2 0 4 1.3 4 3.2V20c-.6-1.2-2-1.8-4-1.8H3z"/>'],
      p: ['<path d="M3 5.5h5c2.2 0 4 1.3 4 3.2V20c-.6-1.2-2-1.8-4-1.8H3z"/>', '<path d="M21 5.5h-5c-2.2 0-4 1.3-4 3.2V20c.6-1.2 2-1.8 4-1.8h5z"/>']
    },
    search: {
      /* A glint, not the whole glass: a solid lens reads as a paddle. */
      s: ['<path d="M7 10.5a3.5 3.5 0 0 1 3.5-3.5v2A1.5 1.5 0 0 0 9 10.5z"/>'],
      p: ['<circle cx="10.5" cy="10.5" r="6.5"/>', '<path d="M15.3 15.3l5.2 5.2"/>']
    },
    back: {
      p: ['<path d="M19.5 12h-15"/>', '<path d="M10.5 6l-6 6 6 6"/>']
    },
    more: {
      s: ['<circle cx="5" cy="12" r="1.75"/>', '<circle cx="12" cy="12" r="1.75"/>', '<circle cx="19" cy="12" r="1.75"/>'],
      p: ['<circle cx="5" cy="12" r="1.75"/>', '<circle cx="12" cy="12" r="1.75"/>', '<circle cx="19" cy="12" r="1.75"/>']
    },
    close: {
      p: ['<path d="M6 6l12 12M18 6 6 18"/>']
    },
    add: {
      p: ['<path d="M12 4.5v15M4.5 12h15"/>']
    },
    edit: {
      /* A pencil on the diagonal; the sharpened cone is the fill. */
      s: ['<path d="M15.42 5.48 19.8 4.2l-1.27 4.39z"/>'],
      p: ['<path d="M4.44 16.46 15.42 5.48l3.11 3.11L7.55 19.57z"/>', '<path d="M15.42 5.48 19.8 4.2l-1.27 4.39z"/>', '<path d="M7.29 14.31 10.4 17.42"/>']
    },
    settings: {
      s: ['<circle cx="12" cy="12" r="2.75"/>'],
      p: ['<path d="M10.37 5.19L10.55 2.81H13.45L13.63 5.19A7 7 0 0 1 15.66 6.03L17.47 4.48L19.52 6.53L17.97 8.34A7 7 0 0 1 18.81 10.37L21.19 10.55V13.45L18.81 13.63A7 7 0 0 1 17.97 15.66L19.52 17.47L17.47 19.52L15.66 17.97A7 7 0 0 1 13.63 18.81L13.45 21.19H10.55L10.37 18.81A7 7 0 0 1 8.34 17.97L6.53 19.52L4.48 17.47L6.03 15.66A7 7 0 0 1 5.19 13.63L2.81 13.45V10.55L5.19 10.37A7 7 0 0 1 6.03 8.34L4.48 6.53L6.53 4.48L8.34 6.03A7 7 0 0 1 10.37 5.19z"/>', '<circle cx="12" cy="12" r="2.75"/>']
    },
    help: {
      p: ['<circle cx="12" cy="12" r="9"/>', '<path d="M9.25 9a2.75 2.75 0 1 1 3.9 2.5c-.75.35-1.15.9-1.15 1.7v.3"/>', '<path d="M12 17.5h.01"/>']
    },
    'sign-out': {
      s: ['<path d="M4.5 3.5h9v17h-9z"/>'],
      p: ['<path d="M13.5 3.5h-9v17h9"/>', '<path d="M9.5 12h11"/>', '<path d="M17 8.5l3.5 3.5-3.5 3.5"/>']
    },
    theme: {
      s: ['<path d="M12 7.5a4.5 4.5 0 0 1 0 9z"/>'],
      p: ['<circle cx="12" cy="12" r="4.5"/>', '<path d="M12 7.5v9"/>', '<path d="M12 2v1.5M12 20.5V22M2 12h1.5M4.93 4.93 6 6M4.93 19.07 6 18"/>']
    },
    campaigns: {
      s: ['<path d="M8 8.5V5.5A1.5 1.5 0 0 1 9.5 4H19a1.5 1.5 0 0 1 1.5 1.5V15a1.5 1.5 0 0 1-1.5 1.5h-3v-8z"/>'],
      p: ['<path d="M8 8.5V5.5A1.5 1.5 0 0 1 9.5 4H19a1.5 1.5 0 0 1 1.5 1.5V15a1.5 1.5 0 0 1-1.5 1.5h-3"/>', '<rect x="3.5" y="8.5" width="12.5" height="12.5" rx="1.5"/>', '<path d="M7.5 13h4.5M7.5 17h2.5"/>']
    },

    /* ── Campaign ──────────────────────────────────────────────────────── */
    'this-week': {
      s: ['<rect x="12.5" y="13.5" width="4" height="4" rx=".5"/>'],
      p: ['<rect x="3.5" y="4" width="17" height="17.5" rx="1.5"/>', '<path d="M3.5 9.5h17M8 2.5v3M16 2.5v3"/>', '<rect x="12.5" y="13.5" width="4" height="4" rx=".5"/>']
    },
    sessions: {
      s: ['<path d="M7.6 20.5c.5-2.4 2.6-3.8 4.4-4.5 1.8.7 3.9 2.1 4.4 4.5z"/>'],
      p: ['<path d="M5.5 3h13M5.5 21h13"/>', '<path d="M7 3c0 5 4 6.5 4 9s-4 4-4 9M17 3c0 5-4 6.5-4 9s4 4 4 9"/>']
    },
    highlights: {
      s: ['<circle cx="7.5" cy="15" r="2.5"/>', '<circle cx="16.5" cy="15" r="2.5"/>'],
      p: ['<circle cx="7.5" cy="15" r="2.5"/>', '<circle cx="16.5" cy="15" r="2.5"/>', '<path d="M5 15c0-4.2 1.6-6.7 5-8M14 15c0-4.2 1.6-6.7 5-8"/>']
    },
    storyline: {
      s: ['<rect x="3" y="4" width="3" height="16" rx="1.5"/>', '<rect x="18" y="4" width="3" height="16" rx="1.5"/>'],
      p: ['<rect x="3" y="4" width="3" height="16" rx="1.5"/>', '<rect x="18" y="4" width="3" height="16" rx="1.5"/>', '<path d="M6 6h12M6 18h12"/>', '<path d="M10 10h4M10 14h4"/>']
    },
    analytics: {
      s: ['<rect x="3.5" y="13" width="3" height="7.5" rx=".5"/>', '<rect x="10.5" y="8" width="3" height="12.5" rx=".5"/>', '<rect x="17.5" y="3.5" width="3" height="17" rx=".5"/>'],
      p: ['<rect x="3.5" y="13" width="3" height="7.5" rx=".5"/>', '<rect x="10.5" y="8" width="3" height="12.5" rx=".5"/>', '<rect x="17.5" y="3.5" width="3" height="17" rx=".5"/>']
    },
    members: {
      s: ['<path d="M3 21c0-3.6 2.5-6 5.5-6s5.5 2.4 5.5 6z"/>'],
      p: ['<circle cx="8.5" cy="8" r="2.75"/>', '<path d="M3 21c0-3.6 2.5-6 5.5-6s5.5 2.4 5.5 6z"/>', '<circle cx="17.5" cy="6.5" r="2.25"/>', '<path d="M16.25 13.1c2.9 0 4.75 2 4.75 5.4"/>']
    },
    discussions: {
      s: ['<path d="M4.5 9h9a1.5 1.5 0 0 1 1.5 1.5V16a1.5 1.5 0 0 1-1.5 1.5H9l-3.5 3v-3h-1A1.5 1.5 0 0 1 3 16v-5.5A1.5 1.5 0 0 1 4.5 9z"/>'],
      p: ['<path d="M4.5 9h9a1.5 1.5 0 0 1 1.5 1.5V16a1.5 1.5 0 0 1-1.5 1.5H9l-3.5 3v-3h-1A1.5 1.5 0 0 1 3 16v-5.5A1.5 1.5 0 0 1 4.5 9z"/>', '<path d="M9 9V5a1.5 1.5 0 0 1 1.5-1.5h9A1.5 1.5 0 0 1 21 5v5.5a1.5 1.5 0 0 1-1.5 1.5h-1v3L15 12"/>']
    },
    safety: {
      s: ['<path d="M12 2.5 4.5 5.5V11c0 5 3.2 8.6 7.5 10.5z"/>'],
      p: ['<path d="M12 2.5 4.5 5.5V11c0 5 3.2 8.6 7.5 10.5 4.3-1.9 7.5-5.5 7.5-10.5V5.5z"/>', '<path d="M12 2.5v19"/>']
    },
    prep: {
      s: ['<path d="M7 13.5h10l2 5.5a1.5 1.5 0 0 1-1.4 2H6.4A1.5 1.5 0 0 1 5 19z"/>'],
      p: ['<path d="M7 13.5h10l2 5.5a1.5 1.5 0 0 1-1.4 2H6.4A1.5 1.5 0 0 1 5 19z"/>', '<path d="M20.5 3c-4 .3-6.5 3.2-7 7 3.8-.5 6.7-3 7-7z"/>', '<path d="M11 13.5l2.5-3.5"/>']
    },
    suggestions: {
      s: ['<path d="M18 12c.35 2.3 1.7 3.65 4 4-2.3.35-3.65 1.7-4 4-.35-2.3-1.7-3.65-4-4 2.3-.35 3.65-1.7 4-4z"/>'],
      p: ['<rect x="4" y="3" width="11" height="18" rx="1.5"/>', '<path d="M8 8h3M8 12h3"/>', '<path d="M18 12c.35 2.3 1.7 3.65 4 4-2.3.35-3.65 1.7-4 4-.35-2.3-1.7-3.65-4-4 2.3-.35 3.65-1.7 4-4z"/>']
    },
    invite: {
      s: ['<circle cx="12" cy="12" r="2.5"/>'],
      p: ['<rect x="3" y="5.5" width="18" height="13" rx="1.5"/>', '<path d="M3.5 6.5 10 10.9M20.5 6.5 14 10.9"/>', '<circle cx="12" cy="12" r="2.5"/>']
    },

    /* ── Wiki ──────────────────────────────────────────────────────────── */
    wiki: {
      s: ['<path d="M5 18.5v-14A1.5 1.5 0 0 1 6.5 3H19v13.5H7a2 2 0 0 0-2 2z"/>'],
      p: ['<path d="M5 18.5v-14A1.5 1.5 0 0 1 6.5 3H19v13.5H7a2 2 0 0 0-2 2z"/>', '<path d="M5 18.5A2.5 2.5 0 0 0 7.5 21H19v-4.5"/>', '<rect x="16.5" y="7.5" width="4" height="4" rx="1"/>']
    },
    people: {
      s: ['<path d="M4.5 21c0-4.1 3.4-6.5 7.5-6.5s7.5 2.4 7.5 6.5z"/>'],
      p: ['<circle cx="12" cy="7" r="3.5"/>', '<path d="M4.5 21c0-4.1 3.4-6.5 7.5-6.5s7.5 2.4 7.5 6.5z"/>']
    },
    places: {
      s: ['<path d="M5.5 9.5 12 3l6.5 6.5z"/>'],
      p: ['<path d="M5.5 9.5 12 3l6.5 6.5z"/>', '<path d="M7.5 9.5 7 21M16.5 9.5 17 21"/>', '<path d="M4.5 21h15"/>', '<path d="M12 13.5V16"/>']
    },
    groups: {
      s: ['<path d="M5.5 4H19l-3 4.5 3 4.5H5.5z"/>'],
      p: ['<path d="M5.5 21.5V2.5"/>', '<path d="M5.5 4H19l-3 4.5 3 4.5H5.5"/>']
    },
    things: {
      s: ['<path d="M4 11.5V9a4.5 4.5 0 0 1 4.5-4.5h7A4.5 4.5 0 0 1 20 9v2.5z"/>'],
      p: ['<path d="M4 11.5V9a4.5 4.5 0 0 1 4.5-4.5h7A4.5 4.5 0 0 1 20 9v2.5z"/>', '<path d="M4 11.5v8A1.5 1.5 0 0 0 5.5 21h13a1.5 1.5 0 0 0 1.5-1.5v-8"/>', '<path d="M12 11.5V15"/>']
    },
    events: {
      s: ['<circle cx="16.5" cy="7.5" r="3.5"/>'],
      p: ['<circle cx="16.5" cy="7.5" r="3.5"/>', '<path d="M13.5 10.5 4 20"/>', '<path d="M9 9l-4.5 4.5M15 15l-4.5 4.5"/>']
    },
    lore: {
      /* An open book under a star. contents fills its left page, look-up carries a
         lens, wiki is shut: here the star is the only filled part, so the three
         open books read apart at 16px. */
      s: ['<path d="M12 3.2c.53 1.7 1.7 2.87 3.4 3.4-1.7.53-2.87 1.7-3.4 3.4-.53-1.7-1.7-2.87-3.4-3.4 1.7-.53 2.87-1.7 3.4-3.4z"/>'],
      p: ['<path d="M3 11.5h5c2.2 0 4 1.2 4 3v6.5c-.6-1-2-1.5-4-1.5H3z"/>', '<path d="M21 11.5h-5c-2.2 0-4 1.2-4 3v6.5c.6-1 2-1.5 4-1.5h5z"/>', '<path d="M12 3.2c.53 1.7 1.7 2.87 3.4 3.4-1.7.53-2.87 1.7-3.4 3.4-.53-1.7-1.7-2.87-3.4-3.4 1.7-.53 2.87-1.7 3.4-3.4z"/>']
    },
    quests: {
      s: ['<path d="M15.5 8.5l-2 5-5 2 2-5z"/>'],
      p: ['<circle cx="12" cy="12" r="9"/>', '<path d="M15.5 8.5l-2 5-5 2 2-5z"/>']
    },
    map: {
      s: ['<path d="M9 4l6 2.5V20l-6-2.5z"/>'],
      p: ['<path d="M3 6.5 9 4l6 2.5L21 4v13.5L15 20l-6-2.5L3 20z"/>', '<path d="M9 4v13.5M15 6.5V20"/>']
    },
    party: {
      s: ['<path d="M12 3c2.7 2.5 5 4.8 5 7.5a5 5 0 0 1-10 0c0-1.8.8-3.2 2.1-4.3.2 1.3.9 2.3 1.9 2.5C10.4 6.8 10.9 4.8 12 3z"/>'],
      p: ['<path d="M12 3c2.7 2.5 5 4.8 5 7.5a5 5 0 0 1-10 0c0-1.8.8-3.2 2.1-4.3.2 1.3.9 2.3 1.9 2.5C10.4 6.8 10.9 4.8 12 3z"/>', '<path d="M4 21.5l16-3M4 18.5l16 3"/>']
    },
    handouts: {
      /* Only the torn strip is filled: a whole filled sheet is a featureless block at 16px. */
      s: ['<path d="M5 14.5h14V20l-3.5-3-3.5 3-3.5-3L5 20z"/>'],
      p: ['<path d="M5 3h14v17l-3.5-3-3.5 3-3.5-3L5 20z"/>', '<path d="M9 7.5h6M9 11.5h6"/>']
    },
    rules: {
      s: ['<path d="M12 2.2l8.49 14.7H3.51z"/>'],
      p: ['<path d="M12 2.2l8.49 4.9v9.8L12 21.8l-8.49-4.9V7.1z"/>', '<path d="M12 2.2l8.49 14.7H3.51z"/>']
    },
    'wiki-health': {
      p: ['<rect x="4" y="3" width="16" height="18" rx="1.5"/>', '<path d="M8 12.5h1.75l1.5-3.5 2.5 6.5 1.5-3H16"/>']
    },
    'gm-only': {
      s: ['<circle cx="12" cy="12" r="2.75"/>'],
      p: ['<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/>', '<circle cx="12" cy="12" r="2.75"/>', '<path d="M4 20 20 4"/>']
    },
    'view-as': {
      s: ['<circle cx="12" cy="12" r="2.75"/>'],
      p: ['<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/>', '<circle cx="12" cy="12" r="2.75"/>']
    },

    /* ── Session and table ─────────────────────────────────────────────── */
    'calendar-add': {
      s: ['<path d="M3.5 9.5v-4A1.5 1.5 0 0 1 5 4h14a1.5 1.5 0 0 1 1.5 1.5v4z"/>'],
      p: ['<rect x="3.5" y="4" width="17" height="17.5" rx="1.5"/>', '<path d="M3.5 9.5h17M8 2.5v3M16 2.5v3"/>', '<path d="M12 13.5v4M10 15.5h4"/>']
    },
    clock: {
      /* No filled face: it would swallow the hands. The winding crown carries the fill. */
      s: ['<rect x="10.5" y="2.25" width="3" height="1.5" rx=".5"/>'],
      p: ['<circle cx="12" cy="13.25" r="8"/>', '<path d="M12 9v4.25l3.25 2"/>', '<rect x="10.5" y="2.25" width="3" height="1.5" rx=".5"/>']
    },
    /* RSVP: a token with the mark cut into it, so the mark survives a solid fill. */
    yes: {
      s: ['<path d="M12 2A10 10 0 1 1 12 22A10 10 0 1 1 12 2zM5.71 14.59L8.41 17.29A3.1 3.1 0 0 0 12.83 17.25L18.33 11.55A3.1 3.1 0 0 0 13.87 7.25L10.56 10.68L10.09 10.21A3.1 3.1 0 0 0 5.71 14.59z"/>'],
      p: ['<path d="M7.9 12.4l2.7 2.7 5.5-5.7"/>']
    },
    maybe: {
      /* Same token as yes and no; the hole is the question mark's channel, so the
         disc stays filled where help's thin ring is empty. */
      s: ['<path d="M12 2A10 10 0 1 1 12 22A10 10 0 1 1 12 2zM14.29 14.41A5.325 5.325 0 1 0 9.71 14.41A3.2 3.2 0 1 0 14.29 14.41z"/>'],
      p: ['<path d="M9.88 9.03a2.2 2.2 0 1 1 2.5 2.74c-.2.3-.33.5-.33.6"/>', '<path d="M12 16.65h.01"/>']
    },
    no: {
      s: ['<path d="M12 2A10 10 0 1 1 12 22A10 10 0 1 1 12 2zM16.38 12L17.39 10.99A3.1 3.1 0 0 0 13.01 6.61L12 7.62L10.99 6.61A3.1 3.1 0 0 0 6.61 10.99L7.62 12L6.61 13.01A3.1 3.1 0 0 0 10.99 17.39L12 16.38L13.01 17.39A3.1 3.1 0 0 0 17.39 13.01z"/>'],
      p: ['<path d="M8.8 8.8l6.4 6.4M15.2 8.8l-6.4 6.4"/>']
    },
    vote: {
      s: ['<rect x="8" y="3" width="8" height="8"/>'],
      p: ['<rect x="8" y="3" width="8" height="8"/>', '<rect x="3.5" y="11" width="17" height="10" rx="1.5"/>', '<path d="M9.5 16h5"/>']
    },
    table: {
      /* Side view: a trestle table with a die on it, so it is not a bench or a desk. */
      s: ['<rect x="2.5" y="11" width="19" height="2.5" rx=".75"/>'],
      p: ['<rect x="2.5" y="11" width="19" height="2.5" rx=".75"/>', '<path d="M6 13.5 4.5 20.5M18 13.5l1.5 7"/>', '<path d="M5.2 17.5h13.6"/>', '<rect x="9.75" y="6.5" width="4.5" height="4.5" rx="1"/>']
    },
    record: {
      s: ['<rect x="9" y="2.5" width="6" height="11" rx="3"/>'],
      p: ['<rect x="9" y="2.5" width="6" height="11" rx="3"/>', '<path d="M5 10.5a7 7 0 0 0 14 0"/>', '<path d="M12 17.5V21M8.5 21h7"/>']
    },
    live: {
      s: ['<circle cx="12" cy="12" r="1.5"/>'],
      p: ['<circle cx="12" cy="12" r="1.5"/>', '<path d="M16.21 8.46a5.5 5.5 0 0 1 0 7.07M7.79 15.54a5.5 5.5 0 0 1 0-7.07"/>', '<path d="M19.28 5.89a9.5 9.5 0 0 1 0 12.22M4.72 18.11a9.5 9.5 0 0 1 0-12.22"/>']
    },
    reveal: {
      /* The face is the pip on the face-up card; a solid card is a blank block at 16px. */
      s: ['<path d="M15.5 12.25l2 3-2 3-2-3z"/>'],
      p: ['<rect x="10.5" y="9" width="10" height="12.5" rx="1.5"/>', '<path d="M3.5 12l4-1.5v11l-4-1.5z"/>', '<path d="M5 7c1-2.5 3.5-3.5 7-2"/>', '<path d="M10.87 2.78 12 5l-2.39.73"/>']
    },
    spotlight: {
      /* A fixture at the top and the lit cone below it; the light is the fill. */
      s: ['<path d="M9.44 6.02 19.64 14.62 11.16 20.98 5.76 8.78z"/>'],
      p: ['<path d="M6.72 3.56 9.44 6.02 5.76 8.78 4.16 5.48z"/>', '<path d="M9.44 6.02 19.64 14.62 11.16 20.98 5.76 8.78z"/>']
    },
    shelf: {
      /* The front card's face is its pip, for the same reason as reveal. */
      s: ['<path d="M12 10.5l2 3.25-2 3.25-2-3.25z"/>'],
      p: ['<rect x="7" y="7.5" width="10" height="12.5" rx="1"/>', '<path d="M7 17.67 2.92 6.39 9.5 4l1.27 3.5M17 17.67l4.08-11.28L14.5 4l-1.27 3.5"/>']
    },
    note: {
      s: ['<path d="M14 3v5h5z"/>'],
      p: ['<path d="M5 4.5A1.5 1.5 0 0 1 6.5 3H14l5 5v11.5a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 5 19.5z"/>', '<path d="M14 3v5h5"/>', '<path d="M9 12.5h6M9 16.5h4"/>']
    },
    'look-up': {
      /* The left page, as in contents: a filled lens this small swallows the book. */
      s: ['<path d="M2.5 3.5h4c1.7 0 3 1 3 2.5v8.5c-.5-.9-1.6-1.5-3-1.5h-4z"/>'],
      p: ['<path d="M2.5 3.5h4c1.7 0 3 1 3 2.5v8.5c-.5-.9-1.6-1.5-3-1.5h-4z"/>', '<path d="M16.5 11V3.5h-4c-1.7 0-3 1-3 2.5"/>', '<circle cx="15.5" cy="15.5" r="4.5"/>', '<path d="M18.7 18.7l2.3 2.3"/>']
    },
    'whos-here': {
      s: ['<circle cx="12" cy="9.5" r="2.75"/>', '<path d="M6.5 21.5c0-3.2 2.5-5.25 5.5-5.25s5.5 2.05 5.5 5.25z"/>'],
      p: ['<circle cx="12" cy="9.5" r="2.75"/>', '<path d="M6.5 21.5c0-3.2 2.5-5.25 5.5-5.25s5.5 2.05 5.5 5.25z"/>', '<circle cx="4.5" cy="5" r="2"/>', '<circle cx="19.5" cy="5" r="2"/>', '<path d="M1.75 14.75c.2-2.5 1.3-3.75 2.75-3.75s2.55 1.25 2.75 3.75M16.75 14.75c.2-2.5 1.3-3.75 2.75-3.75s2.55 1.25 2.75 3.75"/>']
    },
    leave: {
      s: ['<path d="M5 3h9v18H5z"/>'],
      p: ['<path d="M5 3h9v18H5z"/>', '<path d="M14 3l5.5 2v14L14 21"/>']
    },
    recap: {
      s: ['<path d="M13 3v6l2.5-2 2.5 2V3z"/>'],
      p: ['<rect x="5" y="3" width="14" height="18" rx="1.5"/>', '<path d="M13 3v6l2.5-2 2.5 2V3"/>', '<path d="M9 13h6M9 17h4"/>']
    },
    'event-log': {
      s: ['<path d="M5 2.75 6.75 4.5 5 6.25 3.25 4.5z"/>', '<path d="M5 10.25 6.75 12 5 13.75 3.25 12z"/>', '<path d="M5 17.75 6.75 19.5 5 21.25 3.25 19.5z"/>'],
      p: ['<path d="M5 2.75 6.75 4.5 5 6.25 3.25 4.5z"/>', '<path d="M5 10.25 6.75 12 5 13.75 3.25 12z"/>', '<path d="M5 17.75 6.75 19.5 5 21.25 3.25 19.5z"/>', '<path d="M11 4.5h9.5M11 12h9.5M11 19.5h9.5"/>']
    },
    loot: {
      s: ['<circle cx="18" cy="17.5" r="3"/>'],
      p: ['<path d="M9.5 9C6 11 4 14 4 17c0 2.5 2 4 4.5 4h5c2.5 0 4.5-1.5 4.5-4 0-3-2-6-5.5-8z"/>', '<path d="M9.5 9 8 4.5h7L13.5 9"/>', '<circle cx="18" cy="17.5" r="3"/>']
    },
    xp: {
      s: ['<path d="M12 2.5c.8 5.2 3.5 8.2 9.5 9.5-6 1.3-8.7 4.3-9.5 9.5-.8-5.2-3.5-8.2-9.5-9.5 6-1.3 8.7-4.3 9.5-9.5z"/>'],
      p: ['<path d="M12 2.5c.8 5.2 3.5 8.2 9.5 9.5-6 1.3-8.7 4.3-9.5 9.5-.8-5.2-3.5-8.2-9.5-9.5 6-1.3 8.7-4.3 9.5-9.5z"/>']
    },
    attendance: {
      p: ['<path d="M3 7.5 5.5 10 10 5M3 16.5 5.5 19 10 14"/>', '<path d="M14 7.5h7M14 16.5h7"/>']
    },

    /* ── Status ────────────────────────────────────────────────────────── */
    gm: {
      s: ['<rect x="4.5" y="16" width="15" height="4"/>'],
      p: ['<path d="M4.5 16 3 7l5 3.5 4-6 4 6 5-3.5-1.5 9z"/>', '<rect x="4.5" y="16" width="15" height="4"/>']
    },
    owner: {
      s: ['<path d="M7.5 3a4.5 4.5 0 1 1 0 9 4.5 4.5 0 1 1 0-9zM7.5 6a1.5 1.5 0 1 0 0 3 1.5 1.5 0 1 0 0-3z"/>'],
      p: ['<circle cx="7.5" cy="7.5" r="4.5"/>', '<path d="M10.7 10.7l9.8 9.8"/>', '<path d="M15.5 15.5l2.5-2.5M18.5 18.5l2-2"/>']
    },
    warning: {
      p: ['<path d="M10.3 3.9a2 2 0 0 1 3.4 0l7.8 13.6a2 2 0 0 1-1.7 3H4.2a2 2 0 0 1-1.7-3z"/>', '<path d="M12 9v4.5"/>', '<path d="M12 17h.01"/>']
    },
    lock: {
      s: ['<path d="M7 10.5h10a2 2 0 0 1 2 2V19a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-6.5a2 2 0 0 1 2-2zM12 14a1.75 1.75 0 1 0 0 3.5 1.75 1.75 0 1 0 0-3.5z"/>'],
      p: ['<path d="M8 10.5v-3a4 4 0 0 1 8 0v3"/>', '<rect x="5" y="10.5" width="14" height="10.5" rx="2"/>']
    },
    good: {
      s: ['<path d="M8.75 15.1 6.5 21.5l2-1 1.25 1.5L11 16z"/>', '<path d="M15.25 15.1l2.25 6.4-2-1-1.25 1.5L13 16z"/>'],
      p: ['<circle cx="12" cy="9.5" r="6.5"/>', '<path d="M9.5 9.75l1.75 1.75 3.25-3.25"/>', '<path d="M8.75 15.1 6.5 21.5l2-1 1.25 1.5L11 16M15.25 15.1l2.25 6.4-2-1-1.25 1.5L13 16"/>']
    }

  };

  var NAMES = [
    'home', 'needs-you', 'bell', 'contents', 'search', 'back', 'more', 'close', 'add', 'edit',
    'settings', 'help', 'sign-out', 'theme', 'campaigns',
    'this-week', 'sessions', 'highlights', 'storyline', 'analytics', 'members', 'discussions',
    'safety', 'prep', 'suggestions', 'invite',
    'wiki', 'people', 'places', 'groups', 'things', 'events', 'lore', 'quests', 'map', 'party',
    'handouts', 'rules', 'wiki-health', 'gm-only', 'view-as',
    'calendar-add', 'clock', 'yes', 'maybe', 'no', 'vote', 'table', 'record', 'live', 'reveal',
    'spotlight', 'shelf', 'note', 'look-up', 'whos-here', 'leave', 'recap', 'event-log', 'loot',
    'xp', 'attendance',
    'gm', 'owner', 'warning', 'lock', 'good'
  ];

  function esc(v) {
    return String(v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function layer(list, cls) {
    var out = '';
    for (var i = 0; list && i < list.length; i++) {
      out += list[i].replace(/^<(\w+)/, '<$1 class="' + cls + '"');
    }
    return out;
  }

  var cache = {};
  function body(name) {
    if (!cache[name]) cache[name] = layer(D[name].s, 'qi-s') + layer(D[name].p, 'qi-p');
    return cache[name];
  }

  window.QBI = {
    names: NAMES.slice(),
    svg: function (name, opts) {
      if (!Object.prototype.hasOwnProperty.call(D, name)) {
        console.warn('QBI: unknown icon "' + name + '"');
        return '';
      }
      opts = opts || {};
      var cls = opts.cls ? 'qi ' + esc(opts.cls) : 'qi';
      var a11y = opts.label ? 'role="img" aria-label="' + esc(opts.label) + '"' : 'aria-hidden="true"';
      return '<svg class="' + cls + '" viewBox="0 0 24 24" ' + a11y + ' focusable="false">' + body(name) + '</svg>';
    }
  };
})();
