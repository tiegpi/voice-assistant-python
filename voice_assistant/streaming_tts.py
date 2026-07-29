from __future__ import annotations

import datetime
import queue
import threading
import time
from typing import Optional

from .audio_io import PcmSpeakerStream
from .text_clean import sanitize_tts_text
from .tts import SherpaTts


class StreamingTtsPlayer:
    def __init__(self, config: dict, sherpa_tts: SherpaTts | None = None):
        self.config = config
        self.max_chars = int(config["models"]["tts"].get("stream_max_speak_chars", 220))
        self._pre_loaded_tts = sherpa_tts
        self._queue: queue.Queue[Optional[str]] = queue.Queue()
        self._pcm_queue: queue.Queue[Optional[tuple[int, int, bytes]]] = queue.Queue(
            maxsize=int(config["models"]["tts"].get("stream_buffer_queue_size", 4))
        )
        self._error: BaseException | None = None

        self._synth_thread = threading.Thread(target=self._synth_loop, name="tts-synth", daemon=True)
        self._play_thread = threading.Thread(target=self._play_loop, name="tts-play", daemon=True)
        self._synth_thread.start()
        self._play_thread.start()

    def enqueue(self, text: str) -> None:
        if self._error is not None:
            raise RuntimeError("streaming TTS worker failed") from self._error
        cleaned = sanitize_tts_text(text, max_chars=self.max_chars, fallback=None)
        if cleaned:
            qsize = self._queue.qsize()
            print(
                f"[{datetime.datetime.now():%H:%M:%S.%f}] [TTS-text] ← enqueue | "
                f"qsize={qsize} | textsize={len(cleaned)} | "
                f"\"{cleaned[:40]}{'…' if len(cleaned) > 40 else ''}\"",
                flush=True,
            )
            self._queue.put((time.monotonic(), cleaned))

    def close(self) -> None:
        self._queue.put(None)
        self._synth_thread.join()
        self._pcm_queue.put(None)
        self._play_thread.join()
        if self._error is not None:
            raise RuntimeError("streaming TTS worker failed") from self._error

    # ── 线程1: TTS 合成（text → PCM）───────────────────────────────────────

    def _synth_loop(self) -> None:
        tts: SherpaTts | None = self._pre_loaded_tts
        t_program = time.monotonic()
        try:
            while True:
                item = self._queue.get()
                if item is None:
                    break
                enq_ts, text = item
                wait_time = time.monotonic() - enq_ts
                if tts is None:
                    tts = SherpaTts(self.config)

                t0 = time.monotonic()
                sample_rate, samples = tts.synthesize_samples(text)
                t1 = time.monotonic()

                audio_secs = len(samples) / sample_rate
                synth_secs = t1 - t0
                rtf = synth_secs / audio_secs if audio_secs > 0 else 0
                cum = t1 - t_program
                print(
                    f"[{datetime.datetime.now():%H:%M:%S.%f}] [TTS-synth] "
                    f"wait={wait_time:.2f}s | synth={synth_secs:.2f}s "
                    f"= {audio_secs:.1f}s audio | "
                    f"RTF={rtf:.2f} | 累计 {cum:.1f}s | "
                    f"\"{text[:40]}{'…' if len(text) > 40 else ''}\"",
                    flush=True,
                )

                self._pcm_queue.put((sample_rate, len(samples), samples))
        except BaseException as exc:
            self._error = exc
        finally:
            self._pcm_queue.put(None)

    # ── 线程2: 写 PCM → aplay ─────────────────────────────────────────────

    def _play_loop(self) -> None:
        speaker = PcmSpeakerStream(self.config)
        t0 = time.monotonic()
        try:
            while True:
                item = self._pcm_queue.get()
                if item is None:
                    break
                sample_rate, n_frames, samples = item
                t_write = time.monotonic()
                speaker.write_samples(sample_rate, samples)
                t_done = time.monotonic()
                audio_secs = n_frames / sample_rate
                write_secs = t_done - t_write
                cum = t_done - t0
                print(
                    f"[{datetime.datetime.now():%H:%M:%S.%f}] [TTS-play] "
                    f"write={write_secs:.2f}s = {audio_secs:.1f}s audio | "
                    f"累计 {cum:.1f}s",
                    flush=True,
                )
        except BaseException as exc:
            if self._error is None:
                self._error = exc
        finally:
            speaker.close()
