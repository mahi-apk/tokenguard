"""The AI services. The model's name decides which one is used.

gemini-*      Google's free tier (GEMINI_API_KEY)
claude-*      Anthropic, paid (ANTHROPIC_API_KEY)
other names   a model running on this computer in Ollama

Each model is called with (system, tools, messages) and returns
(content blocks, stop reason, token usage).
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta"
OLLAMA_URL = "http://localhost:11434/v1"
LOCAL_TIMEOUT = 1800  # seconds allowed for one step of a local model
GEMINI_GAP = 5  # seconds between requests; the free limit is 15 a minute


class Stop(Exception):
    """The run can't go on now. Finished work is already saved."""


class ContextFull(Exception):
    """The conversation no longer fits in the model's context window."""


def connect(name):
    if name.startswith("claude-"):
        return Claude(name, _key("ANTHROPIC_API_KEY"))
    if name.startswith("gemini-"):
        return Gemini(name, _key("GEMINI_API_KEY"))
    return ChatAPI(name)


def _key(variable):
    value = os.environ.get(variable, "").strip()
    if not value:
        raise SystemExit(f"Set {variable} first. The README shows how. `check` works without it.")
    return value


class Claude:
    free = False

    def __init__(self, model, key):
        try:
            import anthropic
        except ImportError:
            raise SystemExit("Claude models need one more package: pip install anthropic") from None
        self.model = model
        self.client = anthropic.Anthropic(api_key=key, max_retries=5)

    def __call__(self, system, tools, messages):
        # Mark the newest message for caching, so earlier turns are billed at the cache rate.
        *head, last = messages
        blocks = [dict(b) for b in last["content"]]
        blocks[-1]["cache_control"] = {"type": "ephemeral"}
        r = self.client.messages.create(
            model=self.model, max_tokens=8000, system=system, tools=tools,
            messages=[*head, {"role": last["role"], "content": blocks}])
        u = r.usage
        usage = {"input": u.input_tokens, "cache_write": u.cache_creation_input_tokens or 0,
                 "cache_read": u.cache_read_input_tokens or 0, "output": u.output_tokens}
        return [b.model_dump(exclude_none=True) for b in r.content], r.stop_reason, usage


class Gemini:
    """Google's own API, on the free tier."""
    free = True

    def __init__(self, model, key):
        self.model = model
        self.http = Http(f"{GEMINI_URL}/models/{model}:generateContent", {"x-goog-api-key": key}, GEMINI_GAP)

    def __call__(self, system, tools, messages):
        reply = self.http.post({
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": _to_gemini(messages),
            "tools": [{"functionDeclarations": [_gemini_tool(t) for t in tools]}],
            "generationConfig": {"maxOutputTokens": 8000}})
        candidate = (reply.get("candidates") or [{}])[0]
        turn = candidate.get("content") or {}
        # The turn goes back unchanged next time: Gemini signs its tool calls
        # and expects to see the signatures again.
        content = [{"type": "raw", "message": turn}]
        for i, part in enumerate(turn.get("parts") or []):
            call = part.get("functionCall")
            if call:
                content.append({"type": "tool_use", "id": call.get("id") or f"call_{len(messages)}_{i}",
                                "name": call["name"], "input": call.get("args") or {}})
        u = reply.get("usageMetadata") or {}
        cached = u.get("cachedContentTokenCount") or 0
        usage = {"input": (u.get("promptTokenCount") or 0) - cached, "cache_write": 0, "cache_read": cached,
                 "output": (u.get("candidatesTokenCount") or 0) + (u.get("thoughtsTokenCount") or 0)}
        stop = "tool_use" if len(content) > 1 else candidate.get("finishReason") or "no_answer"
        return content, stop, usage


def _gemini_tool(tool):
    out = {"name": tool["name"], "description": tool["description"]}
    if tool["input_schema"]["properties"]:
        out["parameters"] = {k: v for k, v in tool["input_schema"].items() if v}
    return out


def _to_gemini(messages):
    contents, calls = [], {}
    for m in messages:
        raw = next((b["message"] for b in m["content"] if b["type"] == "raw"), None)
        if raw is not None:
            contents.append(raw)
            real = {p["functionCall"].get("id") for p in raw["parts"] if "functionCall" in p}
            calls = {b["id"]: (b["name"], b["id"] in real) for b in m["content"] if b["type"] == "tool_use"}
            continue
        parts = []
        for b in m["content"]:
            if b["type"] == "text":
                parts.append({"text": b["text"]})
            else:
                name, has_id = calls[b["tool_use_id"]]
                answer = {"name": name, "response": {"result": b["content"]}}
                parts.append({"functionResponse": {**({"id": b["tool_use_id"]} if has_id else {}), **answer}})
        contents.append({"role": "user", "parts": parts})
    return contents


