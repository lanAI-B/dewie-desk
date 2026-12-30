"""mail_check: a mail missing from the desk is reported; whatever can't be checked is never "fine"."""

import json
from datetime import datetime, timedelta, timezone

import pytest

import mail_check
from chatwoot import ChatwootError
from mail_check import Desk, Mail, Mailbox, check, main, parse_header_fetch, wanted_folder
from sent_sync import ChatwootToken

NOW = datetime(2026, 12, 29, 15, 0, tzinfo=timezone.utc)
ENV = {
    "SENT_COPY_INBOXES": "1:abs",
    "SENT_COPY_ABS_USERNAME": "abs@store.test",
    "SENT_COPY_ABS_PASSWORD": "pw",
    "SENT_COPY_ABS_FOLDER": "INBOX.Sent",
}
AL = {
    "SENT_SYNC_INBOXES": "6:al",
    "SENT_SYNC_AL_AUTH": "chatwoot_oauth",
    "SENT_SYNC_AL_USERNAME": "al@store.test",
    "SENT_SYNC_AL_FOLDER": "Sent Items",
}


def mail(message_id, hours=48, sender="customer@x.test", subject="Order"):
    return Mail(message_id, sender, subject, NOW - timedelta(hours=hours))


class FakeDesk:
    def __init__(self, on_desk=(), by_sender=None, inboxes=None, error=None):
        self.on_desk, self.by_sender = set(on_desk), by_sender or {}
        self.inboxes = inboxes or {1: "ABS Service"}
        self.error = error
        self.sender_lookups = []

    def email_inboxes(self):
        if self.error:
            raise self.error
        return self.inboxes

    def changed_since(self, since, now):
        return [10]

    def message_ids(self, conversation_id):
        return self.on_desk

    def ids_from_sender(self, sender):
        self.sender_lookups.append(sender)
        return self.by_sender.get(sender, set())


def reader(*mails, blank=0):
    return lambda config, since, access_token="": Mailbox(list(mails), blank)


def test_a_mail_that_is_not_on_the_desk_is_missing():
    result = check(ENV, desk=FakeDesk({"a@x"}), now=NOW, read=reader(mail("a@x"), mail("lost@x")))
    assert [m.message_id for _, m in result.missing] == ["lost@x"]
    assert result.checked == {"abs": 2}
    assert result.exit_code == 1


def test_everything_on_the_desk_is_clean():
    result = check(ENV, desk=FakeDesk({"a@x"}), now=NOW, read=reader(mail("a@x")))
    assert result.missing == [] and result.exit_code == 0


def test_a_mail_still_in_the_grace_period_is_not_reported():
    result = check(ENV, desk=FakeDesk(), now=NOW, read=reader(mail("new@x", hours=0.5)))
    assert result.missing == [] and result.checked == {"abs": 0}


def test_the_sender_lookup_clears_a_mail_the_first_pass_did_not_see():
    desk = FakeDesk(by_sender={"customer@x.test": {"old@x"}})
    result = check(ENV, desk=desk, now=NOW, read=reader(mail("old@x")))
    assert result.missing == [] and desk.sender_lookups == ["customer@x.test"]


def test_customers_are_listed_before_automated_senders():
    mails = [mail("n@x", 90, "noreply@bank.test"), mail("c@x", 40)]
    result = check(ENV, desk=FakeDesk(), now=NOW, read=reader(*mails))
    assert [m.message_id for _, m in result.missing] == ["c@x", "n@x"]


def test_an_unreadable_mailbox_is_a_problem_and_hides_no_other():
    env = {**ENV, "SENT_COPY_INBOXES": "1:abs,3:actex", "SENT_COPY_ACTEX_USERNAME": "x@store.test",
           "SENT_COPY_ACTEX_PASSWORD": "pw", "SENT_COPY_ACTEX_FOLDER": "INBOX.Sent"}

    def read(config, since, access_token=""):
        if config.username.startswith("abs"):
            raise OSError("LOGIN abs@store.test pw rejected")
        return Mailbox([mail("lost@x")])

    result = check(env, desk=FakeDesk(inboxes={1: "ABS", 3: "ACTEX"}), now=NOW, read=read)
    assert result.problems == ["abs: not checked (OSError)"]  # the server's text can echo a password
    assert len(result.missing) == 1 and result.exit_code == 2


