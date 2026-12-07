"""Scripted stand-ins for the model and the Anthropic SDK."""
from types import SimpleNamespace

from app.agent.llm import LLMResponse


def text(t):
    return {"type": "text", "text": t}


def tool_use(id_, name, **args):
    return {"type": "tool_use", "id": id_, "name": name, "input": args}


class ScriptedLLM:
    """Returns pre-written responses in order and records what it was sent."""

    def __init__(self, *responses):
        self._responses = list(responses)
        self.calls = []

    def create(self, *, system, messages, tools, max_tokens):
        self.calls.append({"system": system, "messages": list(messages),
                           "tools": tools, "max_tokens": max_tokens})
        return self._responses.pop(0)


def response(blocks, stop="end_turn", inp=100, out=50):
    return LLMResponse(blocks=blocks, stop_reason=stop, input_tokens=inp, output_tokens=out)


class FakeSDK:
    """Mimics anthropic.Anthropic().messages.create"""

    def __init__(self, content=None, stop_reason="end_turn", usage=(10, 5), error=None):
        self._content, self._stop, self._usage, self._error = content or [], stop_reason, usage, error
        self.requests = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        if self._error:
            raise self._error
        return SimpleNamespace(
            content=self._content, stop_reason=self._stop,
            usage=SimpleNamespace(input_tokens=self._usage[0], output_tokens=self._usage[1]))


def sdk_text(t):
    return SimpleNamespace(type="text", text=t)


def sdk_tool(id_, name, **args):
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=args)
