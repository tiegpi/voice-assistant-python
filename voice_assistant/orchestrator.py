from __future__ import annotations

import datetime
import shutil
import sys
from pathlib import Path

from .asr import SherpaAsr
from .audio_io import AudioRecorder, PcmSpeakerStream, VadRecorder, wait_room_settle
from .llm_runner import LlmRunner
from .streaming_tts import StreamingTtsPlayer
from .tts import SherpaTts
from .wake import SherpaKeywordWake, SttKeywordWake


class VoiceAssistant:
    """纯语音问答助手：唤醒 → 录音 → ASR → LLM → 流式 TTS → 播放，不含摄像头或视觉功能。"""

    @staticmethod
    def _log(msg: str) -> None:
        print(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)

    @staticmethod
    def _log_err(msg: str) -> None:
        print(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", file=sys.stderr, flush=True)

    def __init__(self, config: dict):
        self.config = config
        self.temp_dir = Path(config["paths"]["temp_dir"])
        self.temp_dir.mkdir(parents=True, exist_ok=True)

        # ── 预初始化各 AI 模型，减少首次调用时的加载延迟 ────────────────
        self._log("正在加载 ASR 模型...")
        self.asr = SherpaAsr(self.config)
        self._log("正在加载 KWS 模型...")
        self.kws = SherpaKeywordWake(self.config)
        self._log("正在加载 TTS 模型...")
        self.tts = SherpaTts(self.config)
        self._log("正在初始化 LLM runner...")
        self.llm = LlmRunner(self.config)
        self._log("所有模型加载完成，等待唤醒词...")

    def transcribe_wav(self, wav_path: str | Path) -> str:
        return self.asr.transcribe_wav(wav_path)

    def record_command(self, seconds: int | None = None, *, use_vad: bool | None = None) -> Path:
        out = self.temp_dir / "command.wav"
        out.unlink(missing_ok=True)

        if use_vad is None:
            use_vad = bool(self.config["audio"].get("vad_enabled", False))

        if use_vad:
            self._log("🎤 请说话（VAD 自动检测语音起止）...")
            try:
                return VadRecorder(self.config).record_wav_vad(out)
            except RuntimeError as exc:
                self._log_err(f"VAD 录制失败: {exc}")
                self._log("⏱️ 回退到固定时长录制...")
                seconds = seconds or int(self.config["audio"]["command_seconds"])
                return AudioRecorder(self.config).record_wav(out, seconds)

        seconds = seconds or int(self.config["audio"]["command_seconds"])
        return AudioRecorder(self.config).record_wav(out, seconds)

    def wait_for_wake(self, mode: str = "kws", timeout: int | None = None) -> str:
        if mode == "stt":
            return SttKeywordWake(self.config, self.temp_dir).wait(timeout=timeout)
        return self.kws.wait(timeout=timeout)

    def detect_wake_wav(self, wav_path: str | Path) -> str:
        return self.kws.detect_wav(wav_path)

    def ask_llm(self, text: str, on_sentence=None) -> str:
        self._log("正在调用 LLM，请等待模型回答...")
        if on_sentence is not None:
            return self.llm.ask_stream(text, on_sentence=on_sentence)
        return self.llm.ask(text)

    def _play_wake_ack(self) -> None:
        """唤醒后通过喇叭播放语音回应。"""
        ack_text = str(self.config["models"]["tts"].get("wake_ack_text", "")).strip()
        if not ack_text:
            return
        self._log(f"🔊 播报唤醒回应: \"{ack_text}\"")
        speaker = PcmSpeakerStream(self.config)
        try:
            sample_rate, samples = self.tts.synthesize_samples(ack_text)
            speaker.write_samples(sample_rate, samples)
        finally:
            speaker.close()
        # 主动等待房间回声衰减完毕，避免喇叭音频被麦克风采集。
        # 会根据实际回声持续时间自适应等待，不在安静时浪费时间。
        wait_room_settle(self.config)
        self._log(f"请说话。。。")

    def run_once_from_text(
        self,
        text: str,
        *,
        speak: bool = True,
        play: bool = True,
    ) -> str:
        if speak and play:
            self._log("将使用流式 TTS：LLM 每生成一句就直接写入喇叭 PCM 播放。")
            player = StreamingTtsPlayer(self.config, sherpa_tts=self.tts)
            try:
                ack_text = str(self.config["models"]["tts"].get("ack_text", "")).strip()
                if ack_text:
                    player.enqueue(ack_text)
                return self.ask_llm(text, on_sentence=player.enqueue)
            finally:
                player.close()
        return self.ask_llm(text)

    def run_once_from_microphone(
        self,
        seconds: int | None = None,
        *,
        speak: bool = True,
        play: bool = True,
        use_vad: bool | None = None,
    ) -> str:
        command_wav = self.record_command(seconds, use_vad=use_vad)
        try:
            text = self.transcribe_wav(command_wav)
        finally:
            command_wav.unlink(missing_ok=True)
            print('after transcribe')
        if not text:
            raise RuntimeError("STT produced empty text")
        self._log(f"识别文本：{text}")
        return self.run_once_from_text(text, speak=speak, play=play)

    def listen_once(
        self,
        *,
        wake_mode: str = "kws",
        wake_timeout: int | None = None,
        seconds: int | None = None,
        speak: bool = True,
        play: bool = True,
        use_vad: bool | None = None,
    ) -> str:
        keyword = self.wait_for_wake(mode=wake_mode, timeout=wake_timeout)
        self._log(f"✋ 唤醒词: {keyword}")
        # 播报唤醒语音回应
        self._play_wake_ack()
        return self.run_once_from_microphone(
            seconds=seconds, speak=speak, play=play, use_vad=use_vad
        )

    def listen_forever(
        self,
        *,
        wake_mode: str = "kws",
        wake_timeout: int | None = None,
        seconds: int | None = None,
        speak: bool = True,
        play: bool = True,
        use_vad: bool | None = None,
    ) -> None:
        round_idx = 0
        while True:
            round_idx += 1
            try:
                self._log(f"等待唤醒词，第 {round_idx} 轮。")
                answer = self.listen_once(
                    wake_mode=wake_mode,
                    wake_timeout=wake_timeout,
                    seconds=seconds,
                    speak=speak,
                    play=play,
                    use_vad=use_vad,
                )
                self._log(f"LLM 回答：{answer}")
                self._log("本轮结束，继续等待唤醒词。")
            except KeyboardInterrupt:
                raise
            except Exception as exc:
                self._log_err(f"本轮失败，继续等待唤醒词：{exc}")
                self.cleanup_temp()

    def cleanup_temp(self) -> None:
        if self.config["models"]["kws"].get("debug", False):
            return
        if self.temp_dir.exists():
            shutil.rmtree(self.temp_dir)
        self.temp_dir.mkdir(parents=True, exist_ok=True)
