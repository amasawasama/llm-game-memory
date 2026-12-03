import tempfile
import unittest
from pathlib import Path

from gamebench.common import Reply
from gamebench.config import validate
from gamebench.replies import parse_action, single_object as parse_reply
from gamebench.runner import Runner
from gamebench.stats import normalized_usage
from gamebench.storage import read_rows


class RepliesTest(unittest.TestCase):
    def test_bare_and_fenced_json_are_strict(self):
        self.assertEqual(parse_reply('{"action_id":"call"}'), ({"action_id": "call"}, True))
        self.assertEqual(
            parse_reply('```json\n{"action_id":"call"}\n```'), ({"action_id": "call"}, True)
        )

    def test_single_object_inside_prose_is_extracted_not_strict(self):
        text = 'With a J, checking is standard.\n\n{"action_id":"check"}'
        self.assertEqual(parse_reply(text), ({"action_id": "check"}, False))
        self.assertEqual(parse_action(text, ["check", "bet"]), ("check", False))
        self.assertEqual(parse_action('{"action_id":"bet"}', ["check", "bet"]), ("bet", True))

    def test_ambiguous_or_missing_objects_stay_invalid(self):
        for text in (
            "I will call.",
            'Either {"action_id":"fold"} or {"action_id":"call"}',
            '{"action_id":"call"} {"action_id":"call"}',
            '["call"]',
            '"call"',
            "",
        ):
            with self.assertRaises(ValueError, msg=text):
                parse_reply(text)

    def test_extracted_object_must_still_name_a_legal_action(self):
        with self.assertRaises(ValueError):
            parse_action('Raising.\n\n{"action_id":"raise"}', ["check", "bet"])
        with self.assertRaises(ValueError):
            parse_action('I check.\n\n{"move":"check"}', ["check", "bet"])

    def test_prose_wrapped_legal_action_is_played_and_counted(self):
        class Chatty:
            def generate(self, system, payload, **kw):
                legal = payload["current_game"]["legal_actions"]
                return Reply(f'Reasoning first.\n\n{{"action_id":"{legal[0]}"}}')

        c = validate(
            {
                "games": ["leduc"],
                "models": {"one": {"provider": "local", "model": "random"}},
                "opponents": {"low": {"kind": "style", "bluff": 0.1, "support_target": 0.85}},
                "conditions": ["history"],
                "sequences": 1,
                "games_per_sequence": 2,
                "bootstrap_samples": 10,
            }
        )
        with tempfile.TemporaryDirectory() as root:
            runner = Runner(c, Path(root) / "chatty")
            runner.clients["one"] = Chatty()
            runner.run()
            rows = read_rows(Path(root) / "chatty" / "games.jsonl")
        self.assertEqual(len(rows), 4)
        for row in rows:
            self.assertEqual(row["status"], "ok")
            self.assertEqual(row["extracted_replies"], row["decisions"])

    def test_anthropic_thinking_tokens_are_reported_without_double_counting(self):
        u = normalized_usage(
            {
                "input_tokens": 650,
                "output_tokens": 200,
                "output_tokens_details": {"thinking_tokens": 187},
            }
        )
        self.assertEqual(u["reasoning_tokens"], 187)
        self.assertEqual(u["output_tokens"], 200)
        self.assertEqual(u["total_tokens"], 850)


if __name__ == "__main__":
    unittest.main()
