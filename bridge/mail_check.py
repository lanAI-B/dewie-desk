"""Compare each mailbox with the desk, and say so when a mail never arrived.

Why: ACTEX Box was off from 12-12 to 12-13, and a customer's reply never reached the desk.
Chatwoot only searches its mailboxes for mail "SINCE yesterday" (UTC), so a longer outage
loses mail with no error. A customer waited 17 days. A mailbox that needs a new sign-in, or
a mail that keeps failing to import, disappears the same quiet way.

This compares Message-IDs, not how old the newest message is. It reads only:

* Every folder is read except Sent, Drafts, Junk and Trash: people file mail away, and Chatwoot
  itself only ever looks in INBOX (Wren found two lost mails in an archive folder, 12-29).
* The mailbox is opened with EXAMINE and headers are read with BODY.PEEK, so nothing is
  marked read, moved or changed.
* The desk is read through its API (GET only), so this keeps working when the desk moves
  to another server.

A mail is reported once it is older than the grace period, isn't on any conversation the desk
changed since it arrived, and isn't on any of its sender's conversations either.

Whatever could not be checked is reported as a problem, never as "all fine".

    python mail_check.py                 # last 7 days, print only
    python mail_check.py --alert         # also send a Discord DM about anything new
    python mail_check.py --days 30 --all # include what was already reported

Exit code: 0 all there, 1 mail missing, 2 something could not be checked.
Mailboxes: SENT_COPY_INBOXES and SENT_SYNC_INBOXES, with the credentials they already have.
MAIL_CHECK_ALERT_DISCORD_ID says who gets the DM; there is no default.
"""

from __future__ import annotations

import argparse
import imaplib
import json
import logging
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email import message_from_bytes
from email.utils import parsedate_to_datetime
from pathlib import Path

import sent_sync
from chatwoot import ChatwootClient, ChatwootError
from parser import normalize_message_id
from sent_sync import AUTH_CHATWOOT_OAUTH, IMAP_TIMEOUT_SECONDS, decode_header_text

log = logging.getLogger("dewie-desk-bridge.mail-check")

DEFAULT_DAYS = 7
DEFAULT_GRACE_MINUTES = 60
HEADER_BATCH = 200
MESSAGE_PAGE = 100  # Chatwoot's page size for messages?after=
MAX_PAGES = 200
LINES_IN_ALERT = 10
STATE_FILE = Path(__file__).resolve().parent.parent / "data" / "mail-check.json"
_HEADERS = "(INTERNALDATE BODY.PEEK[HEADER.FIELDS (MESSAGE-ID FROM SUBJECT DATE)])"
_SKIP_FLAGS = {"\\noselect", "\\nonexistent", "\\sent", "\\drafts", "\\junk", "\\trash", "\\all"}
_SKIP_NAMES = {"sent", "sent items", "sent messages", "drafts", "junk", "junk email", "junk e-mail", "spam",
               "trash", "deleted items", "deleted messages", "outbox"}
# Left out of the alert, still counted in the output: a rule files the warehouse's ship notices
# before the desk sees them, and bounces and calendar answers are nobody waiting for a reply.
_QUIET_SENDERS = {"order_confirmation@corporate-central.com"}
_BOUNCE = re.compile(r"^mailer-daemon@", re.I)
_CALENDAR_REPLY = re.compile(rb'"CALENDAR"\s*\([^)]*"METHOD"\s+"REPLY"', re.I)
_UID = re.compile(rb"\bUID (\d+)", re.I)
_AUTOMATED = re.compile(r"^(no-?reply|do-?not-?reply|mailer-daemon|postmaster|bounce)", re.I)


@dataclass(frozen=True)
class Mail:
    """One message in the mailbox, headers only."""

    message_id: str
    sender: str
    subject: str
    arrived: datetime
    folder: str = "INBOX"
    calendar_reply: bool = False

    @property
    def quiet(self) -> bool:
        """Never worth an alert. Always counted, so a mistake here stays visible."""
        return (self.calendar_reply or self.sender.lower() in _QUIET_SENDERS
                or bool(_BOUNCE.match(self.sender)))

    @property
    def automated(self) -> bool:
        return bool(_AUTOMATED.match(self.sender))


