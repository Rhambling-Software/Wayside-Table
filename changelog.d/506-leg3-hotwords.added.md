- **[repo] The synthetic-session harness runs leg 3 in one command, and can
  send its vocabulary as `hotwords` as well as `initial_prompt` (#506).**
  `python -m evals.synthetic_session summary-leg` goes audio, ASR, merged
  transcript, LLM summary, scores through the same summarisation and scoring
  code leg 2 uses, and reports leg 3 beside leg 2 (`--baseline`); `--provider
  stub` runs it offline. `asr-leg` and `summary-leg` take
  `--vocabulary-mechanism {initial_prompt,hotwords,both}`, which sets the
  product's own `QB_ASR_VOCABULARY_STYLE` switch for the run without touching
  the provider code. The README records the measured matrix.
