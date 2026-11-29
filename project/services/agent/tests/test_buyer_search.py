import asyncio
import json
import unittest
from unittest.mock import Mock

import httpx2 as httpx
from fastapi.testclient import TestClient

from project.services.agent.app import build_app
from project.services.agent.anthropic_messages import AnthropicMessages, ToolReply
from project.services.agent.executors import ExecutionFailure, RunMetrics, TransientFailure
from project.services.agent.tests.support import AgentCase


class BuyerSearchTests(AgentCase):
    def setUp(self):
        super().setUp()
        self.interpret = Mock(return_value=ToolReply({
            "requirements": {"town": "Example Town", "max_price": "5100000", "currency": "LKR",
                             "vehicle_access": "required"},
            "preferences": [{"property_type": "land"}],
        }, RunMetrics("fixture", 20, 8, 12)))
        self.result = {"items": [{"listing_id": str(self.listing), "vehicle_access_status": "unknown",
                                  "match_status": "needs_confirmation", "preference_outcomes": ["matched"]}],
                       "total": 1, "limit": 20, "offset": 0}
        self.property_status = 200
        prior = self.services.transport

        def serve(request):
            if request.url.path != "/published-listings":
                return prior.handle_request(request)
            self.calls.append(request)
            self.assertEqual(request.headers["authorization"], "Bearer owner")
            self.assertEqual(request.headers["x-estateflow-service-token"], "fixture-agent-property")
            self.assertEqual(dict(request.url.params), {
                "town": "Example Town", "currency": "LKR", "max_price": "5100000", "vehicle_access": "required",
                "preferences": '[{"property_type":"land"}]',
            })
            return httpx.Response(self.property_status, json=self.result)

        self.services.transport = httpx.MockTransport(serve)
        self.client = self.enterContext(TestClient(build_app(
            self.settings, self.authentication, self.services, self.interpret)))

    def submit_search(self, query="A fictional query", headers=None):
        return self.client.post("/buyer/search", json={"query": query},
                                headers=self.headers if headers is None else headers)

    def test_authenticated_search_uses_only_property_results_and_logs_usage(self):
        response = self.submit_search()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        result = response.json()
        self.assertEqual(result["status"], "results")
        self.assertEqual(result["results"], self.result)
        self.assertEqual(result["criteria"]["vehicle_access"], "required")
        self.assertEqual(result["criteria"]["town"], "Example Town")
        self.interpret.assert_called_once_with("A fictional query")
        run = self.row("SELECT * FROM agent.runs WHERE actor_account_id=%s", (self.owner,))
        self.assertEqual((run["workflow"], run["status"], run["job_id"]), ("buyer_agent", "succeeded", None))
        self.assertEqual((run["model_id"], run["provider_ms"], run["input_tokens"], run["output_tokens"]),
                         ("fixture", 12, 20, 8))
        self.assertNotIn("A fictional query", str(run))

    def test_refuses_unauthorized_or_oversized_input_before_inference(self):
        self.assertEqual(self.submit_search(headers={}).status_code, 401)
        wrong = self.headers | {"Authorization": "Bearer secret"}
        self.assertEqual(self.submit_search(headers=wrong).status_code, 401)
        for query in (" ", "sensitive " * 100):
            response = self.submit_search(query)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("sensitive", response.text)
        self.interpret.assert_not_called()

    def test_search_accepts_a_full_page_of_multibyte_public_descriptions(self):
        self.result = {
            "items": [{"listing_id": str(self.listing), "description": "අ" * 5000} for _ in range(20)],
            "total": 20, "limit": 20, "offset": 0,
        }
        response = self.submit_search()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()["results"]["items"]), 20)

    def test_clarifications_do_not_query_property(self):
        for data, reason in (({"clarification": "unsupported_criteria"}, "unsupported_criteria"),
                             ({}, "ambiguous_request")):
            self.interpret.return_value = ToolReply(data, RunMetrics("fixture", 1, 1, 0))
            result = self.submit_search()
            self.assertEqual(result.json(), {"status": "clarification", "reason": reason})
        self.assertEqual({call.url.path for call in self.calls}, {"/internal/accounts/resolve"})

    def test_invalid_model_output_and_dependency_failures_are_generic(self):
        valid = self.interpret.return_value
        for bad in ({"results": [{"listing_id": "made-up"}]}, {"requirements": {"max_price": 1}},
                    {"preferences": [{"min_bedrooms": True}]},
                    {"preferences": [{"town": "Test"}, {"town": "Test"}]}):
            self.interpret.return_value = ToolReply(bad, RunMetrics("fixture", 1, 1, 0))
            response = self.submit_search()
            self.assertEqual(response.status_code, 503)
            self.assertNotIn("made-up", response.text)
        self.assertNotIn("/published-listings", [call.url.path for call in self.calls])
        self.interpret.return_value = valid
        self.property_status = 502
        self.assertEqual(self.submit_search().status_code, 503)
        self.interpret.side_effect = TransientFailure("provider credentials")
        response = self.submit_search()
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("credentials", response.text)


