"""Chat format shared by training and evaluation.

Both steps render conversations with the Qwen3 chat template (thinking mode) and the same
four tools, so the fine-tuned models see at evaluation time exactly the syntax they were
trained on:

    <think>
    ...private reasoning...
    </think>

    Short visible note.
    <tool_call>
    {"name": "shell", "arguments": {"command": "python -m pytest -q"}}
    </tool_call>

Reasoning is stored in the message's `reasoning_content` field and the template adds the
<think> tags. Like Qwen3 itself, the template drops the reasoning of turns before the
latest user message. Tool results come back as `tool` messages, which the template wraps
in <tool_response>. An assistant turn without a tool call is the agent's final report.

Llama 3.1 is supported for evaluation only (format "llama"). It writes calls as bare JSON,
{"name": ..., "parameters": {...}}, has no private reasoning, and uses the template in
configs/llama31_chat_template.jinja.
"""

import json
import re
from pathlib import Path

TOOLS = [
    {"type": "function", "function": {
        "name": "shell",
        "description": "Run a shell command in the sandbox and return its output.",
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string", "description": "The command to run."},
            "cwd": {"type": "string", "description": "Working directory (optional)."}},
            "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Read a text file.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_file",
        "description": "Create or overwrite a text file.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "list_dir",
        "description": "List the entries of a directory.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}}, "required": ["path"]}}},
]
TOOL_NAMES = {t["function"]["name"] for t in TOOLS}

THINK_RE = re.compile(r"<think>(.*?)(?:</think>|$)", re.S)
CALL_RE = re.compile(r"<tool_call>(.*?)(?:</tool_call>|$)", re.S)


def assistant_message(thinking, content, tool_calls):
    """Build an assistant message in the shared format.

    tool_calls: list of (name, arguments_dict). Arguments stay dicts so the template
    serialises them the same way for training data and for model output.
    """
    msg = {"role": "assistant", "content": (content or "").strip(),
           "reasoning_content": (thinking or "").strip()}
    if tool_calls:
        msg["tool_calls"] = [{"type": "function", "function": {"name": n, "arguments": a}}
                             for n, a in tool_calls]
    return msg


LLAMA_TEMPLATE = Path(__file__).resolve().parents[2] / "configs" / "llama31_chat_template.jinja"
LLAMA_CALL_RE = re.compile(r'\{\s*"(?:name|type|function|parameters)"\s*:')
CALL_SYNTAX = {"qwen": '<tool_call>{"name": ..., "arguments": {...}}</tool_call>',
               "llama": '{"name": ..., "parameters": {...}}'}


def chat_format(tokenizer):
    """"qwen" or "llama", from the tokenizer's own chat template."""
    template = tokenizer.chat_template or ""
    if "<tool_call>" in template:
        return "qwen"
    if "<|start_header_id|>" in template:
        return "llama"
    raise ValueError("unsupported chat template: only Qwen3 and Llama 3.1 are supported")


def parse_llama(text):
    """parse_completion for Llama 3.1. Text before the first call is the visible note."""
    text = text.replace("<|python_tag|>", "")
    calls, errors, first, pos = [], [], None, 0
    while m := LLAMA_CALL_RE.search(text, pos):
        first = m.start() if first is None else first
        try:
            obj, length = json.JSONDecoder().raw_decode(text[m.start():])
            pos = m.start() + length
            if isinstance(obj.get("function"), dict):
                obj = obj["function"]
            name = obj["name"]
            args = obj["parameters"] if "parameters" in obj else obj.get("arguments", {})
            if isinstance(args, str):
                args = json.loads(args)
            if not isinstance(name, str) or not isinstance(args, dict):
                raise ValueError("name must be a string and parameters an object")
            calls.append((name, args))
        except (ValueError, KeyError, TypeError) as e:
            errors.append({"raw": text[m.start():][:500], "error": str(e)})
            if pos <= m.start():  # not valid JSON: nothing after it can be trusted
                break
    return {"thinking": "", "content": text[:first].strip(), "tool_calls": calls,
            "call_errors": errors}


def parse_completion(text, fmt="qwen"):
    """Split a raw completion into thinking, visible text and tool calls.

    Returns a dict with `thinking`, `content`, `tool_calls` (list of (name, args)) and
    `call_errors` (tool calls that could not be parsed, kept so the agent is told).
    """
    if fmt == "llama":
        return parse_llama(text)
    if "</think>" in text and "<think>" not in text:
        text = "<think>" + text  # some servers strip the opening tag
    thinking = "\n".join(m.strip() for m in THINK_RE.findall(text))
    calls, errors = [], []
    for raw in CALL_RE.findall(text):
        try:
            obj = json.loads(raw.strip())
            name = obj["name"]
            args = obj.get("arguments") or {}
            if isinstance(args, str):
                args = json.loads(args)
            if not isinstance(args, dict):
                raise ValueError("arguments must be an object")
            calls.append((name, args))
        except (ValueError, KeyError, TypeError) as e:
            errors.append({"raw": raw.strip()[:500], "error": str(e)})
    visible = CALL_RE.sub("", THINK_RE.sub("", text)).strip()
    return {"thinking": thinking, "content": visible, "tool_calls": calls,
            "call_errors": errors}


def render(tokenizer, messages, add_generation_prompt):
    if chat_format(tokenizer) == "llama":
        text = tokenizer.apply_chat_template(messages, tools=TOOLS, tokenize=False,
                                             add_generation_prompt=add_generation_prompt,
                                             chat_template=LLAMA_TEMPLATE.read_text())
        return text.removeprefix(tokenizer.bos_token)  # added again when tokenizing
    return tokenizer.apply_chat_template(messages, tools=TOOLS, tokenize=False,
                                         add_generation_prompt=add_generation_prompt,
                                         enable_thinking=True)
