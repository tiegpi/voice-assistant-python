from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import numpy as np

from .audio_utils import pcm16_bytes_to_mono, samples_to_pcm16


class AudioRecorder:
    def __init__(self, config: dict):
        apply_mic_mixer_settings(config)
        audio = config["audio"]
        self.device = audio["mic_device"]
        self.sample_rate = int(audio["sample_rate"])
        self.channels = int(audio["channels"])

    def record_wav(self, out_path: str | Path, seconds: int) -> Path:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        cmd = ["arecord"]
        if self.device and str(self.device).lower() != "none":
            cmd += ["-D", self.device]
        cmd += [
            "-f",
            "S16_LE",
            "-r",
            str(self.sample_rate),
            "-c",
            str(self.channels),
            "-d",
            str(seconds),
            str(out),
        ]
        try:
            subprocess.run(cmd, check=True)
        except BaseException:
            out.unlink(missing_ok=True)
            raise
        return out


def apply_mic_mixer_settings(config: dict) -> None:
    audio = config["audio"]
    card = audio.get("mixer_card")
    gain = audio.get("capture_channel_gain")
    if card is None or gain is None:
        return
    for control in ("Left Channel", "Right Channel"):
        subprocess.run(
            ["amixer", "-c", str(card), "sset", control, str(gain)],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def wait_room_settle(config: dict, settle_ms: int = 800) -> None:
    """通过麦克风主动监听环境，直到房间连续安静 settle_ms 毫秒后才返回。

    用于播报唤醒回应后等待回声衰减，避免回声被后续录音采集。
    比固定 ``time.sleep()`` 更优：回声早衰减完就早返回，回声久就多等。
    """
    audio = config["audio"]
    device = audio["mic_device"]
    sample_rate = int(audio["sample_rate"])
    channels = int(audio["channels"])
    input_channel = str(audio.get("input_channel", "mix"))
    input_gain = float(audio.get("asr_input_gain", 1.0))
    energy_threshold = float(audio.get("vad_energy_threshold", 0.02))
    frame_duration_ms = float(audio.get("vad_frame_duration_ms", 30))

    frame_size = int(sample_rate * frame_duration_ms / 1000)
    frame_bytes = frame_size * channels * 2  # S16_LE
    settle_frames = int(settle_ms / frame_duration_ms)

    cmd = ["arecord"]
    if device and str(device).lower() != "none":
        cmd += ["-D", device]
    cmd += ["-f", "S16_LE", "-r", str(sample_rate), "-c", str(channels), "-t", "raw"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    assert proc.stdout is not None

    noise_floor = 0.0
    quiet_frames = 0
    try:
        while True:
            data = proc.stdout.read(frame_bytes)
            if not data or len(data) < frame_bytes:
                break
            samples = pcm16_bytes_to_mono(data, channels, input_channel, input_gain)
            energy = float(np.sqrt(np.mean(samples ** 2)))

            noise_floor = 0.95 * noise_floor + 0.05 * energy
            threshold = max(energy_threshold, noise_floor * 2.0)

            if energy <= threshold:
                quiet_frames += 1
                if quiet_frames >= settle_frames:
                    break
            else:
                quiet_frames = 0
    finally:
        proc.terminate()
        proc.wait(timeout=5)


class PcmSpeakerStream:
    def __init__(self, config: dict):
        audio = config["audio"]
        self.device = audio["speaker_device"]
        self.channels = int(audio.get("playback_channels", 2))
        self.sample_rate = int(audio.get("playback_sample_rate", 44100))
        self.mode = str(audio.get("playback_mode", "stereo_dup"))
        self.proc: subprocess.Popen | None = None

    def write_samples(self, sample_rate: int, samples: np.ndarray) -> None:
        if len(samples) == 0:
            return
        if self.proc is None:
            self._start()
        assert self.proc is not None and self.proc.stdin is not None
        pcm = samples_to_pcm16(
            samples,
            source_rate=sample_rate,
            target_rate=self.sample_rate,
            channels=self.channels,
            mode=self.mode,
        )
        self.proc.stdin.write(pcm)
        self.proc.stdin.flush()

    def close(self) -> None:
        if self.proc is None:
            return
        proc = self.proc
        self.proc = None
        if proc.stdin is not None:
            proc.stdin.close()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if proc.returncode not in (0, None):
            raise subprocess.CalledProcessError(proc.returncode, proc.args)

    def _start(self) -> None:
        cmd = ["aplay", "-q"]
        if self.device and str(self.device).lower() != "none":
            cmd += ["-D", self.device]
        cmd += [
            "-t",
            "raw",
            "-f",
            "S16_LE",
            "-r",
            str(self.sample_rate),
            "-c",
            str(self.channels),
        ]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)


class VadRecorder:
    """Energy-based VAD recorder. 持续监听麦克风，检测到人声后开始录制，
    在用户停顿超过 silence_timeout_ms 时自动结束录制。"""

    def __init__(self, config: dict):
        apply_mic_mixer_settings(config)
        audio = config["audio"]
        self.device = audio["mic_device"]
        self.sample_rate = int(audio["sample_rate"])
        self.channels = int(audio["channels"])
        self.input_channel = str(audio.get("input_channel", "mix"))
        self.input_gain = float(audio.get("asr_input_gain", 1.0))

        # VAD 参数
        self.silence_timeout_ms = int(audio.get("vad_silence_timeout_ms", 2000))
        self.min_record_ms = int(audio.get("vad_min_record_ms", 1000))
        self.max_record_ms = int(audio.get("vad_max_record_ms", 15000))
        self.energy_threshold = float(audio.get("vad_energy_threshold", 0.02))
        self.frame_duration_ms = float(audio.get("vad_frame_duration_ms", 30))

    def record_wav_vad(self, out_path: str | Path) -> Path:
        """持续录音，检测到人声后开始录制，在连续静音超过 silence_timeout_ms 后停止。

        ``presilence`` 沉降阶段确保启动时喇叭回声完全衰减才进入正常 VAD。

        Returns:
            录制的 WAV 文件路径。

        Raises:
            RuntimeError: 未检测到有效语音或录音过短。
        """
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)

        bytes_per_sample = 2  # S16_LE
        frame_size_samples = int(self.sample_rate * self.frame_duration_ms / 1000)
        frame_bytes = frame_size_samples * self.channels * bytes_per_sample

        silence_timeout_frames = int(self.silence_timeout_ms / self.frame_duration_ms)
        min_frames = int(self.min_record_ms / self.frame_duration_ms)
        max_frames = int(self.max_record_ms / self.frame_duration_ms)

        # ── 启动 arecord 管道 ────────────────────────────────────────────
        cmd = ["arecord"]
        if self.device and str(self.device).lower() != "none":
            cmd += ["-D", self.device]
        cmd += [
            "-f", "S16_LE",
            "-r", str(self.sample_rate),
            "-c", str(self.channels),
            "-t", "raw",
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        assert proc.stdout is not None

        # ── 状态机 ────────────────────────────────────────────────────────
        # presilence: 启动后等待房间回声衰减；只建噪声底噪，不触发语音
        # silence:    环境稳定，正常 VAD，等待用户开口
        # speech:     正在录制用户语音
        state = "presilence"
        audio_buffers: list[np.ndarray] = []
        frames_recorded = 0
        silence_frames = 0
        noise_floor = 0.0  # 自适应噪声底噪
        pre_speech: list[np.ndarray] = []  # 语音开始前缓存
        pre_speech_max = int(500 / self.frame_duration_ms)  # 缓存 500ms
        settle_quiet_frames = int(800 / self.frame_duration_ms)  # 沉降需要 800ms 连续静音

        try:
            while True:
                data = proc.stdout.read(frame_bytes)
                if not data or len(data) < frame_bytes:
                    break

                samples = pcm16_bytes_to_mono(
                    data, self.channels, self.input_channel, self.input_gain
                )
                energy = float(np.sqrt(np.mean(samples**2)))

                # ── presilence: 声学沉降 ──────────────────────────────────
                # 等待房间回声衰减完毕。连续 detect 到足够多的低能量帧后
                # 才认为环境稳定，进入正常 VAD。
                if state == "presilence":
                    noise_floor = 0.95 * noise_floor + 0.05 * energy
                    threshold = max(self.energy_threshold, noise_floor * 2.0)

                    if energy <= threshold:
                        silence_frames += 1
                        if silence_frames >= settle_quiet_frames:
                            # 环境已稳定，进入正常 VAD
                            silence_frames = 0
                            state = "silence"
                    else:
                        silence_frames = 0  # 仍有回声，重置计数器
                    # 缓存最近音频以备语音前导
                    pre_speech.append(samples)
                    if len(pre_speech) > pre_speech_max:
                        pre_speech.pop(0)
                    continue

                # ── silence: 正常 VAD 静音态 ──────────────────────────────
                if state == "silence":
                    noise_floor = 0.95 * noise_floor + 0.05 * energy
                    threshold = max(self.energy_threshold, noise_floor * 2.0)

                    if energy > threshold:
                        # 检测到人声，开始录制
                        state = "speech"
                        for buf in pre_speech:
                            audio_buffers.append(buf)
                            frames_recorded += 1
                        audio_buffers.append(samples)
                        frames_recorded += 1
                        silence_frames = 0
                    else:
                        pre_speech.append(samples)
                        if len(pre_speech) > pre_speech_max:
                            pre_speech.pop(0)
                    continue
                else:  # state == "speech"
                    audio_buffers.append(samples)
                    frames_recorded += 1

                    # 使用与 presilience/silence 一致的自适应阈值检测静音，
                    # 避免环境噪声稍大时固定阈值失效（noise_floor 为沉默时
                    # 估计的环境底噪，speech 期间不再更新）。
                    silence_threshold = max(self.energy_threshold, noise_floor * 2.0)
                    if energy < silence_threshold:
                        silence_frames += 1
                    else:
                        silence_frames = 0

                    # 连续静音超时 → 结束
                    if silence_frames >= silence_timeout_frames:
                        break
                    # 超过最大录制时长 → 结束
                    if frames_recorded >= max_frames:
                        break

            proc.terminate()
            proc.wait(timeout=5)
        except BaseException:
            proc.terminate()
            proc.wait(timeout=5)
            out.unlink(missing_ok=True)
            raise

        # ── 检查有效语音长度 ─────────────────────────────────────────────
        if frames_recorded < min_frames:
            raise RuntimeError(
                f"VAD recording too short: {frames_recorded} frames "
                f"(min {min_frames}), or no speech detected."
            )

        # ── 写入 WAV 文件 (单声道 16-bit PCM) ────────────────────────────
        audio = np.concatenate(audio_buffers)
        pcm_int16 = np.clip(audio * 32767.0, -32768.0, 32767.0).astype(np.int16)

        with wave.open(str(out), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(pcm_int16.tobytes())

        elapsed_secs = frames_recorded * self.frame_duration_ms / 1000
        print(
            f"[VAD] recording finished: {elapsed_secs:.1f}s, "
            f"noise_floor={noise_floor:.5f}, "
            f"silence_frames={silence_frames}, "
            f"saved to {out.name}",
            flush=True,
        )
        return out
