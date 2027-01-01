from io import BytesIO
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from emberbound import classifier, engine


class ClassifierTests(unittest.TestCase):
    def setUp(self):
        self.state = engine.initial_state("2026-01-01T12:00:00Z")
        self.state["activity_examples"] = [
            {"id": "example-40", "text": "Translated a page", "template_id": "language", "tier": "substantial"}
        ]
        self.environ = {"OPENROUTER_API_KEY": "openrouter-test-key", "TYPESAFE_API_KEY": "jev-test-key"}

    def plan(self, provider="openrouter", text="Read a chapter\nBaked cookies", **fields):
        return classifier.prepare_batch(
            {"text": text, "provider": provider, "confirm_destination": True, **fields},
            self.state, environ=self.environ,
        )

    def test_local_split_and_exact_user_example(self):
        with patch.object(classifier, "_post_json") as post:
            preview = classifier.preview_batch({"text": "  Read a chapter  \r\n \r\nTRANSLATED a page\n  Folded  towels  "},
                                               self.state, environ={})
        self.assertEqual(preview["provider"], "local")
        rows = [(row["text"], row["template_id"], row["tier"]) for row in preview["rows"]]
        self.assertEqual(rows, [("Read a chapter", "reading", "standard"),
                                ("TRANSLATED a page", "language", "substantial"),
                                ("Folded  towels", "other", None)])
        post.assert_not_called()

    def test_input_limits_and_consent_before_network(self):
        with patch.object(classifier, "_post_json") as post:
            for text in ("  \n  ", "a\n" * 41, "a" * 2001):
                with self.subTest(text_length=len(text)), self.assertRaises(ValueError):
                    classifier.preview_batch({"text": text}, self.state, environ={})
            with self.assertRaisesRegex(ValueError, "Confirm the external destination"):
                self.plan(confirm_destination="true")
            self.environ = {}
            with self.assertRaisesRegex(ValueError, "Configure the OpenRouter API key"):
                self.plan()
        post.assert_not_called()

    def test_provider_metadata_hides_credentials(self):
        options = {provider["id"]: provider for provider in classifier.providers(environ=self.environ)}
        self.assertEqual(options["openrouter"]["model"], "openrouter/free")
        self.assertEqual(options["jev"]["destination"], "api.typesafe.ai")
        self.assertTrue(options["openrouter"]["configured"])
        self.assertTrue(options["jev"]["configured"])
        self.assertNotIn("test-key", json.dumps(options))
        unconfigured = classifier.providers(environ={})
        self.assertEqual([item["configured"] for item in unconfigured], [True, False, False])

    def test_openrouter_payload_and_unsupported_labels(self):
        batch = self.plan(model="some/selected-model")
        body = json.loads(batch.request.body)
        data = json.loads(body["messages"][1]["content"])
        self.assertEqual(batch.request.url, classifier.OPENROUTER_URL)
        self.assertEqual(batch.request.headers["Authorization"], "Bearer openrouter-test-key")
        self.assertEqual(body["model"], "some/selected-model")
        self.assertEqual(data["examples"], [{"text": "Translated a page", "template_id": "language", "tier": "substantial"}])
        self.assertNotIn("test-key", repr(batch.request))
        self.assertNotIn("test-key", batch.request.body.decode())
        preview = classifier.complete_batch(batch, self.chat_response([
            {"index": 1, "template_id": "made_up", "tier": ["invalid"], "text": "Rewrite my wording"},
            {"index": 0, "template_id": "reading", "tier": "small", "xp": 99999},
        ]))
        self.assertEqual([(row["text"], row["template_id"], row["tier"], row["reason"]) for row in preview["rows"]], [
            ("Read a chapter", "reading", "small", None),
            ("Baked cookies", "other", None, classifier.CATEGORY_REVIEW),
        ])
        self.assertEqual(preview["rows"][0]["proposal"]["source"], "model")
        self.assertEqual(preview["rows"][0]["proposal"]["provider"], "openrouter")
        self.assertEqual(preview["rows"][0]["proposal"]["model"], "some/selected-model")

    def test_missing_duplicate_and_noninteger_indexes_are_rejected(self):
        batch = self.plan()
        for indexes in ([0], [0, 0], [True, 0]):
            with self.subTest(indexes=indexes), self.assertRaisesRegex(classifier.ProviderError, "incomplete"):
                classifier.complete_batch(batch, self.chat_response([{"index": index} for index in indexes]))

    def test_jev_native_choices_and_abstention(self):
        batch = self.plan("jev")
        body = json.loads(batch.request.body)
        self.assertEqual(batch.request.url, classifier.JEV_URL)
        self.assertEqual(body["model"], "jev-latest")
        self.assertIn("reading", body["questions"]["category_0"]["criteria"])
        self.assertIn("unknown", body["questions"]["effort_1"]["criteria"])
        self.assertEqual(body["state"]["examples"][0]["tier"], "substantial")
        answers = {key: {"type": "choice", "choice": choice, "confidence": confidence}
                   for key, (choice, confidence) in {
                       "category_0": ("reading", 0.9), "effort_0": ("standard", 0.4),
                       "category_1": ("nutrition", 0.4), "effort_1": ("small", 0.95),
                   }.items()}
        preview = classifier.complete_batch(batch, {"answers": answers})
        self.assertEqual([(row["template_id"], row["tier"]) for row in preview["rows"]],
                         [("reading", None), ("other", "small")])

    def test_network_errors_omit_key_and_upstream_details(self):
        batch = self.plan()
        for status in (302, 401, 429):
            exception = HTTPError(classifier.OPENROUTER_URL, status, "openrouter-test-key", {}, None)
            with self.subTest(status=status), patch.object(classifier, "build_opener") as opener:
                opener.return_value.open.side_effect = exception
                with self.assertRaises(classifier.ProviderError) as failure:
                    classifier._post_json(batch)
                self.assertNotIn("test-key", str(failure.exception))
                self.assertIsInstance(opener.call_args.args[0], classifier._NoRedirect)

    def test_remote_preview_posts_and_parses_bounded_json(self):
        payload = {"text": "Read a chapter", "provider": "openrouter", "confirm_destination": True}
        response = self.chat_response([{"index": 0, "template_id": "reading", "tier": "small"}])
        with patch.object(classifier, "build_opener") as opener:
            opener.return_value.open.return_value = BytesIO(json.dumps(response).encode())
            result = classifier.preview_batch(payload, self.state, environ=self.environ)
            request = opener.return_value.open.call_args.args[0]
            self.assertEqual(request.get_method(), "POST")
            self.assertEqual(request.get_header("Authorization"), "Bearer openrouter-test-key")
            self.assertEqual(result["rows"][0]["tier"], "small")
            opener.return_value.open.return_value = BytesIO(b" " * (classifier.RESPONSE_LIMIT + 1))
            with self.assertRaises(classifier.ProviderError):
                classifier.preview_batch(payload, self.state, environ=self.environ)

    @staticmethod
    def chat_response(rows):
        return {"choices": [{"message": {"content": json.dumps({"rows": rows})}}]}


if __name__ == "__main__":
    unittest.main()
