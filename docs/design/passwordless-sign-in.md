# Signing in without a password

Design for #1148. **For the owner to agree; nothing is built.** Written against
5.5.0. The screens are drawn in the prototype, page 1d.

Decided on 2026-10-12: no passwords, no Discord or Google sign-in. Emailed codes
and passkeys, built into the public app. Signing in through an identity provider
(OIDC) stays.

## In short

1. You type your email address and get an **8-digit code**. The code signs you in, or makes your account.
2. After that you can add a **passkey** and sign in with your phone's or computer's own lock.
3. Lost the passkey? The emailed code still works. **Your email address is the way back in.**
4. A server uses **its identity provider, emailed codes, or both.** Existing servers don't change unless their operator turns codes on.

## 1. The code

| | |
|---|---|
| Length | 8 digits, shown as `4821 7730`. Pasting works with or without the space |
| Lasts | 10 minutes, one use, 5 tries |
| Works in | Only the browser that asked for it |
| Asking again | Cancels the code before it |
| Stored | As a keyed hash in Redis DB 0, never the code itself |

**A code, not a link.** Mail scanners open links, and on a phone a link often
opens in the mail app's own browser, where the person isn't signing in. A code
works when the email arrives on another device.

**8 digits, not 6.** Somebody can ask for codes for many addresses and guess at
each. At 200 codes an hour with 5 tries each, 6 digits would let about one guess
through every 6 weeks. With 8 digits it's about one in 11 years.

**The answer never says whether an address has an account.** The page and its
timing are the same for both. Only somebody who has typed the code from the
email learns that.

### Limits

| Limit | Value |
|---|---|
| Codes to one address | 3 in 15 minutes, 10 a day |
| Codes asked for from one source | 20 an hour |
| Codes from the whole server | 200 an hour, set in Admin |

Over a limit, the page says when to try again. If Redis can't be reached, no code
is sent.

## 2. A new account

- After the right code, somebody new gives their name, and the account is made.
  It isn't made before that, so an unfinished sign-up leaves nothing behind.
- **Who may sign up** is today's rule. With `INVITE_CODE` set, it takes a
  campaign invite link. Without one, anybody can. A refusal is given only after
  the code is right.
- The add-on is asked (`account.create`, #1143) before the account is made.
- The first account on a new server becomes its owner, as today.

## 3. Passkeys

- Offered once after signing in with a code, and always in Profile → Signing in.
- Several for each account, each with a name, when it was added and when it was
  last used. Any of them can be removed.
- The sign-in page has **Use a passkey**, and browsers that can will offer it in
  the address box.
- Made and checked by the maintained `webauthn` library. The server stores the
  public key and nothing secret.
- The device must check that it's you (fingerprint, face or PIN).
- **A passkey belongs to one web address.** If a server's address changes, its
  passkeys stop working and people use a code. So on production, passkeys stay
  off until the new address is in use (#1802).

## 4. One person, two ways in

An account can have a confirmed sign-in address, an identity provider's account,
or both.

- **Two accounts are never joined because the addresses match.** An identity
  provider may let people type any address. If a code is right and an account
  here already shows that address from the provider, the page says so and asks
  them to sign in that way first.
- Signed in, they add the address in Profile → Signing in. Both then open the
  same account.

## 5. Changing the address, and getting back in

- **Changing it** sends a code to the new address. The old address gets an email
  saying so, with a link that restores it for 7 days and signs out every device.
- **Lost the passkey:** use a code.
- **Lost the email address:** sign in with a passkey, then change the address.
- **Lost both:** an administrator can set a new address on the account, after
  checking who they are. The audit log records it, every device is signed out,
  and the old address is told.

## 6. Staying signed in

- As today: 8 hours, in a cookie the page's scripts can't read.
- **Sign out everywhere** in Profile → Signing in ends every session of the account.
- **Asked again.** These ask for a new code or passkey when the last one was more
  than 10 minutes ago: changing the address, adding or removing a passkey,
  deleting the account, and handing on a campaign or the server. Somebody who
  only uses an identity provider isn't asked, as today.

## 7. What an operator sets

| Setting | What it does |
|---|---|
| `SIGN_IN` | `provider`, `email` or `both`. Unset: `provider` when the OIDC settings are filled in, otherwise `email` |
| `OIDC_*` | Needed only for `provider` and `both`. Today the server doesn't start without them |
| Admin → Email | Codes need working email |

**A new server has no email set up yet, so nobody could get a code.** Its log
shows a one-time code for the first account. If email breaks later,
`python -m app.cli sign_in_code --email you@example.com` prints one for an
existing account. Both need access to the server itself.

## 8. What is stored

- `users.oidc_sub` and `oidc_issuer` can be empty. An account must have a
  provider or a confirmed address.
- `users.sign_in_email`, unique without regard to capitals, and
  `sign_in_email_confirmed_at`. This is separate from `users.email`, which a
  provider fills in and nobody has confirmed.
- `user_passkeys`: the credential id, public key, counter, name, when it was
  added and last used.
- Each session records when the person last proved who they are, and a number
  for the account that "Sign out everywhere" raises.

## 9. How it is checked

- An independent security review before release. It is the app's front door.
- Tests for each line of the tables above, and for the same answer with and
  without an account.
- Journeys: sign up, sign in, a passkey with the browser's virtual device,
  changing the address and undoing it, by keyboard and on a phone.
- A screen reader and a real phone, with #367.

## 10. Order of building

1. The address and codes, new accounts, limits, and the sign-in settings.
2. Profile → Signing in: the address, sign out everywhere, asking again, and the
   administrator's change.
3. Passkeys.

Each is its own pull request into `develop/5.6`.

## 11. For the owner

1. **A code only, with no link as well?** Recommended: a code only.
2. **Matching addresses are never joined automatically?** Recommended: yes, the
   person joins them while signed in.
3. **May an administrator set a new address for somebody who has lost both?**
   Recommended: yes. Otherwise they lose the account.
4. **Asking again before the actions in section 6?** Recommended: yes, after 10
   minutes.
5. **Your own server:** the identity provider only, or both? Recommended: no
   change with 5.6.0, then both once the new address is in use.
