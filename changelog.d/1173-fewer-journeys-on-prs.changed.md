- **[repo] A pull request runs only the end-to-end journeys it can break.** None
  when it touches only the bot, docs, tests or tools; all three projects when
  it touches the journeys, their stack or a release branch; otherwise `desktop`
  alone. A push to `main` still runs all three (#1173).
