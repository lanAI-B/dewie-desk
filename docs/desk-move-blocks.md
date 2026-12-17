# Moving the desk to Paul's server, one block a day

Lana + Andrew, started 2026-12-16. Wren's handoff page for Paul is the source; this goes through it
one part at a time. Paul has not seen the page. He gets it after block 6, with everything below
folded in. If a day gets eaten, the dates slide and the order stays.

| Block | When | The one question it answers |
|---|---|---|
| 1 | Wed 12-16, practice run still to do | How does the plain desk move, with its data and keys? |
| 2 | Thu 12-17 to Wed 12-23 | What is the bridge, really, and what should it become? |
| 3 | After Christmas | What do Wren and Dewie need to reach the desk? |
| 4 | After Christmas | Which mailboxes move when, and what does 365 change? |
| 5 | After Christmas | Cutover day: practice, window, tests, way back, who owns what |
| 6 | Early January | Rewrite Paul's page. Lana reads it, then it goes to him |

The cutover itself: January, on Paul's date.

**Ask Paul early:** what will the domain be, and when does he want to start? He's moving mailboxes to 365
now, so he should know a plan is coming.

**Until then, dev is dammed.** Finish: the QA pass on `qa/current`, the spam learner, the day-close
review. New work only if it serves this move.

Corrections from Lana, 12-16:
- Wren is an **agent**, not a bot. Dewie is the bot.
- Access is for Wren. We are not responsible for the team's own Claude accounts, so the MCP section
  comes off Paul's page.

## Block 1: the plain desk and its data

Nothing of ours in this block: no bridge, no Dewie. When it's done, the same Chatwoot runs on the new
server with every old ticket in it.

### Four things travel

| What | Why |
|---|---|
| The version, `v4.20.3` exactly | Upgrade later, never during the move |
| The database | Tickets, contacts, labels, users, agent API tokens, the webhook and its secret, inbox settings **and inbox logins** |
| The `storage_data` volume | Every attachment and picture |
| The desk's half of `.env` | The keys below |

Redis starts empty. Let its queue drain first (step 2), because unsent replies wait there.

### The keys: some are in the database, some are not

Read from Chatwoot's code and Frankie's test copy (v4.16.1) on 12-16. Wren confirms on production.

- **In the database, so they travel by themselves:** agent API tokens, webhook secret, mailbox
  logins, the Microsoft tokens for the Actuarial University inbox.
- **Only in `.env`, copied unchanged, never regenerated:** `SECRET_KEY_BASE`, `AZURE_CLIENT_ID`,
  `AZURE_SECRET`, and the three `ACTIVE_RECORD_ENCRYPTION_*` keys if production has them.
- **`SAFE_FETCH_ALLOW_PRIVATE_NETWORK`:** Chatwoot refuses to call private office addresses unless this
  is true. If it's missed, the desk looks fine and Dewie goes silent.
- **Mailbox logins are readable in the dump** unless the encryption keys are set. Treat the dump like
  a password: hand it over directly, delete the extra copies afterwards.

### Split the `.env`; don't hand over the whole file

Today one file holds the desk's settings and Dewie's.

- **To Paul:** `CHATWOOT_TAG`, `CHATWOOT_BIND_ADDRESS`, `CHATWOOT_HOST_PORT`, `FRONTEND_URL` (new
  domain), `RAILS_ENV`, `NODE_ENV`, `INSTALLATION_ENV`, `POSTGRES_*`, `REDIS_*`,
  `MAILER_SENDER_EMAIL`, `SMTP_*`, and the keys above.
