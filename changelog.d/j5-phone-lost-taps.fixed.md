- **[webapp] A tap on a phone no longer goes missing while the page is still
  scrolling.** The page's scroller had `scroll-behavior: smooth`, which
  animated every scroll — the browser's own scroll to whatever took focus, a
  restored position, the scroll to a button about to be pressed — and a tap's
  click, which a phone sends a moment after the finger lifts, landed on
  whatever had slid under it by then. It was J5's intermittent phone-only
  failure (Strike, Reword and "Accurate" not taking). Scrolls are now
  immediate; a jump you ask for (a Contents entry, an event's "at 1:09:12")
  still glides, unless your system asks for reduced motion.
