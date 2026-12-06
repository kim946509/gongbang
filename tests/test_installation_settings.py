import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import installation_settings as cfg
import setup_config


class MachineConfiguration(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name).resolve()
        env=patch.dict(os.environ,{"HOME":str(self.home)},clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.assertEqual(cfg.config_path(),Path(cfg.__file__).resolve().parents[1]/"config"/".env.local")
        os.environ["GONGBANG_CONFIG_FILE"]=str(self.home/"config"/".env.local")
        self.path=cfg.config_path()

    def test_private_exclusive_creation_and_public_template(self):
        self.assertEqual(cfg.settings()["GONGBANG_ACCESS"],"local")
        self.assertTrue(setup_config.initialize())
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
        self.assertEqual(set(cfg.read_profile(self.path)),cfg.KEYS)
        self.path.write_text("GONGBANG_ACCESS=tailscale\n")
        self.assertFalse(setup_config.initialize())
        self.assertEqual(cfg.settings()["GONGBANG_ACCESS"],"tailscale")

    def test_paths_and_explicit_process_overrides(self):
        setup_config.initialize()
        self.path.write_text("GONGBANG_ACCESS=tailscale\nGONGBANG_PROJECT_ROOT='~/My Projects'\nGONGBANG_MINI_SSH=build-box\n")
        os.environ.update(GONGBANG_ACCESS="local",NOT_AN_INSTALL_SETTING="placeholder")
        cfg.load()
        self.assertEqual(os.environ["GONGBANG_ACCESS"],"local")
        self.assertEqual(cfg.project_root(),self.home/"My Projects")
        self.assertEqual(cfg.mini_alias(),"build-box")
        self.assertNotIn("NOT_AN_INSTALL_SETTING",cfg.launch_values())

    def test_permissions_unknown_settings_and_invalid_values(self):
        setup_config.initialize()
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):cfg.settings()
        self.path.chmod(0o600)
        for line in ("PATH=/bin","GONGBANG_ACCESS=public","GONGBANG_PORT=65536","GONGBANG_MINI_SSH=-F",
                     "GONGBANG_PROJECT_ROOT=~","GONGBANG_TERMINAL_EMAIL=x,y@example.com",
                     "GONGBANG_ACCESS=local\nGONGBANG_ACCESS=tailscale","GONGBANG_PROJECT_ALIASES=[]"):
            self.path.write_text(line)
            with self.subTest(line=line),self.assertRaises(ValueError):cfg.settings()
        self.path.unlink()
        self.path.symlink_to(self.home/"absent")
        with self.assertRaises(OSError):cfg.settings()
