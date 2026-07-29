from __future__ import annotations

from pathlib import Path

import sherpa_onnx

from .audio_utils import read_wav_channel, silence_stderr


class SherpaAsr:
    def __init__(self, config: dict):
        model = config["models"]["asr"]
        audio = config["audio"]
        self.input_channel = str(audio.get("input_channel", "mix"))
        self.input_gain = float(audio.get("asr_input_gain", audio.get("input_gain", 1.0)))
        self.suppress_stderr_warnings = bool(model.get("suppress_stderr_warnings", True))
        if self.suppress_stderr_warnings:
            with silence_stderr():
                self.recognizer = self._create_recognizer(model)
        else:
            self.recognizer = self._create_recognizer(model)

    def transcribe_wav(self, wav_path: str | Path) -> str:
        sample_rate, samples = read_wav_channel(wav_path, self.input_channel, self.input_gain)
        stream = self.recognizer.create_stream()
        stream.accept_waveform(sample_rate, samples)
        stream.input_finished()
        if self.suppress_stderr_warnings:
            with silence_stderr():
                while self.recognizer.is_ready(stream):
                    self.recognizer.decode_stream(stream)
                return self.recognizer.get_result(stream).strip()
        while self.recognizer.is_ready(stream):
            self.recognizer.decode_stream(stream)
        return self.recognizer.get_result(stream).strip()

    @staticmethod
    def _create_recognizer(model: dict):
        return sherpa_onnx.OnlineRecognizer.from_transducer(
            tokens=model["tokens"],
            encoder=model["encoder"],
            decoder=model["decoder"],
            joiner=model["joiner"],
            num_threads=int(model.get("num_threads", 2)),
            provider="cpu",
        )
