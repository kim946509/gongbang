"""Exercise the private CONNECT validator and the stock Chrome pipe with fixture pages."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
CHROME = Path(os.getenv("GONGBANG_CHROME_BIN","/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))


@unittest.skipUnless(NODE,"Node.js required")
class BrowserWorkerTests(unittest.TestCase):
    def test_network_boundaries(self):
        subprocess.run([NODE,str(ROOT/"tests/browser_worker_checks.js")],check=True,timeout=15)

    def test_unknown_schemes_are_rejected_before_launch_and_eof_closes_worker(self):
        rows=[{"id":"owner","op":"open","url":"file:///etc/passwd"},
              {"id":"not-started","op":"frame"}]
        proc=subprocess.run([NODE,str(ROOT/"live/browser_worker.js")],input="".join(json.dumps(r)+"\n" for r in rows),
                            text=True,capture_output=True,check=True,timeout=12)
        replies=[json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual([r["id"] for r in replies],["owner","not-started"])
        self.assertTrue(all(r["ok"] is False for r in replies))
        self.assertNotIn("passwd",proc.stdout)

    @unittest.skipUnless(sys.platform=="darwin" and CHROME.is_file(),"stock Chrome on Mac required")
    def test_chrome_navigation_input_and_instagram_composer(self):
        subprocess.run([NODE,str(ROOT/"tests/browser_worker_checks.js"),"chrome"],check=True,timeout=45)


if __name__=="__main__":
    unittest.main()
