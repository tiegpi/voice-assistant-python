from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Callable

import pexpect
from pexpect.exceptions import EOF, TIMEOUT, ExceptionPexpect

import httpx


class LlmRunner:
    FAKE_RESPONSE = (
        "这是一个测试回答。验证语音助手的全流程是否通畅。"
        "如果能够顺利听到这段话，说明录音、语音识别、文本处理和语音合成环节都工作正常。"
        "现在可以开始使用真正的 AI 模型了。"
    )

    def __init__(self, config: dict):
        self.config = config
        self.rkllm_dir = Path(config["paths"]["rkllm_dir"])
        self.llm_cfg = config["llm"]
        self.mode = self.llm_cfg.get("mode", "local")
        self.local_cfg = self.llm_cfg.get("local", {})
        self.cloud_cfg = self.llm_cfg.get("cloud", {})

    def ask(self, text: str) -> str:
        if self.mode == "fake":
            return self._fake_answer()
        if self.mode == "cloud":
            return self._cloud_ask(text)
        return self._local_ask(text)

    def ask_stream(self, text: str, on_sentence: Callable[[str], None]) -> str:
        if self.mode == "fake":
            return self._fake_stream_answer(on_sentence)
        if self.mode == "cloud":
            return self._cloud_stream_ask(text, on_sentence)
        return self._local_stream_ask(text, on_sentence)

    def _local_ask(self, text: str) -> str:
        child = self._spawn()
        try:
            self._expect(child, "user:", int(self.local_cfg.get("load_timeout", 300)), "initial user prompt")
            child.sendline(text)
            self._expect(child, "robot:", 60, "robot answer prefix")
            self._expect(child, "user:", int(self.local_cfg.get("reply_timeout", 300)), "next user prompt")
            answer = child.before.strip()
            child.sendline("exit")
            return self._clean_answer(answer)
        finally:
            self._close_child(child)

    def _local_stream_ask(self, text: str, on_sentence: Callable[[str], None]) -> str:
        child = self._spawn()
        sentence_buffer = _SentenceBuffer(
            on_sentence=on_sentence,
            soft_limit=int(self.llm_cfg.get("stream_sentence_chars", 80)),
            hard_limit=int(self.llm_cfg.get("stream_sentence_hard_chars", 140)),
        )
        answer_parts: list[str] = []
        pending = ""
        try:
            self._expect(child, "user:", int(self.local_cfg.get("load_timeout", 300)), "initial user prompt")
            child.sendline(text)
            self._expect(child, "robot:", 60, "robot answer prefix")

            timeout = int(self.local_cfg.get("reply_timeout", 300))
            deadline = time.monotonic() + timeout
            while True:
                if time.monotonic() > deadline:
                    tail = pending[-2000:]
                    raise RuntimeError(f"LLM demo did not reach next user prompt; last output:\n{tail}")
                try:
                    chunk = child.read_nonblocking(size=256, timeout=1)
                except TIMEOUT:
                    continue
                except EOF:
                    break
                if not chunk:
                    continue
                deadline = time.monotonic() + timeout
                pending += chunk
                prompt_idx = pending.find("user:")
                if prompt_idx >= 0:
                    before_prompt = pending[:prompt_idx]
                    if before_prompt:
                        answer_parts.append(before_prompt)
                        sentence_buffer.feed(before_prompt)
                    pending = ""
                    break
                if len(pending) > 8:
                    safe_text = pending[:-8]
                    answer_parts.append(safe_text)
                    sentence_buffer.feed(safe_text)
                    pending = pending[-8:]

            if pending:
                answer_parts.append(pending)
                sentence_buffer.feed(pending)
            sentence_buffer.finish()
            child.sendline("exit")
            return self._clean_answer("".join(answer_parts))
        finally:
            self._close_child(child)

    def _spawn(self) -> pexpect.spawn:
        env = os.environ.copy()
        current_ld = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = f"{self.rkllm_dir}:{current_ld}" if current_ld else str(self.rkllm_dir)
        env.setdefault("RKLLM_LOG_LEVEL", "1")

        launch = self.rkllm_dir / self.local_cfg["llm_launch"]
        model = self.rkllm_dir / self.local_cfg["llm_model"]

        args = [
            str(launch),
            str(model),
            str(self.local_cfg["max_new_tokens"]),
            str(self.local_cfg["max_context_len"]),
            str(self.local_cfg["rknn_core_num"]),
        ]
        return pexpect.spawn(
            args[0],
            args[1:],
            cwd=str(self.rkllm_dir),
            env=env,
            encoding="utf-8",
            codec_errors="ignore",
            timeout=int(self.local_cfg.get("load_timeout", 300)),
        )

    @staticmethod
    def _close_child(child: pexpect.spawn) -> None:
        try:
            child.close(force=True)
        except ExceptionPexpect:
            pass

    @staticmethod
    def _expect(child: pexpect.spawn, pattern: str, timeout: int, label: str) -> None:
        try:
            child.expect(pattern, timeout=timeout)
        except (TIMEOUT, EOF) as exc:
            tail = child.before[-2000:] if isinstance(child.before, str) else repr(child.before)
            raise RuntimeError(f"LLM demo did not reach {label}; last output:\n{tail}") from exc

    @staticmethod
    def _clean_answer(answer: str) -> str:
        lines = []
        for line in answer.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped == "robot:" or stripped == "user:":
                continue
            if stripped.startswith("I rkllm:"):
                continue
            if set(stripped) <= {"-"}:
                continue
            lines.append(stripped)
        return "\n".join(lines).strip()

    def _fake_answer(self) -> str:
        return self.llm_cfg.get("fake_response", self.FAKE_RESPONSE)

    def _fake_stream_answer(self, on_sentence: Callable[[str], None]) -> str:
        response = self._fake_answer()
        for chunk in re.split(r"(?<=[。！？!?])", response):
            text = chunk.strip()
            if text:
                on_sentence(text)
        return response

    # ── cloud (OpenAI-compatible API, raw HTTP) ──────────────────────────────

    def _cloud_build_payload(self, text: str, stream: bool) -> dict:
        cloud = self.cloud_cfg
        messages: list[dict] = [{"role": "user", "content": text}]
        payload: dict = {
            "model": cloud.get("model", "deepseek-v4-flash"),
            "max_tokens": int(cloud.get("max_tokens", 2048)),
            "messages": messages,
            "stream": stream,
        }
        if cloud.get("system_prompt"):
            payload["system"] = cloud["system_prompt"]
        temp = cloud.get("temperature")
        if temp is not None:
            payload["temperature"] = float(temp)
        return payload

    def _cloud_headers(self) -> dict[str, str]:
        cloud = self.cloud_cfg
        api_key_env = cloud.get("api_key_env", "DEEPSEEK_API_KEY")
        api_key = os.environ.get(api_key_env)
        if not api_key:
            raise RuntimeError(
                f"cloud mode: environment variable {api_key_env} is not set"
            )
        return {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }

    def _cloud_url(self) -> str:
        base = self.cloud_cfg.get("api_base", "https://api.deepseek.com/anthropic")
        base = base.rstrip("/")
        if base.endswith("/v1/messages"):
            return base
        return base + "/v1/messages"

    def _cloud_ask(self, text: str) -> str:
        payload = self._cloud_build_payload(text, stream=False)
        headers = self._cloud_headers()
        url = self._cloud_url()
        with httpx.Client(timeout=60) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            parts = [block["text"] for block in data.get("content", []) if block.get("type") == "text"]
            return "".join(parts)

    def _cloud_stream_ask(
        self, text: str, on_sentence: Callable[[str], None]
    ) -> str:
        payload = self._cloud_build_payload(text, stream=True)
        headers = self._cloud_headers()
        url = self._cloud_url()

        sentence_buffer = _SentenceBuffer(
            on_sentence=on_sentence,
            soft_limit=int(self.llm_cfg.get("stream_sentence_chars", 80)),
            hard_limit=int(self.llm_cfg.get("stream_sentence_hard_chars", 140)),
        )
        full_text: list[str] = []

        with httpx.Client(timeout=120) as client:
            with client.stream("POST", url, headers=headers, json=payload) as resp:
                resp.raise_for_status()
                event_type = ""
                for line in resp.iter_lines():
                    line = line.strip()
                    if not line:
                        continue
                    if line.startswith("event: "):
                        event_type = line[7:]
                        continue
                    if line.startswith("data: "):
                        data_str = line[6:]
                        if event_type == "content_block_delta":
                            try:
                                evt = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue
                            delta = evt.get("delta", {})
                            if delta.get("type") == "text_delta":
                                text_chunk = delta.get("text", "")
                                if text_chunk:
                                    full_text.append(text_chunk)
                                    sentence_buffer.feed(text_chunk)
        sentence_buffer.finish()
        return "".join(full_text)


