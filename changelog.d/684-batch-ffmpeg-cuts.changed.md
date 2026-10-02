- **[webapp] Cutting a recording into speech spans no longer starts ffmpeg
  once per span (#684).** With silence trimming on — and always on a managed
  provider with a per-request size limit — every speaker's track is cut into
  its speech spans before transcription, and each span was its own ffmpeg
  process: around 1,300 of them for a three-hour, five-speaker session, most
  of whose time was process start-up. The spans of a track are now cut
  twenty-five to a process. The files are byte for byte what they were, so
  transcripts, timestamps and the counts on a summarisation run are unchanged;
  on the 30-minute test scene the cutting went from 208 processes and about 17
  seconds to 11 and about 2. If a batch fails, its spans are cut one at a time
  exactly as before and the worker log says so once
  (`… in one ffmpeg run failed … cutting them one at a time instead`). ffmpeg
  briefly uses a little more memory for a batch than for a single cut —
  roughly 65 to 80 MB against 56 MB; the batch size was chosen to keep that
  small in a worker limited to 1 GB. Nothing to configure.
- **[repo] The synthetic-session guard tests take about half as long (#684).**
  Besides the batched cuts above, the guards no longer re-run `silencedetect`
  over a track ffmpeg has already scanned unchanged (test-only; a rewritten or
  copied track is always scanned again), and a new guard compares the batched
  cuts of the scene's tracks with single cuts, byte for byte, in the CI job
  that is not allowed to skip.
