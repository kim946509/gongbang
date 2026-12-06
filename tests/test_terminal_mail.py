from contextlib import ExitStack
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import terminal_mail as mail


class TerminalMailTest(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        self.home=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.bin=self.home/".local/bin/gog"
        self.bin.parent.mkdir(parents=True)
        self.bin.touch(mode=0o700)
        self.owner="owner@example.com"
        stack.enter_context(patch.object(Path,"home",return_value=self.home))
        stack.enter_context(patch.dict(os.environ,{"GOG_ACCESS_TOKEN":"unused","HTTPS_PROXY":"unused","GONGBANG_TERMINAL_EMAIL":self.owner},clear=True))
        self.execute=stack.enter_context(patch.object(mail.subprocess,"run",return_value=Mock(returncode=0)))
        self.fake="0"*6

    def test_exact_account_and_recipient_stdin_only_no_logs(self):
        self.assertIsNone(mail.send_code(self.fake))
        args=self.execute.call_args.args[0]
        options=self.execute.call_args.kwargs
        self.assertEqual(args[args.index("--account")+1],self.owner)
        self.assertEqual(args[args.index("--to")+1],self.owner)
        self.assertIn("--enable-commands-exact=gmail.send",args)
        self.assertIn("--no-input",args)
        self.assertIn("--body-file=-",args)
        self.assertNotIn(self.fake,repr(args)+repr(options["env"]))
        self.assertNotIn("GOG_ACCESS_TOKEN",options["env"])
        self.assertNotIn("HTTPS_PROXY",options["env"])
        self.assertEqual(options["stdout"],subprocess.DEVNULL)
        self.assertEqual(options["stderr"],subprocess.DEVNULL)
        self.assertIn(self.fake.encode(),options["input"])

    def test_malformed_missing_or_unsafe_executable_never_sends(self):
        for invalid in (None,123456,"１２３４５６",self.fake+"\n",self.fake+" --bcc=x"):
            with self.assertRaises(ValueError):
                mail.send_code(invalid)
        self.bin.chmod(0o777)
        with self.assertRaises(ValueError): mail.send_code(self.fake)
        self.bin.unlink()
        self.bin.symlink_to("/bin/echo")
        with self.assertRaises(ValueError): mail.send_code(self.fake)
        self.bin.unlink()
        with self.assertRaises(ValueError): mail.send_code(self.fake)
        self.execute.assert_not_called()

    def test_driver_failures_are_redacted_and_never_retried(self):
        for status in (4,6,7,1):
            self.execute.return_value.returncode=status
            with self.assertRaises(ValueError) as error: mail.send_code(self.fake)
            self.assertNotIn(self.fake,str(error.exception))
        self.execute.side_effect=subprocess.TimeoutExpired("gog",20,stderr=self.fake.encode())
        with self.assertRaisesRegex(ValueError,"접수 여부"): mail.send_code(self.fake)
        self.assertEqual(self.execute.call_count,5)

    def test_owners_restrictions_are_preserved(self):
        with patch.dict(os.environ,GOG_GMAIL_NO_SEND="1",GOG_ENABLE_COMMANDS_EXACT="calendar.list"):
            mail.send_code(self.fake)
        args=self.execute.call_args.args[0]
        env=self.execute.call_args.kwargs["env"]
        self.assertEqual(env["GOG_GMAIL_NO_SEND"],"1")
        self.assertEqual(env["GOG_ENABLE_COMMANDS_EXACT"],"calendar.list")
        self.assertNotIn("--enable-commands-exact=gmail.send",args)
