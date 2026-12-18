"""The only file that knows about Gemini.

Everything else (models, tools, agent loop) uses our own neutral message format:

    text:        {"type": "text", "text": "..."}
    tool call:   {"type": "tool_use", "id": "...", "name": "...", "input": {...}}
    tool result: {"type": "tool_result", "tool_use_id": "...", "content": "<json>", "is_error": bool}

To change provider later, rewrite this file only.

Gemini 3+ gotcha: every function call comes with an encrypted "thought
signature". It MUST be sent back unchanged, in the same part, or the API
returns 400. We store it next to the block (base64) and put it back in
_to_contents(). A signature only works with the model that made it, so we
store the model name too and drop signatures from a different model.
"""

import base64
import json
import logging
import uuid
from dataclasses import dataclass, field

from django.conf import settings
from google import genai
from google.genai import types

logger = logging.getLogger(__name__)

GENERATED_ID = "gen_"  # ids we made ourselves (Gemini did not send one)
MAX_OUTPUT_TOKENS = 4096  # thinking tokens count here too, so keep it generous


@dataclass
class Reply:
    blocks: list = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0


def get_client():
    if not settings.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not set.")
    return genai.Client(
        api_key=settings.GEMINI_API_KEY,
        http_options=types.HttpOptions(
            timeout=60_000,  # milliseconds
            retry_options=types.HttpRetryOptions(attempts=3),
        ),
    )


def generate(client, *, model, system, tools, history):
    level = (getattr(settings, "ASSISTANT_THINKING_LEVEL", "") or "").upper()
    config = types.GenerateContentConfig(
        system_instruction=system,
        tools=[types.Tool(function_declarations=_declarations(tools))],
        max_output_tokens=MAX_OUTPUT_TOKENS,
        # We run the loop ourselves, so every step is saved and limited.
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        thinking_config=types.ThinkingConfig(thinking_level=level) if level else None,
    )
    response = client.models.generate_content(
        model=model, contents=_to_contents(history, model), config=config
    )
    return _parse(response, model)


def _declarations(tools):
    return [
        types.FunctionDeclaration(
            name=t["name"],
            description=t["description"],
            parameters_json_schema=_strip(t["input_schema"]),
        )
        for t in tools
    ]


def _strip(schema):
    """Remove additionalProperties. tools.run_tool() already rejects extra
    arguments on the server, so nothing is lost."""
    if isinstance(schema, dict):
        return {k: _strip(v) for k, v in schema.items() if k != "additionalProperties"}
    if isinstance(schema, list):
        return [_strip(v) for v in schema]
    return schema


def _native_id(call_id):
    return None if call_id.startswith(GENERATED_ID) else call_id


def _to_contents(history, model):
    names = {}  # tool call id -> function name (a result must be sent with its name)
    contents = []
    for message in history:
        role = "model" if message["role"] == "assistant" else "user"
        if isinstance(message["content"], str):
            contents.append(
                types.Content(role=role, parts=[types.Part(text=message["content"])])
            )
            continue

        parts = []
        for block in message["content"]:
            kind = block["type"]
            if kind == "text":
                part = types.Part(text=block["text"])
            elif kind == "tool_use":
                names[block["id"]] = block["name"]
                part = types.Part(
                    function_call=types.FunctionCall(
                        id=_native_id(block["id"]),
                        name=block["name"],
                        args=block["input"],
                    )
                )
            elif kind == "tool_result":
                data = json.loads(block["content"])
                part = types.Part(
                    function_response=types.FunctionResponse(
                        id=_native_id(block["tool_use_id"]),
                        name=names[block["tool_use_id"]],
                        # Gemini convention: "output" on success, "error" on failure.
                        response=data if block.get("is_error") else {"output": data},
                    )
                )
            else:
                continue

            if block.get("thought_signature") and block.get("model") == model:
                part.thought_signature = base64.b64decode(block["thought_signature"])
            parts.append(part)
        contents.append(types.Content(role=role, parts=parts))
    return contents





def _parse(response, model):
    candidate = response.candidates[0] if response.candidates else None
    parts = (candidate.content.parts or []) if candidate and candidate.content else []

    blocks = []
    for part in parts:
        if part.thought:
            continue
        if part.function_call:
            call = part.function_call
            block = {
                "type": "tool_use",
                "id": call.id or f"{GENERATED_ID}{uuid.uuid4().hex[:12]}",
                "name": call.name,
                "input": dict(call.args or {}),
            }
        elif part.text:
            block = {"type": "text", "text": part.text}
        else:
            continue
        if part.thought_signature:
            block["thought_signature"] = base64.b64encode(
                part.thought_signature
            ).decode()
            block["model"] = model
        blocks.append(block)

    if not blocks:
        # Blocked, malformed call or empty answer. The agent shows a safe fallback.
        logger.warning(
            "Gemini returned no usable parts (finish_reason=%s, feedback=%s)",
            getattr(candidate, "finish_reason", None),
            getattr(response, "prompt_feedback", None),
        )

    usage = response.usage_metadata
    return Reply(
        blocks=blocks,
        input_tokens=(usage.prompt_token_count or 0) if usage else 0,
        output_tokens=(
            ((usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0))
            if usage
            else 0
        ),
    )
