- **[webapp] A thread marks the posts that were unread when you opened it.**
  Each carries a dot and the word "New" (not colour alone), with a "New since
  you were last here" line above the first; they stay marked for the visit
  and are read on the next. The thread's read answer gains `is_new` on each
  post and `read_through` on the thread, both additive (#1020).
