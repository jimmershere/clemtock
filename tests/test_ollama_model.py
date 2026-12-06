"""The local script brain must not name a model of its own.

The host keeps one Ollama model resident; asking for another evicts it and the next
caller waits ~40 s to reload. So the provider asks for the fleet's resident model, and
only an explicit override may choose differently. No network in this file.
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

from clemtock import cli                                           # noqa: E402
from clemtock.config import Config                                 # noqa: E402
from clemtock.providers import ollama_script as osp                # noqa: E402
from clemtock.providers.base import ProviderUnavailable            # noqa: E402

FLEET = '[engines.local]\nmodel = "resident:30b"\n\n[engines.claude]\nmodel = "sonnet"\n'


class ResidentModel(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config = Path(self.tmp.name) / "config.toml"
        self.config.write_text(FLEET)
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        os.environ.pop("CLEMTOCK_OLLAMA_MODEL", None)
        self.fleet = mock.patch.object(osp, "FLEET_CONFIG", self.config)
        self.fleet.start()
        # resident_model's default argument was bound at import; patch the function's
        # default by calling through the module attribute the provider uses.
        self.real = osp.resident_model
        osp.resident_model = lambda config=self.config: self.real(config)

    def tearDown(self):
        osp.resident_model = self.real
        self.fleet.stop()
        self.env.stop()
        self.tmp.cleanup()

    def test_reads_the_fleets_local_engine_only(self):
        self.assertEqual(self.real(self.config), "resident:30b")

    def test_missing_or_bad_config_means_unconfigured(self):
        self.assertEqual(self.real(Path(self.tmp.name) / "absent.toml"), "")
        self.config.write_text("this is [not toml")
        self.assertEqual(self.real(self.config), "")

    def test_order_caller_then_env_then_fleet(self):
        self.assertEqual(osp.OllamaScriptProvider().model, "resident:30b")
        os.environ["CLEMTOCK_OLLAMA_MODEL"] = "override:1b"
        self.assertEqual(osp.OllamaScriptProvider().model, "override:1b")
        self.assertEqual(osp.OllamaScriptProvider(model="caller:7b").model, "caller:7b")

    def test_unconfigured_is_unavailable_not_a_guess(self):
        self.config.unlink()
        p = osp.OllamaScriptProvider()
        self.assertEqual(p.model, "")
        self.assertFalse(p.available())
        with self.assertRaisesRegex(ProviderUnavailable, "no local model configured"):
            p.generate("brief", {}, 15.0)

    def test_config_no_longer_defaults_to_a_tag(self):
        self.assertEqual(Config().ollama_model, "")
        self.assertEqual(Config.from_env().ollama_model, "")
        # and the CLI hands that through, so the provider resolves the resident model
        with mock.patch.dict(os.environ, {"CLEMTOCK_SCRIPT_PROVIDER": "ollama"}):
            self.assertEqual(cli._pick_script_provider(Config.from_env()).model, "resident:30b")


class NoHardcodedTag(unittest.TestCase):
    def test_no_model_tag_in_code(self):
        tag = re.compile(r"""["'](?:qwen|llama|gemma|mistral|phi|lfm)[a-z0-9.]*:[0-9a-z.-]+["']""")
        for rel in ("clemtock/providers/ollama_script.py", "clemtock/config.py", "clemtock/cli.py"):
            code = [ln for ln in (BACKEND / rel).read_text().splitlines()
                    if not ln.lstrip().startswith("#")]
            self.assertEqual([ln for ln in code if tag.search(ln)], [], rel)


if __name__ == "__main__":
    unittest.main()
