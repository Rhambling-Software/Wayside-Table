- **[webapp] A handout that can't be posted to Discord isn't shown either.**
  Wayside Table could say a handout failed after players had already been shown
  it. It now checks for a Discord channel first, takes the handout back if
  Discord can't be reached, and says so. The "post to Discord" choice appears
  only when the campaign has a channel. (#1700)
- **[webapp] A handout can only show a file from its own page.** (#1699)