class ChatAPI:
    """Ollama, through its OpenAI-style chat API."""
    free = True

    def __init__(self, model):
        self.model = model
        self.http = Http(OLLAMA_URL + "/chat/completions", {}, 0, LOCAL_TIMEOUT)
        # Long hidden reasoning can take many minutes per step without a graphics card.
        self.options = {"max_tokens": 3000, "reasoning_effort": "none"}

    def __call__(self, system, tools, messages):
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, *_to_chat(messages)],
            "tools": [{"type": "function", "function": {
                "name": t["name"], "description": t["description"],
                "parameters": t["input_schema"]}} for t in tools]}
        try:
            reply = self.http.post(body | self.options)
        except Stop as e:
            if "reasoning_effort" not in self.options or not re.search(r"think|reasoning", str(e), re.I):
                raise
            del self.options["reasoning_effort"]  # this model has no such setting
            reply = self.http.post(body | self.options)
        choice = reply["choices"][0]
        message = choice.get("message") or {}
        content = [{"type": "raw", "message": message}]
        for i, call in enumerate(message.get("tool_calls") or []):
            call["id"] = call.get("id") or f"call_{len(messages)}_{i}"
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
            except ValueError:
                args = None
            content.append({"type": "tool_use", "id": call["id"], "name": call["function"]["name"],
                            "input": args if isinstance(args, dict) else {"invalid_json": True}})
        u = reply.get("usage") or {}
        cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        prompt = u.get("prompt_tokens") or 0
        # total - prompt also counts hidden thinking tokens, which are billed as output.
        output = max(u.get("completion_tokens") or 0, (u.get("total_tokens") or 0) - prompt)
        usage = {"input": prompt - cached, "cache_write": 0, "cache_read": cached, "output": output}
        stop = "tool_use" if len(content) > 1 else choice.get("finish_reason") or "stop"
        return content, stop, usage


class Http:
    """Posts JSON, keeps a gap between requests, and waits out temporary refusals."""

    def __init__(self, url, headers, gap, timeout=900):
        self.url, self.headers, self.gap, self.last = url, headers, gap, float("-inf")
        self.timeout = timeout

    def post(self, body):
        data = json.dumps(body).encode()
        headers = {"Content-Type": "application/json", **self.headers}
        for attempt in range(8):
            time.sleep(max(0, self.last + self.gap - time.monotonic()))
            self.last = time.monotonic()
            wait = min(60, 5 * 2 ** attempt)
            try:
                request = urllib.request.Request(self.url, data, headers)
                with urllib.request.urlopen(request, timeout=self.timeout) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                text = e.read().decode("utf-8", "replace")
                if e.code == 429 and re.search(r"per.?day", text, re.I):
                    raise Stop("Today's free limit is used up. Run the same command tomorrow "
                               "to carry on.") from None
                if e.code == 400 and re.search(r"context length|token count.{0,40}exceeds", text, re.I):
                    raise ContextFull from None
                if e.code != 429 and e.code < 500:
                    raise Stop(f"The service refused the request ({e.code}): {text[:600]}") from None
                asked = re.search(r'retryDelay"?:\s*"(\d+)', text)
                wait = int(asked.group(1)) + 1 if asked else wait
                print(f"  service busy or per-minute limit reached ({e.code}); waiting {wait}s", flush=True)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if self.url.startswith(OLLAMA_URL):
                    if "timed out" in str(e):
                        raise Stop(f"Ollama is running, but one step took over {self.timeout // 60} minutes. "
                                   "The model is too slow for this task on this computer.") from None
                    raise Stop(f"Can't get an answer from Ollama. Is it running? ({e})") from None
                print(f"  connection problem ({e}); waiting {wait}s", flush=True)
            time.sleep(wait)
        raise Stop("The service kept refusing requests. Wait a while, then run the same command again.")


def _to_chat(messages):
    for m in messages:
        for b in m["content"]:
            if b["type"] == "raw":
                yield b["message"]
            elif b["type"] == "text":
                yield {"role": m["role"], "content": b["text"]}
            elif b["type"] == "tool_result":
                yield {"role": "tool", "tool_call_id": b["tool_use_id"], "content": b["content"]}
