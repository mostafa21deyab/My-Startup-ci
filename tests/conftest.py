"""Shared test helpers. Test modules import them by name (`from conftest import FakeChatModel`)."""

import json

from embodiq.local_model import LocalModelError


class FakeChatModel:
    """A fake local model at the writer seam: the same `chat` a `LocalModel` offers (incident explanations, follow-up
    answers, the bake-off). It answers each request with `reply(view)`, the view being the prompt's JSON (the
    evidence pack, or a question and the pack); by default `reply` is `answer(view)`. With `error` set, every request
    fails as a runtime that does not answer. Each request is kept in `requests` ({messages, tools, schema,
    max_tokens})."""
    served_name, title = "fake-writer", "Fake local model (tests)"

    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.requests = answer, error, []

    @property
    def schemas(self):
        return [request["schema"] for request in self.requests]

    def reply(self, view):
        return self.answer(view)

    def chat(self, messages, *, timeout, tools=None, schema=None, max_tokens=2400):
        self.requests.append({"messages": messages, "tools": tools, "schema": schema, "max_tokens": max_tokens})
        if self.error:
            raise LocalModelError(self.error)
        result = self.reply(json.loads(messages[-1]["content"]))
        return {"content": result if isinstance(result, str) else json.dumps(result, ensure_ascii=False),
                "tool_calls": [], "finish_reason": "stop"}
