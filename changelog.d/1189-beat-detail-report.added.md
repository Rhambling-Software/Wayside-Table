- **[repo] The eval harness reports how specific the session events are** (#1189).
  `python -m evals --detail` adds words per verified event and the names in
  them, sorted by whether the model could have read them in the cited lines,
  elsewhere in the transcript, or nowhere (invented). A report only: no CI
  threshold reads it. Nothing about how sessions are summarised changes.
