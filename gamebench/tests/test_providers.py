import io
import json
import os
import unittest
from unittest.mock import patch
from gamebench.models.http import APIModel, ProviderError
from gamebench.stats import normalized_usage


class Response(io.BytesIO):
    headers = {"x-request-id": "test-request"}


class ProviderTest(unittest.TestCase):
    def test_three_api_contracts_without_network(self):
        responses = {
            "openai": {
                "model": "test",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": '{"action_id":"call"}'}
                        ],
                    }
                ],
                "usage": {"input_tokens": 10},
            },
            "openai_chat": {
                "choices": [{"message": {"content": '{"action_id":"call"}'}}]
            },
            "anthropic": {
                "content": [
                    {"type": "thinking", "thinking": "private"},
                    {"type": "text", "text": '{"action_id":"call"}'},
                ]
            },
            "gemini": {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"thought": True, "text": "private"},
                                {"text": '{"action_id":"call"}'},
                            ]
                        }
                    }
                ]
            },
        }
        with patch.dict(os.environ, {"TEST_KEY": "not-real"}):
            for provider, response in responses.items():
                client = APIModel(
                    {"provider": provider, "model": "test", "api_key_env": "TEST_KEY"}
                )
                with patch(
                    "gamebench.models.http.urlopen",
                    return_value=Response(json.dumps(response).encode()),
                ) as mock:
                    result = client.generate(
                        "rules", {"previous_games": []}, purpose="action", seed=1
                    )
                    self.assertEqual(json.loads(result.text), {"action_id": "call"})
                    request = mock.call_args.args[0]
                    body = json.loads(request.data)
                    for forbidden in ("tools", "conversation", "previous_response_id"):
                        self.assertNotIn(forbidden, body)
                    self.assertNotIn("not-real", request.full_url)

    def test_missing_credentials_fail_without_network(self):
        with patch.dict(os.environ, {}, clear=True):
            client = APIModel(
                {"provider": "openai", "model": "test", "api_key_env": "ABSENT_KEY"}
            )
            with patch("gamebench.models.http.urlopen") as mock:
                with self.assertRaises(ProviderError):
                    client.generate("", {}, purpose="action", seed=1)
                mock.assert_not_called()

    def test_usage_keeps_reasoning_separate_without_double_counting(self):
        u = normalized_usage(
            {
                "input_tokens": 10,
                "output_tokens": 20,
                "total_tokens": 30,
                "output_tokens_details": {"reasoning_tokens": 15},
            }
        )
        self.assertEqual(u["total_tokens"], 30)
        self.assertEqual(u["reasoning_tokens"], 15)
        u = normalized_usage(
            {"input_tokens": 10, "cache_read_input_tokens": 30, "output_tokens": 5}
        )
        self.assertEqual(u["input_tokens"], 40)
        self.assertEqual(u["total_tokens"], 45)

    def test_gemini_cost_includes_billed_thinking_once(self):
        u = normalized_usage(
            {
                "promptTokenCount": 10,
                "candidatesTokenCount": 5,
                "thoughtsTokenCount": 100,
                "totalTokenCount": 115,
            }
        )
        self.assertEqual(u["output_tokens"], 105)
        self.assertEqual(u["reasoning_tokens"], 100)
        self.assertEqual(u["total_tokens"], 115)


if __name__ == "__main__":
    unittest.main()
