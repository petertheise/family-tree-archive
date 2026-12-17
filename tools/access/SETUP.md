# Setting up phone-managed access

Goal: from any Claude session, including one started on a phone, say "give
jody@example.com access to the family tree" and have it done safely.

How it works: the sign-in allowlist moves from the Access policy into an
**Access Group**. Claude edits only that group, through the Cloudflare API, with
a token stored as a network secret on the Claude environment. Claude never sees
the token, and it never appears in this repository.

## Part 1: Cloudflare (about 15 minutes, any computer)

Do these in order. Steps 1 and 2 must both be finished before step 3, or you
lock everyone out.

1. **Create the group.** Zero Trust dashboard (one.dash.cloudflare.com) >
   Access > Access Groups (newer dashboards: Access controls > Access groups) >
   Add a group.
   - Name: `family-archive-users` (exactly; the tool looks it up by name)
   - Include > Selector **Emails**: add every address currently in the
     archive's policy, including your own.
   - Save.
2. **Check the group.** Open it and count the addresses against the current
   policy. They should match one for one.
3. **Point the policy at the group.** Access > Applications > the archive >
   Policies > the Allow policy > Include: replace the list of emails with
   Selector **Access groups** = `family-archive-users`. Save.
4. **Test it.** Open the archive in a private window and sign in. You should
   get your one-time code as before.
5. **Create the API token.** dash.cloudflare.com > My Profile > API Tokens >
   Create Token > Custom token.
   - Name: `claude-family-archive-access`
   - Permissions: **Account** / **Access: Organizations, Identity Providers,
     and Groups** / **Edit**. Nothing else.
   - Account Resources: Include / your account only.
   - Client IP filtering: leave empty (cloud sessions have no fixed IP).
   - TTL: optional; a one-year expiry is a sensible backstop.
   - Copy the token. Do **not** paste it into a chat.

## Part 2: Claude environment (2 minutes, phone is fine)

Start a Claude session on this repository and say "check whether I'm on the
archive allowlist." Claude will hit the missing credential and show a secure
form for `api.cloudflare.com`; paste the token there. It is stored on the
environment and injected by the network proxy, so later sessions have it too.

If Claude reports more than one Cloudflare account, it will ask which; then
add `CF_ACCOUNT_ID` as a (non-secret) environment variable on the environment.

## Part 3: The mini (when you are home)

An address on the allowlist gets through the gate but is not yet linked to a
person in the tree. Two options, pick one:

- **A. Auto-create on first sign-in (recommended).** The app reads the
  verified email from Cloudflare's `Cf-Access-Jwt-Assertion` header (validate
  the JWT against your team's certs, do not trust the plain
  `Cf-Access-Authenticated-User-Email` header alone), creates an unlinked
  identity row the first time it sees an address, and you link rows to people
  from an admin page. A phone add is then complete on its own.
- **B. Keep explicit invitations.** After a phone add, create the identity
  record on the mini (a local Claude Code session there can do it).

Option A makes a quiet assumption: being on the allowlist then *is* being a
user. Living-people visibility still depends on linking, so an unlinked
account should see what an anonymous visitor sees until you link it. Test
that case explicitly.

## Security notes

- The token can edit every Access group and identity provider on the account,
  not just this group. Cloudflare has no finer scope. If you run other Access
  apps on this account, weigh that, and revoke the token from API Tokens if a
  session ever behaves unexpectedly.
- Every change appears in Manage Account > Audit Log with the token's name.
- The tool refuses wildcards, domains, multiple addresses in one argument, and
  removing the last address.
