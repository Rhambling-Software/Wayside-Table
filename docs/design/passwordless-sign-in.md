# Signing in without a password

Design for #1148. **Agreed by the owner on 2026-12-27 (D421); nothing is built.** Written against
5.5.0. The screens are drawn in the prototype, page 1d.

Decided on 2026-10-12: no passwords, no Discord or Google sign-in. Emailed codes
and passkeys, built into the public app. Signing in through an identity provider
(OIDC) stays.

## In short

1. You type your email address and get an **8-digit code**. It signs you in or makes your account.
2. You can then add a **passkey** and use your device's own lock instead.
3. **Your email address is the way back in** if you lose the passkey.
4. A server uses **its identity provider, emailed codes, or both.** Existing servers don't change unless their operator turns codes on.

## 1. The code

| | |
|---|---|
| Length | 8 digits, shown as `4821 7730`. Pasting works with or without the space |
| Lasts | 10 minutes, 1 use, 5 tries |
| Works in | Only the browser that asked for it |
| Asking again | Cancels the code before it |
| Stored | As a keyed hash in Redis DB 0, never the code itself |

**A code, not a link.** Mail scanners open links, and on a phone a link often
opens in the wrong browser. A code also works when the email arrives on another
device.

**8 digits, not 6.** At 200 codes an hour with 5 tries each, an attacker would
guess one 6-digit code about every 6 weeks, and one 8-digit code about every 11
years.

**The answer never says whether an address has an account.** The page and its
timing are the same for both, until the person enters the right code.

### Limits

| Limit | Value |
|---|---|
| Codes to one address | 3 in 15 minutes, 10 a day |
| Codes requested from one network address | 20 an hour |
| Codes from the whole server | 200 an hour, set in Admin |

Over a limit, the page says when to try again. If Redis can't be reached, no code
is sent.

## 2. A new account

- After the right code, a new person gives their name. Only then does Wayside
  Table make the account.
- **Who may sign up** is today's rule. With `INVITE_CODE` set, it takes a
  campaign invite link. Without it, anyone can. A refusal is given only after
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
  An address used for less than 24 hours gets the email without the link, so
  nobody keeps one by moving the account to their own address and back.
- **Lost the passkey:** use a code.
- **Lost the email address:** sign in with a passkey, then change the address.
- **Lost both:** an administrator can set a new address on the account, after
  checking who they are. Wayside Table records it in the audit log, signs out
  every device, and emails the old address. Only the server's owner can do it for
  another administrator, or for someone who can still use the identity provider.

## 6. Staying signed in

- As today: 8 hours, in a cookie the page's scripts can't read.
- **Sign out everywhere** in Profile → Signing in ends every session of the account.
- **Asked again.** These ask for a new code or passkey when the last one was more
  than 10 minutes ago: changing the address, adding or removing a passkey,
  deleting the account, and handing over a campaign or the server. So do an
  administrator's: setting someone's address, making or removing an
  administrator, deleting an account, and giving a campaign to someone else.
- **Someone who only uses an identity provider** isn't asked, as today, except
  before adding a first address or passkey: they sign in with the provider again.
- **It counts only in the browser that did it,** which gets a cookie of its own
  for 10 minutes. A copy of the session in another browser is still asked. A
  code or passkey asked for in time can be finished in the next 10 minutes.

## 7. What an operator sets

| Setting | What it does |
|---|---|
| `SIGN_IN` | `provider`, `email` or `both`. Unset: `provider` when the OIDC settings are filled in, otherwise `email` |
| `OIDC_*` | Needed only for `provider` and `both`. Today the server doesn't start without them |
| Admin → Email | Codes need working email. Whoever has the mail server can read them, so only the server's owner can change it, and is asked again |

**A new server can't send email yet.** Its log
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

- An independent security review before release.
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

## 11. What the owner decided (D421)

1. The email has a code only, no link.
2. Wayside Table never joins accounts because their addresses match.
3. An administrator can set a new address for someone who has lost both their
   email and their passkey.
4. The actions in section 6 need a code or passkey from the last 10 minutes.
5. The owner's own server doesn't change with 5.6.0. It adds codes and passkeys
   once its new web address is in use (#1802).
6. Someone who only uses an identity provider signs in there again before adding
   a first address or passkey (D422).
7. Making or removing an administrator, deleting someone's account, and giving
   someone's campaign to another person ask too (D422).
