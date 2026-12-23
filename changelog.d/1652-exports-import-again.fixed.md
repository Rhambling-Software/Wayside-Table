- **[webapp] A campaign's export can be imported again.** An import refused the
  file when two sessions had no title, or when two wiki pages had the same
  title, because their text files got the same name. Each now gets its own name,
  and exports made before this fix can be imported too. A long campaign's
  export could also be larger than an import reads. It no longer holds each
  transcript twice, and if it is still too large, the oldest versions of
  transcripts and summaries are left out and the README lists them. (#1652)