def test_an_unreadable_desk_never_makes_every_mail_look_lost():
    result = check(ENV, desk=FakeDesk(error=ChatwootError("http_401")), now=NOW, read=reader(mail("a@x")))
    assert result.missing == [] and result.problems == ["desk not read (http_401)"]


def test_an_inbox_the_login_cannot_see_is_a_problem_not_a_flood():
    result = check(ENV, desk=FakeDesk(inboxes={2: "Lana"}), now=NOW, read=reader(mail("a@x")))
    assert result.missing == [] and "can't see inbox 1" in result.problems[0]


def test_no_mailboxes_configured_is_a_problem():
    assert check({}, desk=FakeDesk(), now=NOW).exit_code == 2


def test_inboxes_nobody_checks_are_named():
    result = check(ENV, desk=FakeDesk(inboxes={1: "ABS", 4: "Marta"}), now=NOW, read=reader())
    assert result.not_covered == ["Marta"]


@pytest.mark.parametrize("token, problem", [
    (None, "token_missing"),
    (ChatwootToken("other@store.test", "t", None), "token_mailbox_mismatch"),
    (ChatwootToken("al@store.test", "t", NOW), "token_stale"),
])
def test_a_bad_microsoft_token_is_a_problem(token, problem):
    result = check(AL, desk=FakeDesk(inboxes={6: "AL"}), now=NOW, read=reader(mail("a@x")),
                   token_source=lambda inbox: token)
    assert result.problems == [f"al: not checked ({problem})"]


def test_the_microsoft_mailbox_is_read_with_its_token():
    used = []

    def read(config, since, access_token=""):
        used.append(access_token)
        return Mailbox()

    check(AL, desk=FakeDesk(inboxes={6: "AL"}), now=NOW, read=read,
          token_source=lambda inbox: ChatwootToken("al@store.test", "tok", NOW + timedelta(hours=1)))
    assert used == ["tok"]


def test_headers_are_parsed_and_mail_without_an_id_is_counted():
    meta = b'1 (UID 5 INTERNALDATE "12-Dec-2026 18:00:00 +0000" BODY[HEADER.FIELDS (MESSAGE-ID FROM SUBJECT)] {90}'
    good = b"Message-ID: <AbC@X.test>\r\nFrom: Jo <Jo@X.test>\r\nSubject: =?utf-8?Q?Caf=C3=A9?=\r\n\r\n"
    mails, blank = parse_header_fetch([(meta, good), b")", (meta, b"From: a@b.test\r\n\r\n"), b")"])
    assert blank == 1
    assert mails == [Mail("abc@x.test", "jo@x.test", "Café",
                          datetime(2026, 12, 12, 18, 0, tzinfo=timezone.utc))]


class FakeClient:
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def _json(self, method, path, params=None):
        assert method == "GET"
        self.calls.append((path, params))
        return self.pages(path, params)


def test_the_desk_is_asked_for_every_state_and_every_message_page():
    first = [{"id": i, "source_id": f"<M{i}@X>"} for i in range(1, 101)]

    def pages(path, params):
        if path == "/conversations":
            return {"data": {"payload": [{"id": 7}]}}
        return {"payload": first if params["after"] == 0 else [{"id": 101, "source_id": None}]}

    client = FakeClient(pages)
    desk = Desk(client)
    assert desk.changed_since(NOW - timedelta(days=1), NOW) == [7]
    assert client.calls[0][1]["status"] == "all" and client.calls[0][1]["updated_within"] == 90000
    assert len(desk.message_ids(7)) == 100 and "m1@x" in desk.message_ids(7)
    assert client.calls[2][1] == {"after": 100}


