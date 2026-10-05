- **[webapp] Three ways round the picture checks are closed (#1096).** All
  three were open to anyone who could upload a picture, and all came from a
  walk over a JPEG's markers that stopped where the image library reads on.
  **The metadata strip of #1087 could be switched off with four bytes.** It
  stopped at an end-of-image marker before the picture data, or at a segment
  whose length said 0 or 1, and handed the file back as it came; the image
  library steps past both, so the EXIF and MPF data behind them reached it
  whole. With `FF D8 FF D9` in front, the 66 kB file from #1087 that makes
  opening a picture cost 1.6 GB did so again, before the pixel check and
  outside the one-picture lock. The strip now ends at the picture data or
  refuses the file: it steps through the header exactly as the image library
  does and refuses anything no decodable JPEG has there. **A progressive
  JPEG could pass as a baseline one.** The check that counts a progressive
  JPEG twice and caps its scans (#1078) stopped at an escaped `FF 00` between
  segments, and at an end-of-image marker before the picture data. Either in
  front of a 12.5 million pixel progressive JPEG had it counted as a baseline
  one with no scans, and decoding it took the backend +124 MB, twice what the
  bound allows. That walk now takes its steps from the same function as the
  strip and reads the stripped bytes the decoder is given. **The GIF strip
  stopped the same way** at a byte that is no block; an earlier check refused
  such a file first, and the strip now refuses it itself. A PNG cut short in
  a text, profile or EXIF chunk now has that chunk dropped rather than handed
  on.
- **[webapp] A progressive CMYK JPEG counts three times, not twice (#1096).**
  Held whole at the old bound (6.27 million pixels) it took +71 MB, more than
  any other picture taken. It is now stored whole up to 4.18 million pixels
  (+48 MB) and at half size up to 6.96 million. A few print-origin files that
  were stored whole are now stored at half size.
