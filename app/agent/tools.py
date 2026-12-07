import json
from dataclasses import dataclass
from typing import Any, Callable

from .schema import validate

DEFAULT_MAX_RESULT_CHARS = 8000


class WriteToolNotAllowed(Exception):
    pass


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict
    handler: Callable[[dict], Any]
    read_only: bool = True


@dataclass(frozen=True)
class ToolOutcome:
    ok: bool
    content: str            # JSON text sent back to the model
    truncated: bool = False


class ToolRegistry:
    """Holds the tools the model may call.

    Safety property: the copilot is read-only. Registering a tool that is not
    marked read_only raises unless the caller explicitly opts in, so a prompt
    injection that reaches the model still cannot change any data.
    """

    def __init__(self, max_result_chars=DEFAULT_MAX_RESULT_CHARS):
        self._tools = {}
        self.max_result_chars = max_result_chars

    def register(self, spec, allow_write=False):
        if not spec.read_only and not allow_write:
            raise WriteToolNotAllowed(f"tool '{spec.name}' is not read-only")
        if spec.name in self._tools:
            raise ValueError(f"tool '{spec.name}' is already registered")
        self._tools[spec.name] = spec

    def anthropic_specs(self):
        return [{"name": t.name, "description": t.description, "input_schema": t.input_schema}
                for t in self._tools.values()]

    def execute(self, name, args):
        spec = self._tools.get(name)
        if spec is None:
            return ToolOutcome(False, json.dumps({"error": f"unknown tool '{name}'"}))

        problems = validate(args, spec.input_schema)
        if problems:
            return ToolOutcome(False, json.dumps({"error": "invalid arguments", "details": problems}))

        try:
            result = spec.handler(args)
        except Exception as exc:  # noqa: BLE001 - a failing tool must not crash the agent loop
            return ToolOutcome(False, json.dumps({"error": f"tool failed: {type(exc).__name__}"}))

        text = json.dumps(result, default=str)
        if len(text) > self.max_result_chars:
            marker = json.dumps({"truncated": True, "note": "result too large; narrow the query"})
            text = text[: self.max_result_chars - len(marker)] + marker
            return ToolOutcome(True, text, truncated=True)
        return ToolOutcome(True, text)
