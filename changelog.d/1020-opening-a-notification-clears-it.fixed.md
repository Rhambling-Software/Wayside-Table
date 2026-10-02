- **[webapp] Opening a notification from the bell now marks it read.** Following a
  row's link (a click, Enter, or a new tab) did not clear it in a browser,
  because the frame closed the panel before the row heard the click; the row
  now marks itself first. The tick beside a row still marks it without opening
  it (#1020).