def run(tmp_path, sent, *argv, mails=(), send=None):
    return main(list(argv), desk=FakeDesk(), send=send or sent.append, state=tmp_path / "s.json",
                environ=ENV, now=NOW, read=reader(*mails))


def test_each_missing_mail_is_alerted_once(tmp_path, capsys):
    sent = []
    assert run(tmp_path, sent, "--alert", mails=[mail("a@x")]) == 1
    assert run(tmp_path, sent, "--alert", mails=[mail("a@x")]) == 1
    assert len(sent) == 1
    assert "already reported" in capsys.readouterr().out
    run(tmp_path, sent, "--alert", mails=[mail("a@x"), mail("b@x", subject="Second")])
    assert len(sent) == 2 and "Second" in sent[1] and "**1 email" in sent[1]


def test_a_failed_alert_is_not_remembered(tmp_path):
    def broken(text):
        raise RuntimeError("discord down")

    assert run(tmp_path, [], "--alert", mails=[mail("a@x")], send=broken) == 2
    assert not (tmp_path / "s.json").exists()


def test_without_alert_nothing_is_sent_or_remembered(tmp_path):
    sent = []
    run(tmp_path, sent, mails=[mail("a@x")])
    assert sent == [] and not (tmp_path / "s.json").exists()


def test_a_long_alert_is_capped_but_everything_is_remembered(tmp_path):
    sent = []
    run(tmp_path, sent, "--alert", mails=[mail(f"m{i}@x") for i in range(25)])
    assert "and 15 more" in sent[0]
    assert len(json.loads((tmp_path / "s.json").read_text())["reported"]) == 25


def test_the_alert_has_no_default_recipient(monkeypatch):
    utils = pytest.importorskip("dewie_brain.utils")
    seen = []
    monkeypatch.setattr(utils, "discord_dm", lambda text, to: seen.append(to))
    mail_check.send_alert("x", {})
    assert seen == [""]


@pytest.mark.parametrize("name, flags, wanted", [
    ("INBOX", (), True),
    ("INBOX.Archive.2026 Q4", (), True),
    ("Archive", ("\\Archive",), True),
    ("INBOX.Sent", (), False),
    ("Sent Items", (), False),
    ("Verzonden", ("\\Sent",), False),
    ("INBOX.Trash.old", (), False),
    ("Parent", ("\\Noselect",), False),
])
def test_which_folders_are_read(name, flags, wanted):
    assert wanted_folder(name, ".", flags) is wanted


def test_filed_mail_skips_our_own_replies_and_old_mail_moved_today():
    meta = b'1 (UID 5 INTERNALDATE "28-Dec-2026 18:00:00 +0000" BODY[HEADER.FIELDS (X)] {90}'

    def raw(mid, sender, date):
        return meta, f"Message-ID: <{mid}>\r\nFrom: {sender}\r\nDate: {date}\r\n\r\n".encode()

    data = [raw("ours@x", "ABS@store.test", "Mon, 28 Dec 2026 18:00:00 +0000"),
            raw("old@x", "c@x.test", "Mon, 02 Mar 2026 18:00:00 +0000"),
            raw("undated@x", "c@x.test", "nonsense"),
            raw("lost@x", "c@x.test", "Mon, 28 Dec 2026 18:00:00 +0000")]
    mails, _ = parse_header_fetch(data, "INBOX.Archive", dated_after=NOW - timedelta(days=8),
                                  own_address="abs@store.test")
    assert [(m.message_id, m.folder) for m in mails] == [("undated@x", "INBOX.Archive"), ("lost@x", "INBOX.Archive")]


def test_a_folder_that_cannot_be_read_is_a_problem_but_the_rest_counts():
    def read(config, since, access_token=""):
        return Mailbox([mail("lost@x")], 0, ["INBOX.Odd"])

    result = check(ENV, desk=FakeDesk(), now=NOW, read=read)
    assert result.problems == ["abs: folder not read: INBOX.Odd"]
    assert len(result.missing) == 1 and result.exit_code == 2