class AnthropicTransportTests(unittest.TestCase):
    def test_forced_tool_validates_expected_block_and_reports_usage(self):
        def serve(request):
            self.assertEqual(str(request.url), "https://api.anthropic.com/v1/messages")
            body = json.loads(request.content)
            self.assertEqual(body["messages"], [{"role": "user", "content": "a fictional query"}])
            self.assertEqual(body["thinking"], {"type": "disabled"})
            self.assertEqual(body["tool_choice"], {"type": "tool", "name": "search", "disable_parallel_tool_use": True})
            return httpx.Response(200, json={
                "model": "configured",
                "stop_reason": "tool_use", "content": [{"type": "tool_use", "name": "search", "input": {"ok": True}}],
                "usage": {"input_tokens": 15, "output_tokens": 3},
            })

        provider = AnthropicMessages("fake", "configured", transport=httpx.MockTransport(serve))
        output = asyncio.run(provider.tool(
            system="instructions", text="a fictional query", name="search", schema={"type": "object"}))
        self.assertEqual(output.data, {"ok": True})
        self.assertEqual((output.metrics.model_id, output.metrics.input_tokens, output.metrics.output_tokens),
                         ("configured", 15, 3))

    def test_fails_closed_for_wrong_truncated_or_unavailable_provider(self):
        meta = {"model": "configured", "usage": {"input_tokens": 15, "output_tokens": 3}}
        for response in (httpx.Response(500), httpx.Response(200, text="not json"),
                         httpx.Response(200, json=meta | {"stop_reason": "max_tokens", "content": []}),
                         httpx.Response(200, json=meta | {"stop_reason": "tool_use",
                                                         "content": [{"type": "tool_use", "name": "other", "input": {}}]})):
            provider = AnthropicMessages("fake", "configured", transport=httpx.MockTransport(lambda _: response))
            with self.subTest(response=response), self.assertRaises(ExecutionFailure):
                asyncio.run(provider.tool(system="instructions", text="query", name="search", schema={}))

    def test_structured_strips_unsupported_array_and_numeric_bounds(self):
        from project.services.agent.seller_workflow import Selection as SellerSelection
        from project.services.agent.showcase_copy import Selection as ShowcaseSelection

        seen = []

        def serve(request):
            seen.append(json.loads(request.content)["output_config"]["format"]["schema"])
            return httpx.Response(200, json={
                "model": "configured", "stop_reason": "end_turn",
                "content": [{"type": "text", "text": "{}"}],
                "usage": {"input_tokens": 10, "output_tokens": 2},
            })

        provider = AnthropicMessages("fake", "configured", transport=httpx.MockTransport(serve))
        for model_cls in (SellerSelection, ShowcaseSelection):
            asyncio.run(provider.structured("sys", [{"type": "text", "text": "hi"}],
                                            model_cls.model_json_schema(), lambda: None))
        self.assertEqual(len(seen), 2)
        for schema in seen:
            text = json.dumps(schema)
            for forbidden in ('"maxItems"', '"minimum"', '"maximum"'):
                self.assertNotIn(forbidden, text)