@dataclass
class Mailbox:
    """What one mailbox holds, and which folders could not be read."""

    mails: list[Mail] = field(default_factory=list)
    without_id: int = 0
    unreadable: list[str] = field(default_factory=list)


@dataclass
class Result:
    checked: dict[str, int] = field(default_factory=dict)      # mailbox label -> mails compared
    missing: list[tuple[str, Mail]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    not_covered: list[str] = field(default_factory=list)       # desk email inboxes nobody checks
    without_id: int = 0

    @property
    def exit_code(self) -> int:
        return 2 if self.problems else 1 if self.missing else 0


# ── The mailbox ───────────────────────────────────────────────────────────────


def parse_header_fetch(data, folder: str = "INBOX", dated_after: datetime | None = None,
                       own_address: str = "",
                       calendar_replies: frozenset[bytes] | set[bytes] = frozenset()) -> tuple[list[Mail], int]:
    """Turn an imaplib FETCH answer into mails, and count the ones with no Message-ID.

    ``dated_after`` and ``own_address`` are for folders people file mail into: some mail
    programs give a moved mail a new arrival time, and our own replies get filed there too.
    """
    mails: list[Mail] = []
    without_id = 0
    for item in data or []:
        if not isinstance(item, tuple) or len(item) < 2:
            continue
        when = imaplib.Internaldate2tuple(item[0])
        if when is None:
            raise ValueError("internaldate_missing")
        headers = message_from_bytes(item[1])
        sender = sent_sync._address(decode_header_text(headers.get("From")))
        if own_address and sender == own_address.lower():
            continue
        if dated_after is not None and _older(headers.get("Date"), dated_after):
            continue
        message_id = normalize_message_id(headers.get("Message-ID"))
        if not message_id:
            without_id += 1
            continue
        uid = _UID.search(item[0])
        mails.append(Mail(
            message_id=message_id,
            sender=sender,
            subject=decode_header_text(headers.get("Subject")),
            arrived=datetime.fromtimestamp(time.mktime(when), tz=timezone.utc),
            folder=folder,
            calendar_reply=bool(uid and uid[1] in calendar_replies),
        ))
    return mails, without_id


def find_calendar_replies(data) -> set[bytes]:
    """UIDs of Accepted/Declined answers, by their calendar part: a customer can write "Accepted" too."""
    found: set[bytes] = set()
    for item in data or []:
        line = b" ".join(part for part in item if isinstance(part, bytes)) if isinstance(item, tuple) else item
        uid = _UID.search(line or b"")
        if uid and _CALENDAR_REPLY.search(line):
            found.add(uid[1])
    return found


def _calendar_replies(client, batch: str) -> set[bytes]:
    """Best effort. If the mailbox can't say, nothing is filtered and the alert is only noisier."""
    try:
        status, data = client.uid("FETCH", batch, "(BODYSTRUCTURE)")
        return find_calendar_replies(data) if status == "OK" else set()
    except (imaplib.IMAP4.abort, OSError):
        raise
    except Exception as exc:
        log.warning("calendar replies not recognized error=%s", type(exc).__name__)
        return set()


def _older(date_header, moment: datetime) -> bool:
    try:
        sent = parsedate_to_datetime(date_header)
    except (TypeError, ValueError):
        return False  # no usable date: keep it, a false alarm beats a lost customer
    return (sent if sent.tzinfo else sent.replace(tzinfo=timezone.utc)) < moment


def wanted_folder(name: str, delim: str, flags) -> bool:
    """Everything a person might file customer mail into."""
    if name.upper() == "INBOX":
        return True
    if {str(f).lower() for f in flags} & _SKIP_FLAGS:
        return False
    parts = name.split(delim) if delim else [name]
    return not any(part.strip().lower() in _SKIP_NAMES for part in parts)


def read_mailbox(config, since: datetime, *, access_token: str = "") -> Mailbox:
    """Headers of everything that arrived since then, in every folder that matters. Read-only."""
    from imap_tools import MailBox

    box = MailBox(config.host, config.port, timeout=IMAP_TIMEOUT_SECONDS)
    opened = (box.xoauth2(config.username, access_token, initial_folder=None) if access_token
              else box.login(config.username, config.password, initial_folder=None))
    found = Mailbox()
    seen: dict[str, Mail] = {}
    with opened as mailbox:
        folders = [f.name for f in mailbox.folder.list() if wanted_folder(f.name, f.delim, f.flags)]
        if not any(name.upper() == "INBOX" for name in folders):
            raise RuntimeError("inbox_not_listed")
        for folder in sorted(folders, key=lambda name: name.upper() != "INBOX"):
            try:
                mails, blank = _read_folder(mailbox, folder, since, config.username)
            except (imaplib.IMAP4.abort, OSError):
                raise  # the connection is gone: the whole mailbox is unchecked
            except Exception as exc:
                log.warning("folder not read mailbox=%s error=%s", config.label, type(exc).__name__)
                found.unreadable.append(folder)
                continue
            found.without_id += blank
            for mail in mails:
                seen.setdefault(mail.message_id, mail)
    found.mails = [m for m in seen.values() if m.arrived >= since]
    return found


def _read_folder(mailbox, folder: str, since: datetime, own_address: str) -> tuple[list[Mail], int]:
    mailbox.folder.set(folder, readonly=True)
    # One day earlier than asked: the server reads SINCE in its own time zone.
    earlier = since - timedelta(days=1)
    status, found = mailbox.client.uid("SEARCH", None, "SINCE", earlier.strftime("%d-%b-%Y"))
    if status != "OK":
        raise RuntimeError("search_failed")
    filed = {} if folder.upper() == "INBOX" else {"dated_after": earlier, "own_address": own_address}
    uids = (found[0] or b"").split()
    mails: list[Mail] = []
    without_id = 0
    for start in range(0, len(uids), HEADER_BATCH):
        batch = b",".join(uids[start:start + HEADER_BATCH]).decode()
        status, data = mailbox.client.uid("FETCH", batch, _HEADERS)
        if status != "OK":
            raise RuntimeError("fetch_failed")
        some, blank = parse_header_fetch(
            data, folder, calendar_replies=_calendar_replies(mailbox.client, batch), **filed)
        mails += some
        without_id += blank
    return mails, without_id


# ── The desk ──────────────────────────────────────────────────────────────────


class Desk:
    """The three things this check asks the desk. GET only."""

    def __init__(self, client: ChatwootClient):
        self.client = client

    def email_inboxes(self) -> dict[int, str]:
        payload = self.client._json("GET", "/inboxes").get("payload") or []
        return {int(i["id"]): str(i.get("name") or i["id"]) for i in payload
                if i.get("channel_type") == "Channel::Email"}

    def changed_since(self, since: datetime, now: datetime) -> list[int]:
        """Every conversation, in any state, that changed since then. Not paginated."""
        seconds = int((now - since).total_seconds()) + 3600
        data = self.client._json("GET", "/conversations", params={
            "status": "all", "assignee_type": "all", "updated_within": seconds})
        return [int(c["id"]) for c in data["data"]["payload"]]

    def message_ids(self, conversation_id: int) -> set[str]:
        """The Message-IDs of every mail on one conversation."""
        found: set[str] = set()
        after = 0
        for _ in range(MAX_PAGES):
            page = self.client._json("GET", f"/conversations/{conversation_id}/messages",
                                     params={"after": after})["payload"]
            found |= {normalize_message_id(m.get("source_id")) for m in page}
            if len(page) < MESSAGE_PAGE:
                return found - {""}
            after = max(int(m["id"]) for m in page)
        raise ChatwootError("too_many_message_pages")

    def ids_from_sender(self, sender: str) -> set[str]:
        """Second look before an alarm: every mail on this sender's conversations."""
        found: set[str] = set()
        for contact in self.client.find_contacts_by_email(sender):
            for conversation in self.client.contact_conversations(int(contact["id"])):
                found |= self.message_ids(int(conversation["id"]))
        return found


# ── The comparison ────────────────────────────────────────────────────────────


def check(environ=None, *, desk, days: int = DEFAULT_DAYS,
          grace_minutes: int = DEFAULT_GRACE_MINUTES, now: datetime | None = None,
          read=read_mailbox, token_source=sent_sync.chatwoot_access_token) -> Result:
    env = environ if environ is not None else os.environ
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    result = Result()

    mailboxes, problem = sent_sync.configured_mailboxes(env)
    if problem:
        result.problems.append(problem)
        return result
    inbox_of = {label: inbox for name in ("SENT_COPY_INBOXES", "SENT_SYNC_INBOXES")
                for inbox, label in sent_sync.sent_copy.parse_inbox_map(env.get(name, "")).items()}
    try:
        visible = desk.email_inboxes()
        on_desk: set[str] = set()
        for conversation in desk.changed_since(since, now):
            on_desk |= desk.message_ids(conversation)
    except (ChatwootError, KeyError, TypeError, ValueError) as exc:
        result.problems.append(f"desk not read ({_why(exc)})")
        return result
    result.not_covered = [name for inbox, name in sorted(visible.items())
                          if inbox not in inbox_of.values()]

    for label, config, config_problem in mailboxes:
        if config is None:
            result.problems.append(f"{label}: {config_problem}")
            continue
        if inbox_of.get(label) not in visible:
            # Without this, a token that can't see the inbox would make every mail look lost.
            result.problems.append(f"{label}: the desk login can't see inbox {inbox_of.get(label)}")
            continue
        try:
            token = ""
            if getattr(config, "auth", "") == AUTH_CHATWOOT_OAUTH:
                token = _fresh_token(config, token_source, now)
            box = read(config, since, access_token=token)
            result.without_id += box.without_id
            result.problems += [f"{label}: folder not read: {name}" for name in box.unreadable]
            due = [m for m in box.mails if m.arrived <= now - timedelta(minutes=grace_minutes)]
            absent = [m for m in due if m.message_id not in on_desk]
            by_sender = {s: desk.ids_from_sender(s) for s in {m.sender for m in absent} if s}
        except Exception as exc:  # one unreadable mailbox must not hide the others
            result.problems.append(f"{label}: not checked ({_why(exc)})")
            continue
        result.checked[label] = len(due)
        result.missing += [(label, m) for m in absent
                           if m.message_id not in by_sender.get(m.sender, set())]
    result.missing.sort(key=lambda pair: (pair[1].automated, pair[1].arrived))
    return result


def _why(exc: Exception) -> str:
    """Our own codes as they are; for anything else the class only (IMAP errors echo input)."""
    own = isinstance(exc, ChatwootError) or (
        type(exc) in (RuntimeError, ValueError) and re.fullmatch(r"[a-z_]+", str(exc)))
    return str(exc) if own else type(exc).__name__


def _fresh_token(config, token_source, now: datetime) -> str:
    token = token_source(config.inbox_id)
    if token is None:
        raise RuntimeError("token_missing")
    if token.email.lower() != config.username.lower():
        raise RuntimeError("token_mailbox_mismatch")
    if token.expires_on is not None and token.expires_on <= now + timedelta(minutes=2):
        raise RuntimeError("token_stale")
    return token.access_token


# ── Saying so ─────────────────────────────────────────────────────────────────


def load_reported(path: Path = STATE_FILE) -> set[str]:
    try:
        return set(json.loads(path.read_text(encoding="utf-8"))["reported"])
    except FileNotFoundError:
        return set()
    except (ValueError, KeyError, TypeError):
        log.warning("mail check state unreadable; everything missing is reported again")
        return set()


def save_reported(reported: set[str], path: Path = STATE_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    scratch.write_text(json.dumps({"reported": sorted(reported)}), encoding="utf-8")
    scratch.replace(path)


def key(label: str, mail: Mail) -> str:
    return f"{label}:{mail.message_id}"


def format_report(result: Result, missing, *, limit: int | None = None) -> str:
    lines = []
    if missing:
        lines.append(f"**{len(missing)} email(s) in the mailbox that never reached the desk**")
        for label, mail in missing[:limit]:
            tail = " (automated)" if mail.automated else ""
            if mail.folder.upper() != "INBOX":
                tail += f" · filed in {mail.folder}, so the desk won't fetch it"
            lines.append(f"- {label.upper()} · arrived {mail.arrived:%a %m-%d %H:%M} UTC · "
                         f"{mail.sender or 'no sender'} · {mail.subject[:80] or 'no subject'}{tail}")
        if limit is not None and len(missing) > limit:
            lines.append(f"- and {len(missing) - limit} more")
    if result.problems:
        lines.append("**Mail check could not check everything**")
        lines += [f"- {p}" for p in result.problems]
    return "\n".join(lines)


def send_alert(text: str, environ=None) -> None:
    from dewie_brain.utils import discord_dm

    env = environ if environ is not None else os.environ
    discord_dm(text, to=env.get("MAIL_CHECK_ALERT_DISCORD_ID", ""))


def main(argv=None, *, desk=None, send=send_alert, state: Path = STATE_FILE, **check_args) -> int:
    ap = argparse.ArgumentParser(description="Find mail that never reached the desk (read-only)")
    ap.add_argument("--days", type=int, default=DEFAULT_DAYS)
    ap.add_argument("--grace-minutes", type=int, default=DEFAULT_GRACE_MINUTES)
    ap.add_argument("--alert", action="store_true", help="DM anything new, then remember it")
    ap.add_argument("--all", action="store_true", help="include what was already reported")
    args = ap.parse_args(argv)
    if desk is None:
        base = os.environ.get("CHATWOOT_BASE_URL") or os.environ.get("CHATWOOT_API_URL")
        token = os.environ.get("CHATWOOT_API_TOKEN")
        if not base or not token:
            raise SystemExit("CHATWOOT_BASE_URL and CHATWOOT_API_TOKEN must be set")
        desk = Desk(ChatwootClient(base, os.environ.get("CHATWOOT_ACCOUNT_ID", "1"), token, timeout=60))

    result = check(desk=desk, days=args.days, grace_minutes=args.grace_minutes, **check_args)
    reported = load_reported(state)
    ignored = [pair for pair in result.missing if pair[1].quiet]
    waiting = [pair for pair in result.missing if not pair[1].quiet]
    fresh = [pair for pair in waiting if key(*pair) not in reported]
    shown = result.missing if args.all else fresh

    for label, count in result.checked.items():
        print(f"{label}: {count} mails compared")
    if result.not_covered:
        print(f"not checked by this tool: {', '.join(result.not_covered)}")
    if result.without_id:
        print(f"{result.without_id} mail(s) have no Message-ID; Chatwoot never imports those")
    if ignored:
        print(f"{len(ignored)} ignored: ship notices, calendar replies, bounces (never alerted, --all shows them)")
    known = len(waiting) - len(fresh)
    if known:
        print(f"{known} missing mail(s) already reported (--all shows them)")
    print(format_report(result, shown) or "Nothing new is missing.")

    if args.alert and (fresh or result.problems):
        try:
            send(format_report(result, fresh, limit=LINES_IN_ALERT))
        except Exception as exc:
            print(f"ALERT NOT SENT ({type(exc).__name__}); nothing marked as reported", file=sys.stderr)
            return 2
        save_reported(reported | {key(*pair) for pair in fresh}, state)
    return result.exit_code


if __name__ == "__main__":
    from dotenv import load_dotenv

    # Same order as the bridge's launcher: our own .env wins, DewieBrain's fills what is
    # missing (the Discord token the alert needs).
    repo = Path(__file__).resolve().parent.parent
    load_dotenv(repo / ".env")
    load_dotenv(repo.parent / "DewieBrain" / ".env")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
