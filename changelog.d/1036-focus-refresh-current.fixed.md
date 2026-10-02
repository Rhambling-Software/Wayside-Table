- **[webapp] Coming back to a discussion just as it finishes loading now
  refreshes it.** A thread, a list of threads and a Talk tab's count read
  again when the window regains focus. A focus arriving in the instant the
  page finished loading was dropped, because the page had not yet been told it
  was loaded; the next one worked. It also made one test fail now and then on a
  busy build machine (#1036).
