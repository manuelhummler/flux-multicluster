"""python3 -m unittest discover -s infrastructure/base/apps/mail-mcp/app"""

import email
import email.policy
import os
import pathlib
import unittest
from unittest import mock

import mail_mcp as m

ORIGINAL = email.message_from_string(
    "From: Anna <anna@example.org>\nTo: me@example.org\nSubject: Grüße\nMessage-ID: <1@example.org>\n"
    "Date: Thu, 31 Dec 2026 10:00:00 +0100\n\nHallo\nWelt\n",
    policy=email.policy.default,
)


class HelperTests(unittest.TestCase):
    def test_folder_names_round_trip(self):
        for name in ("INBOX", "Entwürfe", "A & B", "日本/x"):
            self.assertEqual(m.decode_folder(m.encode_folder(name)), name)
        self.assertEqual(m.encode_folder("Entwürfe"), "Entw&APw-rfe")

    def test_quote_blocks_command_injection(self):
        self.assertEqual(m.quote('a"b\\'), '"a\\"b\\\\"')
        with self.assertRaises(m.ToolError):
            m.quote('x"\r\nA1 DELETE INBOX')

    def test_html_to_text(self):
        source = "<head><title>x</title></head><style>p{}</style><p>Hallo <b>Du</b></p><a href='https://e.org'>Link</a>"
        self.assertEqual(m.html_to_text(source), "Hallo Du\nLink <https://e.org>")

    def test_only_drafts_are_written_and_nothing_is_sent(self):
        source = pathlib.Path(m.__file__).read_text()
        self.assertNotIn("smtplib", source)
        for command in ("STORE", "EXPUNGE", "DELETE\"", "MOVE", "COPY"):
            self.assertNotIn(f'"{command}', source.replace("do_DELETE", ""))


@mock.patch.dict(os.environ, {"MAIL_FROM": "me@example.org"})
class DraftTests(unittest.TestCase):
    def test_reply(self):
        draft = m.build_draft("Danke!", original=ORIGINAL)
        self.assertEqual(draft["To"], "Anna <anna@example.org>")
        self.assertEqual(draft["Subject"], "Re: Grüße")
        self.assertEqual(draft["In-Reply-To"], "<1@example.org>")
        self.assertIn("> Hallo", draft.get_content())

    def test_header_injection_is_refused(self):
        with self.assertRaises(m.ToolError):
            m.build_draft("x", to="a@example.org\nBcc: b@example.org")


class ProtocolTests(unittest.TestCase):
    def call(self, method, **params):
        return m.handle({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})

    def test_initialize_negotiates_version(self):
        self.assertEqual(self.call("initialize", protocolVersion="2025-06-18")["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(self.call("initialize", protocolVersion="1999")["result"]["protocolVersion"], "2025-11-25")

    def test_tools(self):
        names = {tool["name"] for tool in self.call("tools/list")["result"]["tools"]}
        self.assertEqual(names, {"list_folders", "search_messages", "read_message", "create_draft"})
        self.assertIn("error", self.call("tools/call", name="send_message"))
        self.assertTrue(self.call("tools/call", name="read_message", arguments={})["result"]["isError"])

    def test_notification_has_no_reply(self):
        self.assertIsNone(m.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))


if __name__ == "__main__":
    unittest.main()
