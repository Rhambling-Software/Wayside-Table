- **[repo] A release tag is checked before anything is published.** The tag
  must be the version in the code, CI must have passed on that exact commit, and
  a final release must have its changelog section. `:latest` moves only to the
  newest final release, so a patch to an older version no longer takes it back.
  (#1674)
- **[repo] CI no longer skips what a failed or cancelled run left untested.** A
  push is compared with the last push run that passed on its branch. A backend
  change to the text the frontend tests read now runs those tests too. (#1674)
- **[repo] The dependency audit stops when it can't read its results**, instead
  of passing. (#1674)
- **[repo] The Foundry module's tests run in CI again.** The step passed without
  finding a single test; it now fails when it runs none. (#1674)
- **[repo] The Playwright image and package can't drift apart.** The image is
  named once, and the version check compares the two. (#1674)