class _SentenceBuffer:
    _END = set("。！？!?；;\n")
    _SOFT_END = set("，,、 ")

    def __init__(self, on_sentence: Callable[[str], None], soft_limit: int, hard_limit: int):
        self.on_sentence = on_sentence
        self.soft_limit = soft_limit
        self.hard_limit = hard_limit
        self.buffer = ""

    def feed(self, text: str) -> None:
        text = _strip_ansi(text.replace("\r", ""))
        for char in text:
            self.buffer += char
            if char in self._END:
                self._emit()
            elif len(self.buffer) >= self.soft_limit and char in self._SOFT_END:
                self._emit()
            elif len(self.buffer) >= self.hard_limit:
                self._emit()

    def finish(self) -> None:
        self._emit()

    def _emit(self) -> None:
        text = self.buffer.strip()
        self.buffer = ""
        if not text:
            return
        if text in {"robot:", "user:"}:
            return
        if text.startswith("I rkllm:"):
            return
        if _is_runtime_log_fragment(text):
            return
        self.on_sentence(text)


def _strip_ansi(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)


def _is_runtime_log_fragment(text: str) -> bool:
    lower = text.lower()
    if "per second" in lower or "tokens" in lower:
        return True
    if "rkllm" in lower or "rknn" in lower:
        return True
    return bool(re.search(r"[A-Za-z]", text) and not re.search(r"[一-鿿]", text))
