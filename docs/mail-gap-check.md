# Customer mail that never reaches the desk

**What happened:** ACTEX Box was off from Sat 12-12 12:31 to Sun 12-13 21:45 ET. A customer's reply from that Saturday
never reached the desk (ABS 1115503, desk #2449), and they waited 17 days. Two ACTEX customers lost mail the same way. Chatwoot 4.20.3 searches its mailboxes
`SINCE` yesterday, in UTC (`Imap::BaseFetchEmailService#since`). Older mail is never looked at again, with no error.
Wren found the cause.

Two other quiet ways to lose mail, read in the same code: a mailbox that needs a new sign-in is skipped, and a mail that
fails to import 3 times is skipped for 6 hours, so it can fall out of the window.

## 1. The alarm: `bridge/mail_check.py`

Compares Message-IDs in each mailbox with the desk, last 7 days, in every folder except Sent, Drafts, Junk and Trash. Read-only on both sides, and it reads the desk
through the API, so it survives the move to Paul's server. The one exception is the ActU mailbox: its Microsoft token still
comes from Chatwoot's database, like sent sync's.

    python bridge/mail_check.py                  # print only
    python bridge/mail_check.py --days 30 --all  # look further back
    python bridge/mail_check.py --alert          # DM what's new, once per mail

- Exit 0: all there. 1: mail missing. 2: something could not be checked. It never says "fine" about a mailbox it couldn't read.
- The alert shows arrival time, sender and subject, never the text. `MAIL_CHECK_ALERT_DISCORD_ID` has no default.
- **Chatwoot only fetches INBOX.** A lost mail that somebody already filed can't be caught up. The alert names its folder:
  answer it from there, or move it back to INBOX and the next catch-up brings it in.
- In filed folders, our own replies and old mail that was only moved recently are left out.
- Mail in Junk or Trash is not reported.
- Never alerted, but counted in the output as "N ignored" and listed with `--all`: ship notices from
  `order_confirmation@corporate-central.com`, calendar replies (by their calendar part, not the subject), and
  `mailer-daemon` bounces.
- Lana's and Marta's own mailboxes aren't in the bridge's settings, so they aren't checked. The output names them.
- If the check itself never runs, nothing alerts. Wren's morning sweep should look for its last run.

## 2. The catch-up: the `mail-catchup` service

A small container beside the desk, same image. Five minutes after every start, and once a day, it queues Chatwoot's own
fetch job 7 days back (`scripts/mail_catchup.rb`). Mail already on the desk is skipped. Each run asks three times, because
the job gives up silently when the every-minute fetch holds the lock. It travels with the desk to Paul's server.

Know before switching it on:
- **Deleted tickets can come back.** Chatwoot remembers a deleted mail for 2 days, and this looks back 7. Resolve, don't delete.
- Imported mail behaves like new mail: labels and rules run, and an out-of-office reply goes out if one is on.
- `dewie-draft` is still only ever added by a person or a rule, so the catch-up drafts nothing by itself.

## Tested 2026-12-29, on a throwaway 4.20.3 desk with its own mail server

| Step | Result |
|---|---|
| Mail dated 4 days back, plus one from today; normal fetch runs | Only today's reached the desk (the bug, reproduced) |
| `mail_check.py --alert`, twice | Missing mail alerted once, not repeated |
| `mail-catchup` starts | The missing mail is on the desk, once |
| `mail-catchup` restarts | Still once. Nothing sent out |
| `mail_check.py` again | Exit 0. Unread marks in the mailbox unchanged |
| Second run, with a lost mail already in Archive | Reported, with its folder. Our reply, an old moved mail, Sent and Junk stayed out |

Not tested: the ActU (Microsoft) mailbox, the real Discord DM, and the real mailboxes.

## Going live (Wren, on Lana's go; no restart of the desk or the bridge)

1. Merge. On ACTEX Box, run `mail_check.py --days 30 --all` without `--alert` and read what it finds.
2. Set `MAIL_CHECK_ALERT_DISCORD_ID`, run once with `--alert`, then schedule it: daily at 08:15, and an hour after start.
3. `docker compose up -d --no-deps mail-catchup`. It starts one new container and leaves the others alone.
   Its first fetch reaches 7 days back, so step 1 shows beforehand what it would bring in.
