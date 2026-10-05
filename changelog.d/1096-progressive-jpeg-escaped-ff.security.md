- **[webapp] A progressive JPEG can no longer pass as a baseline one (#1096).**
  The check that counts a progressive JPEG twice (#1078) walked the file's
  markers and stopped at an escaped `FF 00` between segments, which the image
  library and the JPEG decoder both step over. Two such bytes after the start
  of a 12.5 million pixel progressive JPEG had it counted as a baseline one
  with no scans, and decoding it took the backend +124 MB, twice what the
  bound allows. The walk now steps over them too, and reads the same stripped
  bytes the decoder is given.
