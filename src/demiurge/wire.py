"""Stateless text requests and response envelopes for the local API."""

import time
import uuid
from dataclasses import dataclass

from .client import Delta, ProviderError, Reply

PATHS = {
    "/v1/chat/completions": "chat",
    "/v1/responses": "responses",
    "/v1/messages": "messages",
}


@dataclass(frozen=True)
class Request:
    model: str
    messages: list[dict]
    max_tokens: int
    stream: bool
    stream_usage: bool


def bad(message: str) -> ProviderError:
    return ProviderError(message, 400)


def content_text(content: object, types: set[str]) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list) and content and all(
        isinstance(part, dict) and part.get("type") in types and isinstance(part.get("text"), str)
        for part in content
    ):
        return "".join(part["text"] for part in content)
    raise bad("Esta API local admite mensajes de texto.")


def parse_request(api: str, obj: object) -> Request:
    if not isinstance(obj, dict):
        raise bad("Envía un objeto JSON.")
    unsupported = {
        "tools", "tool_choice", "previous_response_id", "conversation", "response_format", "text",
        "background", "stop", "temperature", "top_p", "top_k", "stop_sequences", "thinking",
        "reasoning", "include", "modalities", "logprobs", "top_logprobs", "logit_bias",
        "presence_penalty", "frequency_penalty", "seed", "prediction", "service_tier",
    }
    for field in sorted(unsupported.intersection(obj)):
        if obj[field] is not None:
            raise bad(f"El parámetro {field} está fuera del modo de texto de Demiurge.")
    if obj.get("store") not in (None, False) or obj.get("n", 1) != 1:
        raise bad("Demiurge admite una respuesta por solicitud y sesiones sin estado.")

    model = obj.get("model", "demiurge/auto")
    if not isinstance(model, str) or not model:
        raise bad("Indica un modelo virtual de Demiurge.")
    stream = obj.get("stream", False)
    options = obj.get("stream_options") or {}
    if type(stream) is not bool or not isinstance(options, dict):
        raise bad("Usa un valor booleano para stream.")
    if api == "responses":
        cap = obj.get("max_output_tokens", 512)
        items = obj.get("input")
        if isinstance(items, str):
            items = [{"role": "user", "content": items}]
        instruction = obj.get("instructions")
        types = {"input_text", "output_text"}
    else:
        cap = obj.get("max_completion_tokens", obj.get("max_tokens", 512))
        items = obj.get("messages")
        instruction = obj.get("system") if api == "messages" else None
        types = {"text"}
    if type(cap) is not int or not 1 <= cap <= 2048:
        raise bad("El límite de salida debe estar entre 1 y 2048 tokens.")
    if not isinstance(items, list) or not 1 <= len(items) <= 100:
        raise bad("Incluye entre 1 y 100 mensajes de texto.")
    messages = []
    if instruction:
        messages.append({"role": "system", "content": content_text(instruction, {"text"})})
    for item in items:
        if not isinstance(item, dict) or item.get("type", "message") != "message" or item.get("tool_calls"):
            raise bad("Incluye únicamente mensajes de texto.")
        role = item.get("role")
        if role not in ("user", "assistant", "system", "developer"):
            raise bad("El rol del mensaje debe ser user, assistant, system o developer.")
        messages.append({
            "role": "system" if role == "developer" else role,
            "content": content_text(item.get("content"), types),
        })
    if not any(msg["role"] == "user" and msg["content"].strip() for msg in messages):
        raise bad("Incluye al menos un mensaje de usuario con texto.")
    if sum(len(msg["content"]) for msg in messages) > 32_000:
        raise bad("Reduce el contexto total a 32 000 caracteres.")
    return Request(model, messages, cap, stream, options.get("include_usage") is True)


def usage(reply: Reply, api: str) -> dict | None:
    input_tokens, output_tokens = reply.input_tokens, reply.output_tokens
    if input_tokens is None or output_tokens is None:
        return None
    if api == "chat":
        return {"prompt_tokens": input_tokens, "completion_tokens": output_tokens,
                "total_tokens": input_tokens + output_tokens}
    counts = {"input_tokens": input_tokens, "output_tokens": output_tokens}
    if api == "responses":
        counts["total_tokens"] = input_tokens + output_tokens
    return counts


def stop_reason(reason: str) -> str:
    return {"length": "max_tokens", "content_filter": "refusal"}.get(reason, "end_turn")


