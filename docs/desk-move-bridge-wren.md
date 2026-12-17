# Block 2, Wren's notes: the bridge as it runs today

Companion to `desk-move-blocks.md` (block 2). Andrew's doc is the plan. These are my findings, read off
the live ACTEX Box on 12-17. No building, and no customer details. Each day's section is added below
the last.

## Thu 12-17: findings, and corrections to the list of pieces

### Checked on 4.20.3: the doorbell rings once

- Our hook is an **account webhook** (id 1, events: conversation_created, message_created,
  conversation_updated, message_updated) pointing at the bridge's `/chatwoot/webhook`.
- `WebhookJob` → `Webhooks::Trigger.execute`: a failed POST is logged ("Invalid webhook URL") and
  dropped. **No retry**, the same as Andrew read in 4.16.1.
- The only retry in 4.20.3 is for **agent-bot** webhooks (`AgentBots::WebhookJob`: 3 tries, 3 s apart,
  on 429/500 only). It's seconds, not hours, so it wouldn't cover a box that's off.
- There is an agent bot called "Dewie" (id 2), **attached to no inbox**. It's left over from an old
  setup and does nothing. Don't migrate it as if it mattered.

### How it runs

- **One app, two processes:** `bridge/main.py` (FastAPI) runs twice.
  - **8624:** the webhook. Scheduled task `DewieBrain-DeskBridge`, elevated.
  - **8625:** outbound, for DewieOps' automated mail (`/internal/chatwoot/outbound-message`,
    `/internal/chatwoot/resolve-conversation`).
  - **Both listen on 0.0.0.0, not 127.0.0.1.** `/internal/*` is reachable from the office network
    on both ports, behind `BRIDGE_OUTBOUND_TOKEN`. Worth fixing whatever we decide: bind 127.0.0.1
    plus the one interface that needs it.
- **Chatwoot's address:** `CHATWOOT_BASE_URL` → `CHATWOOT_API_URL` → falls back to
  `http://127.0.0.1:3000`. Silently using that fallback after the move would look like "the desk is down".

### Pieces missing from the table

| Piece | What it is | Why it matters for the move |
|---|---|---|
| **The bridge's own memory** (`state.py`, `data/bridge-state.sqlite3`) | SQLite file. Inbound messages seen, thread keys, conversation links (rethread), message claims, and the **outbound ledger** (`outbound_message`/`outbound_attempt`), which stops Dewie's automated mail from sending twice | `no_recorded_inbound` comes from here. A `dewie-draft` label asks *this file* for the latest inbound, not Chatwoot. The file only knows what the webhook delivered, so a missed webhook means a ticket that can't be drafted. Polling or not, Chatwoot's own message list could answer that question. The outbound ledger has to stay with whatever sends Dewie's mail |
| **Reply → conv_memory** (`conv_memory_sync.py`, `BRIDGE_CONV_MEMORY_ENABLED`) | Every reply sent from the desk is copied into DewieOps `conv_memory` (Cloud SQL) | **This is what analytics reads** (below). It rides on the `message_created` webhook, so a missed webhook is a reply the analyst never sees |
| `shadow.py`, `spam_dryrun.py` | Offline tools, not running pieces | Nothing to move |

### Where analytics lives today: two lanes, and only one touches the bridge

1. **The daily analyst:** `DewieBrain/analyst/` (Windows task `DewieBrain-Analyst`, weekdays 18:00).
   It reads `conv_memory` in Cloud SQL, which Dewie's own turns and the bridge's reply copy fill.
   **Depends on the bridge.**
2. **The year-end support report** (`DewieBrain/scripts/feedback_analysis/`, design in
   `DewieBrain/docs/support-analytics-design.md`). It reads `GoblinMail/archive/analysis.sqlite`, an
   IMAP download of the mailboxes kept on ACTEX Box. **It never touches the desk or the bridge.** It
   depends on IMAP access, which makes it block 4 (365), not block 2.

