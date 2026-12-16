# Moving the desk to Paul's server, one block a day

Lana + Andrew, started 2026-12-16. Wren's handoff page for Paul is the source; this goes through it
one part at a time. Paul has not seen the page. He gets it after block 6, with everything below
folded in. If a day gets eaten, the dates slide and the order stays.

| Block | Day | The one question it answers |
|---|---|---|
| 1 | Wed 12-16 | How does the plain desk move, with its data and keys? |
| 2 | Thu 12-17 | How do the bridges (8624, 8625) keep working from the office box? |
| 3 | Fri 12-18 | What do Wren and Dewie need to reach the desk? |
| 4 | Mon 12-21 | Which mailboxes move when, and what does 365 change? |
| 5 | Tue 12-22 | Cutover day: practice, window, tests, way back, who owns what |
| 6 | Wed 12-23 | Rewrite Paul's page. Lana reads it, then it goes to him |

The cutover itself: January, on Paul's date.

**Ask Paul early (block 2 depends on it):** is the server on the office network with ACTEX Box or
off-site, and what will the domain be?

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
calling **in** to the bridge is the other direction, and is block 2's question, along with whether the
drafter moves with the bridge (Lana decides).

### Block 1 is done when

- [ ] Wren confirms the production `.env` names against the split above (names only, no values).
- [ ] Ticket and message counts match, old and new.
- [ ] An old ticket opens with its picture and its PDF.
- [ ] Lana logs in with her usual password.
- [ ] We've run it once ourselves, before asking Paul to.

## Parked for later blocks

- 2: webhook route to 192.168.50.7:8624; hard-coded `127.0.0.1:3000` in `scripts/support_round.py`.
- 3: read-only Postgres would expose mailbox logins. Give Wren a narrow view or use the API. Readers
  today: `sent_sync.py`, `m365_mailbox_probe.py`, `support_round.py`, `chatwoot_sync_check.py`.
- 4: the new redirect address in the Azure app before re-authorizing Actuarial University. 365 ends
  password logins for the other mailboxes.
- 5: a second practice with one test inbox switched on. Going back is clean only for the first hour or
  two. Paul owns server, updates, backups; he tells us before he updates Chatwoot.