class Encoder:
    def __init__(self, api: str, model: str, stream_usage: bool = False):
        self.api = api
        prefix = {"chat": "chatcmpl-", "responses": "resp_", "messages": "msg_"}[api]
        self.id = prefix + uuid.uuid4().hex
        self.item_id = "msg_" + uuid.uuid4().hex
        self.created = int(time.time())
        self.model = model
        self.sequence = 0
        self.stream_usage = stream_usage

    def content(self, text: str) -> dict:
        return {"type": "output_text", "text": text, "annotations": []}

    def item(self, text: str, status: str) -> dict:
        content = [] if status == "in_progress" else [self.content(text)]
        return {"type": "message", "id": self.item_id, "role": "assistant", "status": status,
                "content": content}

    def message(self, reply: Reply | None) -> dict:
        return {
            "id": self.id, "type": "message", "role": "assistant", "model": self.model,
            "content": [{"type": "text", "text": reply.text}] if reply else [],
            "stop_reason": stop_reason(reply.finish_reason) if reply else None,
            "stop_sequence": None, "usage": usage(reply, "messages") if reply else
            {"input_tokens": 0, "output_tokens": 0},
        }

    def response(self, reply: Reply | None) -> dict:
        status = "in_progress" if reply is None else "completed"
        incomplete = None
        if reply is not None and reply.finish_reason != "stop":
            status = "incomplete"
            incomplete = {"reason": "max_output_tokens" if reply.finish_reason == "length" else "content_filter"}
        return {
            "id": self.id, "object": "response", "created_at": self.created, "status": status,
            "model": self.model, "output": [self.item(reply.text, status)] if reply else [],
            "error": None, "incomplete_details": incomplete, "usage": usage(reply, "responses") if reply else None,
            "parallel_tool_calls": False, "tool_choice": "none", "tools": [],
        }

    def base_chat(self, object_type: str) -> dict:
        return {"id": self.id, "object": object_type, "created": self.created, "model": self.model}

    def final_json(self, reply: Reply) -> dict:
        if self.api == "responses":
            return self.response(reply)
        if self.api == "messages":
            return self.message(reply)
        return {
            **self.base_chat("chat.completion"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": reply.text},
                         "finish_reason": reply.finish_reason}],
            "usage": usage(reply, "chat"),
        }

    def event(self, name: str, **fields) -> tuple[str, dict]:
        body = {"type": name, **fields}
        if self.api == "responses":
            body["sequence_number"] = self.sequence
            self.sequence += 1
        return name, body

    def chat_chunk(self, delta: dict, finish: str | None = None) -> tuple[None, dict]:
        body = self.base_chat("chat.completion.chunk")
        body["choices"] = [{"index": 0, "delta": delta, "finish_reason": finish}]
        if self.stream_usage:
            body["usage"] = None
        return None, body

    def start(self):
        if self.api == "chat":
            yield self.chat_chunk({"role": "assistant", "content": ""})
        elif self.api == "messages":
            yield self.event("message_start", message=self.message(None))
            yield self.event("content_block_start", index=0, content_block={"type": "text", "text": ""})
        else:
            yield self.event("response.created", response=self.response(None))
            yield self.event("response.in_progress", response=self.response(None))
            yield self.event("response.output_item.added", output_index=0, item=self.item("", "in_progress"))
            yield self.event("response.content_part.added", item_id=self.item_id, output_index=0, content_index=0,
                             part=self.content(""))

    def delta(self, delta: Delta):
        if self.api == "chat":
            return self.chat_chunk({"content": delta.text})
        if self.api == "messages":
            return self.event("content_block_delta", index=0, delta={"type": "text_delta", "text": delta.text})
        return self.event("response.output_text.delta", item_id=self.item_id, output_index=0, content_index=0,
                          delta=delta.text, logprobs=[])

    def finish(self, reply: Reply):
        if self.api == "chat":
            yield self.chat_chunk({}, reply.finish_reason)
            counts = usage(reply, self.api)
            if self.stream_usage and counts is not None:
                yield None, {**self.base_chat("chat.completion.chunk"), "choices": [], "usage": counts}
            yield None, "[DONE]"
        elif self.api == "messages":
            yield self.event("content_block_stop", index=0)
            yield self.event("message_delta", delta={"stop_reason": stop_reason(reply.finish_reason),
                                                    "stop_sequence": None}, usage=usage(reply, self.api))
            yield self.event("message_stop")
        else:
            fields = {"item_id": self.item_id, "output_index": 0, "content_index": 0}
            yield self.event("response.output_text.done", text=reply.text, logprobs=[], **fields)
            yield self.event("response.content_part.done", part=self.content(reply.text), **fields)
            response = self.response(reply)
            yield self.event("response.output_item.done", output_index=0, item=response["output"][0])
            yield self.event(f"response.{response['status']}", response=response)

    def stream_error(self, message: str):
        if self.api == "responses":
            return self.event("error", code="upstream_error", message=message, param=None)
        body = {"error": {"type": "api_error", "message": message}}
        if self.api == "messages":
            return self.event("error", **body)
        return None, body
