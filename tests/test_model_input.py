import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))

from model_input import checked_model_input


class ModelInputTests(unittest.TestCase):
    def test_blocks_recognizable_credentials_without_echo(self):
        samples = (
            "-----BEGIN " + "OPENSSH PRIVATE KEY-----",
            "github_pat_" + "x" * 42,
            "ghp_" + "y" * 36,
            "sk-proj-" + "z" * 40,
            "xoxb-" + "b" * 24,
            "bEaReR " + "a" * 32,
        )
        for sample in samples:
            with self.subTest(kind=sample[:4]), self.assertRaises(ValueError) as failure:
                checked_model_input("이전 대화의 자료 " + sample)
            self.assertNotIn(sample, str(failure.exception))
        clean = "GitHub 토큰 교체 방법을 알려줘. 설정 이름은 GITHUB_TOKEN이야."
        self.assertEqual(checked_model_input(clean), clean)

    def test_research_checks_history_before_starting_provider(self):
        import research
        with patch.object(research, "codex_environment", return_value={}), \
                patch.object(research.subprocess, "run") as invoke, self.assertRaises(ValueError):
            research.research("웹 조사", "공식 문서를 찾아줘", [["user", "ghp_" + "t" * 36]])
        invoke.assert_not_called()
