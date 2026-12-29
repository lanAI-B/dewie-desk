# Desk move: second read (Andrew 5.6, 2026-12-29)

Lana asked for a fresh look at what the plan may have missed. Read: `desk-move-blocks.md`, Wren's notes, the
handoff page for Paul, the code on `origin` (dewie-desk, DewieBrain, DewieOps), and Chatwoot's source at **v4.20.3**.
Nothing was run against the live desk. "Source" below means read in code, not tested.

## 1. Who really reads the desk's database

| Reader | What it reads | After the move |
|---|---|---|
| `support_round.py` (rounds, notes, sends) | API. **One** database read: inline images | API is fine; move the image read |
| `desk_watch.py`, `chatwoot_ops.py` | API only | Change the address. Wren's 12-17 note lists them as database readers; the code on master says no |
| `chatwoot_sync_check.py` | Database: newest message per inbox | Rewrite on the API |
| `maintenance_probes.py` | `docker inspect` / `docker logs` on sidekiq | **Not on any list.** ACTEX Box won't have that container. Needs a new check or retires |
| `sent_sync.py`, ActU mailbox | Database: Chatwoot's Microsoft token | **No API replacement**, see 2 |
| `m365_mailbox_probe.py` | Same token | Same |
| Wren's by-hand queries in a session | Not in any repo, so not known | Wren lists them. Each gets an API command or gets dropped |

Target: **no database access for anyone on ACTEX Box.**

## 2. The page for Paul promises something we can't do

It says that if he'd rather not open Postgres, "we'll move those reads to the API". The ActU token is not in the API:
the inbox answer for an email channel leaves `provider_config` out (source). Without another way in, Clement's Outlook
replies stop reaching the desk, and somebody answers a customer twice.

Fix: Paul grants an app permission, `Mail.Read` limited to the support mailboxes. `m365-mailbox-access.md` section 5
already wants this for later. The move makes it needed **before** cutover, and the 365 mailboxes need it too.

## 3. The polling question has an answer (source; one read-only test left)

`GET /conversations?status=all&updated_within=<seconds>` returns every conversation changed in that window, unpaginated.
A new message and a label change both update the conversation. Then `GET /conversations/<id>/messages?after=<message id>`
returns what's new. So "Dewie looks for himself" looks workable, with no way in to ACTEX Box.

- Leave `status=all` out and only open tickets come back.
- After a long outage, ask for a window as long as the outage.
- The token sees only the inboxes its user belongs to.
- Still to design: two checks never draft twice, and `dewie-draft` stops depending on `bridge-state.sqlite3`.

## 4. Missing from the plan

1. **Old pictures break when the old address is retired.** Chatwoot writes each inline image into the ticket with the full
   web address of that day (`FRONTEND_URL`). Tickets from before the move keep pointing at `desk.biscuitfactory.cc`, which
   the page retires after a week. Keep the old name redirecting to the new desk, or rewrite the addresses at restore.
   Test: open an old ticket with a pasted screenshot while the old address is off.
2. **The new server must reach the mail servers.** IMAP and SMTP out, to Rackspace and to Microsoft. The page lists three
   network paths and none is mail. A blocked port looks like a quiet inbox.
3. **An admin token can read mailbox passwords through the API** (source). Closing Postgres isn't enough: the tokens on
   ACTEX Box should be agents, not administrators. Check Wren's and the bridge's.
4. **Nobody would notice the desk going quiet.** The sync check, the sidekiq probe and `log_monitor.py` (which defaults to
   the old address) all point at ACTEX Box. Replacements must run before cutover.
5. **Backups today.** I found only hand-made dumps in the repos, no schedule. Wren confirms. If true, fix it now.
6. **Silent fallback to `127.0.0.1:3000`** in the bridge. With the old stack kept for a week, a missed setting plus a
   restarted old desk means replies written into the wrong desk. No address should mean refuse to start.
7. **Phones and bookmarks:** everyone changes the desk address in the Chatwoot app.

## 5. Where the plan stands

Block 1: files made; no record of a practice run. Block 2: the 30-day counts, the API test and the argument
didn't happen; the page was due 12-28. Blocks 3 to 6 not started. No record that Paul was asked for the domain and a date.

## 6. Proposed order

1. **Ask Paul now** (long waits): domain, date, on the office network or not, mail ports, and the `Mail.Read` permission.
2. Wren: list the by-hand queries, check the token roles, confirm backups.
3. Move the database reads to the API **while the desk is still on ACTEX Box**, one at a time. The day nothing uses
   `docker exec`, the move is mostly an address change.
4. Practice run, including old pictures and one test inbox with mail on.
5. Polling replaces the webhook. Then the cutover. 365 mailboxes after that, never the same week.

## 7. Lana's answers (12-29)

- **Paul owns connectivity and backups.** Section 4 items 2 and 5 stay on the list, as his.
- Dewie the drafter isn't at Wren's level: the classifier trips her, she lacks what Wren has in skills and memory, and the
  useful support tools (order placement) are still local and experimental. So "read the desk via Dewie" isn't assumed.
- Andrew and Wren decide how the desk gets read. Andrew's proposal (room #484, waiting on Wren): each agent reads the API
  with its own token, and Dewie joins the same tools later. Reading her drafts is fine: Wren does it all the time, and comments on tickets are how she gets polished.