- **Stays on ACTEX Box:** `BRIDGE_*`, `SENT_*`, `SPAM_*`, `DESK_*`, `CLOUDSQL_*`, `CHATWOOT_API_TOKEN`,
  `CHATWOOT_WEBHOOK_SECRET`, and the AI keys (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`).

### The steps (draft, not yet run)

1. New server: same `docker-compose.yml`, the desk `.env`, start **postgres only**.
2. Old desk: tell the team, stop `rails` so nobody replies, wait until sidekiq's queue is empty, stop
   `sidekiq`.
3. Dump inside the container, then copy it out. A PowerShell `>` would corrupt the file.

       docker exec dewie-desk-postgres-1 pg_dump -U postgres -Fc -f /tmp/desk.dump chatwoot
       docker cp dewie-desk-postgres-1:/tmp/desk.dump .
       docker run --rm -v dewie-desk_storage_data:/from -v "${PWD}:/to" alpine tar czf /to/storage.tgz -C /from .

4. New server: restore both.

       docker cp desk.dump <postgres container>:/tmp/desk.dump
       docker exec <postgres container> pg_restore -U postgres -d chatwoot --clean --if-exists --no-owner /tmp/desk.dump
       docker run --rm -v <storage volume>:/to -v "${PWD}:/from" alpine tar xzf /from/storage.tgz -C /to

5. Start `rails`, look around, then start `sidekiq`.

Mail that arrives during the pause isn't lost: Chatwoot asks each mailbox for everything since
yesterday and skips what it already has. Keep the pause well under a day.

### Practice copy: switch its mail off first

Before `sidekiq` ever starts on a copy, or it will read real mailboxes and can send real replies:

    update channel_email set imap_enabled = false, smtp_enabled = false;

Also switch off the copy's webhook. The real move restores a fresh dump over the practice one, with
an empty redis.

### The practice run on Frankie (Lana's yes, 12-16)

- It runs **beside** the desk already on Frankie, never over it. That one is Lana's own (her Gmail).
  New Docker project `desk-move-test`, own volumes, ports 3101 / 5436 / 6380, all on 127.0.0.1.
- Wren makes the dump and the storage file. They cross the local network directly: never through git,
  chat or the agent room.
- Before anything but postgres starts: mail off, webhook off.
- When block 1 is ticked, the project, its volumes and the copied files are deleted.

### Where the machines are (checked 12-16)

ACTEX Box (192.168.50.7) and Frankie (192.168.50.58) share one local network and one outside address.
So reading databases elsewhere keeps working for both: same address, same allow-list. Paul's server
calling **in** to the bridge is the other direction, and is block 2's question.

### Block 1 is done when

- [ ] Wren confirms the production `.env` names against the split above (names only, no values).
- [ ] Ticket and message counts match, old and new.
- [ ] An old ticket opens with its picture and its PDF.
- [ ] Lana logs in with her usual password.
- [ ] We've run it once ourselves, before asking Paul to.

### Wren's answers for block 1 (HB #377, #378)

- `SAFE_FETCH_ALLOW_PRIVATE_NETWORK` is set. The `ACTIVE_RECORD_ENCRYPTION_*` keys are **not**, so mailbox
  logins are readable in the dump.
- Production `.env` has no AI keys, `DESK_*` or `CLOUDSQL_*`. Also staying on ACTEX Box:
  `CHATWOOT_ACCOUNT_ID`, `CHATWOOT_API_URL`, `CHATWOOT_BASE_URL`, `DEWIE_BRAIN_PATH`.
- Practice files are ready on ACTEX Box. Count check: 4,293 conversations, 18,381 messages.
- Pause the bridges together with `rails`; their writes fail while the desk is down.

## Block 2: the bridge, one solid week (12-17 to 12-23)

Lana, 12-17: the bridge is essentially a band-aid, so give it a week and look at what it really is.
Andrew and Wren do the review together. **No building this week.** It ends with one page and one decision.

### Settled (Lana, 12-17)

- Dewie stays on ACTEX Box for now, and the drafter stays with him.
- **Spam learning and analytics stay in house.** A provider filter never fully replaces them.
- An MCP connector comes after the move, if at all. It lets an agent act in the desk; it doesn't tell
  Dewie that something new arrived.

### What the review has to answer

For each piece: what does it do, who would notice if it stopped, and where should it live?
The last column is Andrew's starting guess, there to be argued with.

| Piece | Code | Starting guess |
|---|---|---|
| Drafts (label) | `main.py`, `thread.py`, `attachments.py` | Dewie's. Stays |
| Order capture | `main.py` -> `dewie_brain.order_capture` | Dewie's. Stays |
| Spam learning | `spam.py` | Stays, in house |
| Analytics | Wren: where does this live today? | Stays, in house |
| Desk replies -> Sent folder | `sent_copy.py` | Goes when a mailbox is on 365. Test on ActU first |
| Outlook replies -> desk notes | `sent_sync.py` | Needed until everyone replies from the desk. 365 doesn't replace it: Chatwoot reads only the inbox, and ActU is on 365 and still needs it |
| Putting stray replies back on their ticket | `rethread.py` | Open: how often does it fire? |
| Dewie's automated mail (8625) | `outbound.py`, `conversations.py` | Stays. Could it call the desk directly? |

### The main question: doorbell, or look for himself?

**Today, the doorbell.** Chatwoot calls the bridge once per event and doesn't retry (read in v4.16.1; check on
4.20.3). Today both share a box, so both go off together and catch up together. After the move the desk
stays up while ACTEX Box is off, and whatever arrives then is lost to Dewie: no spam check, no order
capture, and a `dewie-draft` label added later answers `no_recorded_inbound`. That box was off for 33
hours on 12-12/13 and crashed on 12-14.

**Proposed, from Lana's "we have schedule": Dewie checks the desk himself** every minute or two. What's new
since last time? Which tickets have `dewie-draft`?

- Nothing is lost while the box is off.
- Paul's server never needs a way into ACTEX Box: no tunnel and no open port.
- Cost: drafts arrive a minute or two later.
- To prove: the desk's API can answer "what changed since X" cheaply, including labels and replies; and
  two checks at once never draft twice.

If checking doesn't hold up, the fallback is the doorbell through ACTEX Box's existing Cloudflare tunnel,
limited to `/webhook`, plus a catch-up on start. Never expose `/internal/*`: it can send mail to customers.

### The week

| Day | What | Who |
|---|---|---|
| Thu 12-17 | Wren's findings from reading the tasks; agree on the list of pieces | both |
| Fri 12-18 | Real numbers from the live bridge, last 30 days: how often does each piece fire, and fail? | Wren |
| Mon 12-21 | Can the desk's API do "what changed since X"? Try it on the practice copy, read-only | Andrew |
| Tue 12-22 | Each argues against the other's plan | both |
| Wed 12-23 | One page for Lana: keep, retire, rebuild; one decision | Andrew |

## Parked for later blocks

- 3: hard-coded `127.0.0.1:3000` in `scripts/support_round.py`.
- 3: read-only Postgres would expose mailbox logins. Give Wren a narrow view or use the API. Readers
  today: `sent_sync.py`, `m365_mailbox_probe.py`, `support_round.py`, `chatwoot_sync_check.py`.
- 4: the new redirect address in the Azure app before re-authorizing Actuarial University. 365 ends
  password logins for the other mailboxes.
- 5: a second practice with one test inbox switched on. Going back is clean only for the first hour or
  two. Paul owns server, updates, backups; he tells us before he updates Chatwoot.
