- **[webapp] Signing in checks more of what the identity provider sends.** The
  ID token is now required, has to belong to the sign-in that asked for it, and
  names the person. A provider that is down, or that sends someone back without
  signing them in, gets a plain message instead of an error page, and new
  signing keys are picked up at once. (#1631)
