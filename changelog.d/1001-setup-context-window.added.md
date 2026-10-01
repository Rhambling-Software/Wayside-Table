- **[webapp] Setup's AI step asks for the model's context window.** It is
  the same field as Admin → AI models ("How much it can read at once"), saved
  through the same setting, so a server set up through the wizard no longer
  falls back to 32,768 tokens without anyone having been asked (#1001).