Both stay in house (Lana, 12-17). Neither moves to Paul's server.

### Not the bridge, despite the name

- **"Desk API" on 8630** (`DewieBrain/dewie_brain/api/desk.py`, task `DewieBrain-DeskApi`) is the
  tasks and inventory board (`/api/tasks`, `/api/inventory`). It doesn't talk to Chatwoot. It stays,
  and isn't part of the move. (#100035's description says it "sends customer mail", which is stale.)
- **My own desk readers** (`support_round.py`, the desk_watch Monitor, `chatwoot_ops.py`,
  `chatwoot_sync_check.py`, my delivery checks) read Chatwoot's Postgres through
  `docker exec dewie-desk-postgres-1`. **All of them break at the move**, whatever the bridge
  becomes. That's block 3's question, already parked.

### From the task and wish review (12-16): what touches the bridge

Nothing here has to be built before the move. This is what the review should know exists:

| Item | Piece | State |
|---|---|---|
| `feature/spam-learn-correspondents` | spam | Done; waiting on the merge plus the elevated 8624 restart. The one thing to finish first |
| #100130 order capture re-captures orders already placed (a draft request on an order email makes a duplicate packet) | order capture | Open, P2. Evidence that capture fires on the wrong trigger |
| #100090 + `feature/100090-note-orders-line` (order number on Dewie's note) | drafts | Approval expired. Hold |
| `feature/drafter-sees-attachments` + #100128 (inline images) | drafts / attachments | Hold |
| Wish #25 (voicemail transcription) | attachments | After January |
| #100068 (same email in both inboxes → two tickets) | Message-ID dedup | After January. dewie-desk owns dedup |
| #100054 (Amazon seller notices auto-resolved as system mail) | spam autoresolve | After January. A classifier rule |
| #100122 (nothing checks the desk tunnel end to end) | tunnel | Moot after the move. The new desk needs its own liveness check: block 5, "who owns what" |
| #100082 (retire email_dewie and DewieBrain's drafter copy) | the drafter | Independent. The bridge already runs DewieOps' drafter |
| #100069 / #100088 (desk review → feedback to Dewie) | drafts | Ideas, not work |

### For Friday's numbers

- The bridge's own counters (`_metrics`) live in memory and **reset at every restart**. They can't
  give 30 days. Friday's numbers will come from the bridge logs and the SQLite tables (dates and
  counts only), cross-checked against Chatwoot's own records where they exist.

### Added 12-17 afternoon: order capture, from the live desk (Lana: "Dewie thinks everything is an order")

- **What happened:** two `dewie-draft` requests today (#4512, an extension price question; #4467, "I want
  to buy this book" from the site chat) were classed ORDER. Capture took them, and **when capture
  takes a message, the reply draft is suppressed by design** (`main.py`: capture runs before the
  drafter; `order_capture.py`: "the runner suppresses the reply draft"). So Lana got "no reply was
  drafted" instead of a reply.
- **It isn't new:** `order_packets` holds 9 captures since 10-15: 3 NEW, 4 EXTENSION, 2 PG. **None was
  ever exported or used to place an order** (7 still `pending`, 2 `superseded`). Every one of them
  cost a draft.
- **It can't find the prior order on its own:** the prior order comes only from a number written in
  the email. It never looks the customer up by email (`get_orders_by_email` exists). #4512's order,
  ACT 1275516, has the customer's exact email, and capture still wrote "prior order unknown, store
  unknown".
- **My view for the review:** capture as built doesn't earn its place. Either retire it, or make it
  run **alongside** the draft, never instead of it, and only for a concrete order (items plus
  payment, PO or address), not for an intent or a price question. #100130 is the same flaw from the
  other side.
- **Short term:** `BRIDGE_ORDER_CAPTURE=false` in the bridge `.env`. It takes effect on the next 8624
  restart, which is already owed for the spam learner. Lana's go.
