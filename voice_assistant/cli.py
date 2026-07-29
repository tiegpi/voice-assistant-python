from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import load_config
from .orchestrator import VoiceAssistant
from .streaming_tts import StreamingTtsPlayer


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="本地中文语音问答助手（纯语音，无摄像头/视觉功能）")
    parser.add_argument("--config", default=None, help="Path to YAML config")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("record", help="录制一段临时指令 WAV")
    p.add_argument("--seconds", type=int, default=None)
    p.add_argument("--out", default=None)

    p = sub.add_parser("stt", help="转写 WAV 文件为文本")
    p.add_argument("wav")

    p = sub.add_parser("tts-stream", help="合成文本并通过喇叭流式播放 PCM")
    p.add_argument("text")

    p = sub.add_parser("wake", help="等待唤醒词")
    p.add_argument("--mode", choices=("kws", "stt"), default="kws")
    p.add_argument("--timeout", type=int, default=None)

    p = sub.add_parser("kws-file", help="在 WAV 文件中检测唤醒词")
    p.add_argument("wav")

    p = sub.add_parser("ask", help="以文本形式向 LLM 提问")
    p.add_argument("text")
    p.add_argument("--no-speak", action="store_true")
    p.add_argument("--no-play", action="store_true")

    p = sub.add_parser("once", help="完整流程：录音 → STT → LLM → TTS → 播放")
    p.add_argument("--seconds", type=int, default=None)
    p.add_argument("--no-speak", action="store_true")
    p.add_argument("--no-play", action="store_true")
    p.add_argument("--vad", action="store_true", default=None, help="启用 VAD 动态检测语音结束（替代固定时长录制）")

    p = sub.add_parser("listen", help="等待唤醒词，然后执行一轮指令")
    p.add_argument("--wake-mode", choices=("kws", "stt"), default="kws")
    p.add_argument("--wake-timeout", type=int, default=None)
    p.add_argument("--seconds", type=int, default=None)
    p.add_argument("--no-speak", action="store_true")
    p.add_argument("--no-play", action="store_true")
    p.add_argument("--vad", action="store_true", default=None, help="启用 VAD 动态检测语音结束（替代固定时长录制）")

    p = sub.add_parser("listen-forever", help="常驻模式：持续等待唤醒词并执行指令")
    p.add_argument("--wake-mode", choices=("kws", "stt"), default="kws")
    p.add_argument("--wake-timeout", type=int, default=None)
    p.add_argument("--seconds", type=int, default=None)
    p.add_argument("--no-speak", action="store_true")
    p.add_argument("--no-play", action="store_true")
    p.add_argument("--vad", action="store_true", default=None, help="启用 VAD 动态检测语音结束（替代固定时长录制）")

    sub.add_parser("cleanup", help="清理临时文件")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    assistant = VoiceAssistant(load_config(args.config))

    try:
        _run_command(args, assistant)
    except KeyboardInterrupt:
        now = __import__("datetime").datetime.now()
        print(f"[{now:%Y-%m-%d %H:%M:%S}] 已收到 Ctrl+C，中断当前流程并退出。", file=sys.stderr)
        raise SystemExit(130) from None


def _run_command(args: argparse.Namespace, assistant: VoiceAssistant) -> None:
    if args.cmd == "record":
        out = Path(args.out) if args.out else assistant.temp_dir / "command.wav"
        wav = assistant.record_command(args.seconds)
        if out != wav:
            out.parent.mkdir(parents=True, exist_ok=True)
            wav.replace(out)
            wav = out
        print(wav)
    elif args.cmd == "stt":
        print(assistant.transcribe_wav(args.wav))
    elif args.cmd == "tts-stream":
        player = StreamingTtsPlayer(assistant.config)
        try:
            player.enqueue(args.text)
        finally:
            player.close()
    elif args.cmd == "wake":
        print(assistant.wait_for_wake(mode=args.mode, timeout=args.timeout))
    elif args.cmd == "kws-file":
        print(assistant.detect_wake_wav(args.wav))
    elif args.cmd == "ask":
        answer = assistant.run_once_from_text(
            args.text,
            speak=not args.no_speak,
            play=not args.no_play,
        )
        print(answer)
    elif args.cmd == "once":
        answer = assistant.run_once_from_microphone(
            seconds=args.seconds,
            speak=not args.no_speak,
            play=not args.no_play,
            use_vad=args.vad,
        )
        print(answer)
    elif args.cmd == "listen":
        answer = assistant.listen_once(
            wake_mode=args.wake_mode,
            wake_timeout=args.wake_timeout,
            seconds=args.seconds,
            speak=not args.no_speak,
            play=not args.no_play,
            use_vad=args.vad,
        )
        print(answer)
    elif args.cmd == "listen-forever":
        assistant.listen_forever(
            wake_mode=args.wake_mode,
            wake_timeout=args.wake_timeout,
            seconds=args.seconds,
            speak=not args.no_speak,
            play=not args.no_play,
            use_vad=args.vad,
        )
    elif args.cmd == "cleanup":
        assistant.cleanup_temp()


if __name__ == "__main__":
    main()
