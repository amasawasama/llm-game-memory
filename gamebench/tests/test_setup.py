"""The handoff packet must preserve the experiment and never call a model."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from gamebench.config import load, plan
from gamebench.setup import prepare


class SetupTests(unittest.TestCase):
    def test_packet_is_offline_and_preserves_matching_model_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "packet"
            with patch(
                "urllib.request.urlopen",
                side_effect=AssertionError("Network forbidden"),
            ):
                plans = prepare(
                    "openai", "example-model", out, reasoning_effort="medium"
                )
            self.assertEqual(
                [
                    plans[k]["evaluation_games"]
                    for k in ("smoke", "continual", "shared")
                ],
                [16, 960, 120],
            )
            configs = {k: load(out / f"{k}.json") for k in plans}
            self.assertEqual(configs["smoke"]["models"], configs["continual"]["models"])
            self.assertEqual(
                configs["shared"]["models"], configs["continual"]["models"]
            )
            self.assertEqual(configs["shared"]["conditions"], ["history"])
            self.assertEqual(configs["shared"]["history_lengths"], [5])
            self.assertTrue((out / "RUN.md").exists())
            self.assertFalse((out / "manifest.json").exists())
            self.assertNotIn("api_key", json.dumps(configs))
            with self.assertRaises(FileExistsError):
                prepare("openai", "example-model", out)

    def test_invalid_settings_do_not_leave_a_half_packet(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "packet"
            for provider, model, kwargs in [
                ("openai", "YOUR_MODEL", {}),
                ("gemini", "example", {"reasoning_effort": "medium"}),
                ("other", "example", {}),
            ]:
                with self.assertRaises(ValueError):
                    prepare(provider, model, out, **kwargs)
                self.assertFalse(out.exists())

    def test_non_openai_packet_does_not_inject_openai_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "packet"
            prepare("anthropic", "example-model", out)
            config = load(out / "shared.json")
            self.assertNotIn("options", config["models"]["candidate"])
            self.assertEqual(plan(config)["evaluation_games"], 120)