def test_the_alert_says_when_the_desk_will_not_fetch_it():
    lost = Mail("lost@x", "c@x.test", "Return", NOW - timedelta(days=2), "INBOX.Archive")
    result = check(ENV, desk=FakeDesk(), now=NOW, read=reader(lost))
    assert "filed in INBOX.Archive" in mail_check.format_report(result, result.missing)


INVITE = (b'(("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "7BIT" 5 1)("TEXT" "CALENDAR" '
          b'("CHARSET" "utf-8" "METHOD" "%s") NIL NIL "7BIT" 900 30) "ALTERNATIVE")')


def test_ship_notices_bounces_and_calendar_replies_are_counted_but_never_alerted(tmp_path, capsys):
    noise = [mail("ship@x", sender="order_confirmation@corporate-central.com"),
             mail("bounce@x", sender="MAILER-DAEMON@mx.test"),
             Mail("cal@x", "c@x.test", "Accepted: Call", NOW - timedelta(days=2), calendar_reply=True)]
    sent = []
    run(tmp_path, sent, "--alert", mails=noise)
    out = capsys.readouterr().out
    assert sent == [] and "3 ignored" in out and "already reported" not in out
    run(tmp_path, sent, "--alert", mails=[*noise, mail("lost@x", subject="Accepted: my refund")])
    assert "**1 email" in sent[0] and "my refund" in sent[0]
    assert "3 ignored" in capsys.readouterr().out
    run(tmp_path, sent, "--all", mails=noise)
    assert "corporate-central" in capsys.readouterr().out


def test_other_mail_from_the_warehouse_and_other_robots_still_alerts():
    for sender in ("ashley@corporate-central.com", "postmaster@x.test", "noreply@x.test", "mailer-daemonette@x.test"):
        assert not mail("a@x", sender=sender).quiet


def test_only_a_calendar_reply_counts_as_one_not_an_invitation():
    data = [b"1 (UID 5 BODYSTRUCTURE " + INVITE % b"REPLY" + b")",
            b"2 (UID 6 BODYSTRUCTURE " + INVITE % b"REQUEST" + b")",
            (b'3 (BODYSTRUCTURE (("TEXT" "CALENDAR" ("METHOD" "REPLY" "NAME" {5}', b"a.ics"),
            None]
    assert mail_check.find_calendar_replies(data) == {b"5"}


class FakeMailbox:
    """Just enough IMAP for _read_folder."""

    def __init__(self, structure):
        self.structure, self.client, self.folder = structure, self, self

    def set(self, folder, readonly):
        assert readonly

    def uid(self, command, *args):
        if command == "SEARCH":
            return "OK", [b"5 6"]
        if "BODYSTRUCTURE" in args[1]:
            if isinstance(self.structure, Exception):
                raise self.structure
            return "OK", self.structure
        assert "PEEK" in args[1]
        return "OK", [part for uid in (b"5", b"6") for part in (
            (b'1 (UID ' + uid + b' INTERNALDATE "28-Dec-2026 18:00:00 +0000" BODY[HEADER.FIELDS (X)] {60}',
             b"Message-ID: <m" + uid + b"@x>\r\nFrom: c@x.test\r\nSubject: Accepted\r\n\r\n"), b")")]


@pytest.mark.parametrize("structure, replies", [
    ([b"1 (UID 5 BODYSTRUCTURE " + INVITE % b"REPLY" + b")"], [True, False]),
    (mail_check.imaplib.IMAP4.error("BAD"), [False, False]),  # can't tell: alert on both
])
def test_reading_a_folder_marks_calendar_replies_by_their_calendar_part(structure, replies):
    mails, _ = mail_check._read_folder(FakeMailbox(structure), "INBOX", NOW - timedelta(days=7), "abs@store.test")
    assert [m.message_id for m in mails] == ["m5@x", "m6@x"]
    assert [m.calendar_reply for m in mails] == replies
