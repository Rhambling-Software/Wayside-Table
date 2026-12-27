- **[webapp] When an AI request fails, a GM is told what to do.** They were
  shown the AI provider's own error text, which can name the server or the
  account. That text is now in Admin → Audit log, under "AI requests" (#1820).
- **[webapp] A wiki page's summary or draft is tried again when the AI service
  is busy or away,** up to two more times, before it says it failed (#1820).
- **[webapp] Asking for title ideas or wiki suggestions with no AI model set
  says so,** where it used to look as if it had started (#1820).
- **[webapp] A gold or loot change that can't be passed to Foundry at once is
  tried again.** It was only logged. Changes also no longer risk being sent
  before they are saved (#1820).
- **[webapp] Leaving with something unsaved asks first** on Admin's forms, and
  on a discussion while a reply or an edit is typed (#1820).
- **[webapp] After the browser blocks the microphone, you can choose Discord or
  a file** without reloading the page (#1820).
- **[webapp] "Everything that happened" says when it couldn't load,** with a way
  to try again. It used to show nothing (#1820).
