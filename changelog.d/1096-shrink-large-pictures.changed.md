- **[webapp] A JPEG too large for the server is made smaller on the way in,
  not refused (#1096).** A page's picture or an image attachment over the
  picture bound (4080×3072, about 12.5 million pixels) used to be refused,
  which is what a phone's 24 or 48 MP photograph is. A JPEG over the bound is
  now decoded at a half, a quarter or an eighth of its size, whichever is the
  largest that is within the bound, and stored at that: 5712×4284 comes out
  as 2856×2142, and 8064×6048 as 4032×3024. The decoder does it while it
  reads the file, so the picture is never held at full size and costs the
  backend what the smaller picture costs (measured: the worst file taken,
  a 48 MP JPEG of noise tagged to be turned, +62 MB against +66 MB for the
  worst picture already taken whole). It is turned upright after it is made
  smaller, its metadata is removed before it is opened, it is never made
  larger, and a picture within the bound is stored byte for byte as before.
  An import does the same: such a picture is restored made smaller and is no
  longer left out and listed. Each kind of JPEG has a ceiling, read from the
  header before anything is decoded: 108 million pixels for a baseline JPEG;
  8.95 million for a progressive one (6.96 million if it is also CMYK),
  because the decoder holds all of a progressive picture's coefficients
  whatever size it is asked for. Past the ceiling it is refused as before,
  in a sentence that says its size and the largest taken. A PNG or a WebP
  over the bound is still refused (the image library cannot decode one
  smaller), and the sentence now says a JPEG of the same picture may be
  larger. A map is not made smaller. The 8 MB cap on the file still comes
  first. No migration; `BOT_CONTRACT_VERSION` unchanged.
