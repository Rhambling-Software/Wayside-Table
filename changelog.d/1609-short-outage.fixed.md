- **[webapp] A short speech server outage no longer loses speech (#1609).** While
  the server is busy or can't be reached, the transcription waits and tries
  again. If a few clips still can't be transcribed, the session's review says how
  much speech is missing. If more than a quarter is missing, the transcription
  fails so that you can process the recording again.
