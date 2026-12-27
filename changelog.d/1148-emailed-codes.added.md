- **[webapp] Sign in with a code by email.** A server no longer needs an identity
  provider: Wayside Table can email people a code instead, or offer both.
  `SIGN_IN` in `.env` chooses, and a server that has a provider changes nothing
  until you set it. Codes need a mail server (Admin → Email). See "Signing in" in
  `docs/INTEGRATIONS.md`. (#1148)
