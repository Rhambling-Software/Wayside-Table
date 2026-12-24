- **[webapp] A worker that stops in the middle of an AI job no longer blocks
  the queue.** Opening the queue page in Admin could leave the lost job first
  in line for good, so no summary or transcription ran after it. (#1688)
- **[webapp] A long transcription keeps its place in the queue**, so a second
  job no longer starts on the same GPU beside it. (#1688)
