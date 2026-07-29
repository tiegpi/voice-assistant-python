# 本地中文语音问答助手

这是一个运行在 LubanCat 本机上的纯语音中文问答助手。它可以常驻监听唤醒词，在听到"鲁班猫"后录制一段中文指令，将语音转为文本后交给本地 Qwen LLM，再把模型回答按句流式合成为语音，通过外接喇叭播放。

整个链路完全本地运行，不依赖云端 STT、TTS 或大模型 API。

## 项目基座

本项目面向 RK3588 平台运行，当前部署在 LubanCat 本机环境中，核心推理依赖板端 NPU/RKLLM 运行时和本地 sherpa-onnx 语音模型。

当前基于的主要模型和运行资产：

- Qwen3 LLM 模型：`qwen3-vl-2b-instruct_w8a8_rk3588.rkllm`
- RKLLM runtime：`librkllmrt.so`
- 中文唤醒词 KWS：`models/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20/`
- 中文语音识别 STT：`models/sherpa-onnx-conformer-zh-stateless2-2023-05-23/`
- 中文语音合成 TTS 声学模型：`models/matcha-icefall-zh-baker/model-steps-3.onnx`
- TTS 声码器：`models/vocos-22khz-univ.onnx`

## 演示视频

[![基于鲁班猫（RK3588）的语音问答助手](assets/demo-cover-play.jpg)](https://b23.tv/mCNu8GP)

[点击封面观看：基于鲁班猫（RK3588）的语音问答助手](https://b23.tv/mCNu8GP)

## 公开仓库说明

为了避免 GitHub 普通仓库的大文件限制，也避免公开分发模型和板端 runtime 的许可证风险，本仓库只提交代码、脚本、配置和文档，不提交以下本地资产：

- `.venv/` 虚拟环境
- `__pycache__/`、`*.pyc` 等 Python 运行缓存
- `models/` 下的 KWS、STT、TTS、Vocos 模型文件
- `qwen3-vl-2b-instruct_w8a8_rk3588.rkllm`
- `librkllmrt.so`
- `demo`
- `.wav`、`.pcm`、`.raw` 等临时音频文件
- `.log` 等调试输出
- `.agents/`、`.codex/` 等本地工具元数据
- `.DS_Store`、`*.swp`、`*.swo` 等系统或编辑器临时文件

这些排除规则写在 [.gitignore](.gitignore) 中。克隆公开仓库后，需要在项目根目录手动放回这些文件，并保持 [config/default.yaml](config/default.yaml) 中的路径一致。Python 虚拟环境通过 `requirements.txt` 复现：

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

需要手动准备的本地模型和运行资产路径：

```text
/home/cat/ai/qwen3vl2b/demo
/home/cat/ai/qwen3vl2b/librkllmrt.so
/home/cat/ai/qwen3vl2b/qwen3-vl-2b-instruct_w8a8_rk3588.rkllm
/home/cat/ai/qwen3vl2b/models/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20/
/home/cat/ai/qwen3vl2b/models/sherpa-onnx-conformer-zh-stateless2-2023-05-23/
/home/cat/ai/qwen3vl2b/models/matcha-icefall-zh-baker/
/home/cat/ai/qwen3vl2b/models/vocos-22khz-univ.onnx
```

## 许可证

本仓库中的代码、脚本和文档使用 [MIT License](LICENSE)。

MIT License 允许他人在保留版权声明和许可证文本的前提下使用、复制、修改、分发和商用本仓库内容。该授权不代表他人可以直接修改本仓库；外部贡献仍需要通过 fork、branch 或 pull request，由仓库维护者决定是否合并。

本许可证不覆盖未提交到仓库的第三方模型、RKLLM runtime、demo 二进制、语音模型文件或其它第三方资产。这些资产应遵循各自来源的许可证和使用条款。

## 本地运行优势

- **隐私更强**：唤醒、语音识别、模型回答和语音合成都在本机处理，不上传语音或对话内容。
- **离线可用**：不依赖公网、云服务账号、API key 或远端服务稳定性。
- **延迟可控**：唤醒词、ASR、Qwen 推理、TTS 和播放都在本机路径内，延迟主要由板端算力和模型大小决定。
- **成本固定**：没有云端按量计费，适合长时间常驻监听和反复测试。
- **数据落盘可控**：无效录音不保存；回答 TTS 不生成音频文件；临时指令音频放在 `/tmp/qwen_voice_assistant`，用完删除。
- **硬件路径透明**：麦克风、Qwen demo、TTS、外接喇叭都由本项目内的配置和脚本串起来，便于定位问题。

## 快速使用

单次唤醒问答：

```bash
./scripts/run_listen.sh kws 6
```

常驻唤醒问答：

```bash
./scripts/run_listen_forever.sh kws 6
```

唤醒词：

```text
鲁班猫
```

唤醒后会录制 6 秒指令。比如：

```text
请介绍一下你自己
今天天气怎么样
讲个笑话
```

单独测试流式 TTS 到外接喇叭：

```bash
.venv/bin/python voice_assistant.py tts-stream "这是流式内存播放测试。"
```

手动清理临时目录：

```bash
.venv/bin/python voice_assistant.py cleanup
```

## 当前关键配置

配置文件：[config/default.yaml](config/default.yaml)

```yaml
paths:
  temp_dir: /tmp/qwen_voice_assistant

audio:
  mic_device: plughw:4,0
  speaker_device: plughw:4,0
  sample_rate: 16000
  channels: 2
  input_channel: left
  capture_channel_gain: 8
  wake_input_gain: 8.0
  asr_input_gain: 5.0
  playback_sample_rate: 44100
  playback_channels: 2

qwen:
  max_new_tokens: 2048
  max_context_len: 4096

models:
  tts:
    ack_text: 好的，我先思考一下。
    stream_max_speak_chars: 220
```

说明：

- `max_new_tokens: 2048` 是单次 Qwen 最大新生成 token 数。
- `max_context_len: 4096` 是传给 Qwen demo 的上下文窗口配置。
- `capture_channel_gain: 8` 是 ES8388 采集硬件增益上限。
- `wake_input_gain` 和 `asr_input_gain` 是软件输入增益。
- 回答播报只走流式 PCM，不再生成 `answer.wav`。

## 模块职责

### 1. 唤醒词检测

实现文件：[voice_assistant/wake.py](voice_assistant/wake.py)

默认使用 `SherpaKeywordWake`：

- 通过 `arecord -D plughw:4,0 -f S16_LE -r 16000 -c 2 -t raw` 从麦克风读取 raw PCM。
- 不把唤醒阶段音频写成 WAV 文件。
- 只取左声道，因为当前麦克风声音主要在左声道。
- 对输入应用 `wake_input_gain` 软件增益。
- 用 `sherpa-onnx` KWS 模型检测 `config/wake_keywords.txt` 中的唤醒词。

备用 `SttKeywordWake`：

- 用短音频 chunk 做 STT 关键词检测。
- 会短暂生成 `/tmp/qwen_voice_assistant/wake_chunk_*.wav`。
- 每个 chunk 都在 `finally` 中删除。

### 2. 录音与麦克风增益

实现文件：[voice_assistant/audio_io.py](voice_assistant/audio_io.py)

`AudioRecorder` 只在唤醒后录制有效指令：

```text
/tmp/qwen_voice_assistant/command.wav
```

录音前会调用 `apply_mic_mixer_settings()`：

- 设置 ES8388 `Left Channel` 和 `Right Channel` 到 `capture_channel_gain`。
- 当前为 `8/8`，也就是硬件采集增益最大。

录音文件在 STT 后删除；录音过程中如果中断，也会删除半截文件。

### 3. 中文 STT

实现文件：[voice_assistant/asr.py](voice_assistant/asr.py)

`SherpaAsr` 使用本地 `sherpa-onnx` 中文 Conformer 模型：

- 读取 `command.wav`
- 选择左声道
- 应用 `asr_input_gain`
- 调用 `OfflineRecognizer.from_transducer(...)`
- 输出中文文本

### 4. Qwen RKLLM 交互

实现文件：[voice_assistant/qwen_runner.py](voice_assistant/qwen_runner.py)

`QwenRunner` 用 `pexpect` 驱动当前目录下的交互式 `demo`：

```text
./demo llm_model max_new_tokens max_context_len rknn_core_num
```

实际参数来自配置：

```text
llm_model: qwen3-vl-2b-instruct_w8a8_rk3588.rkllm
max_new_tokens: 2048
max_context_len: 4096
rknn_core_num: 3
```

当前实现有两个问答方法：

- `ask(...)`：等待完整回答，主要作为无播放/测试路径。
- `ask_stream(...)`：读取 `robot:` 后的 stdout，按句切分并回调给 TTS 播放队列。

### 5. 流式 TTS 与内存 PCM 播放

实现文件：

- [voice_assistant/streaming_tts.py](voice_assistant/streaming_tts.py)
- [voice_assistant/tts.py](voice_assistant/tts.py)
- [voice_assistant/audio_utils.py](voice_assistant/audio_utils.py)
- [voice_assistant/audio_io.py](voice_assistant/audio_io.py)

当前回答播报只有流式 PCM 路径：

```text
Qwen 生成一句文本
-> StreamingTtsPlayer.enqueue(text)
-> queue.Queue 排队
-> 后台 TTS 线程取一句
-> SherpaTts.synthesize_samples(text)
-> 得到内存里的 audio.samples
-> samples_to_pcm16(...)
-> 44100Hz 双声道 S16_LE PCM bytes
-> 写入 aplay stdin
-> 外接喇叭播放
```

没有 `answer.wav`，也没有 `*_playback.wav`。

`SherpaTts` 使用本地 Matcha Baker 中文模型和 Vocos 声码器：

```text
models/matcha-icefall-zh-baker/model-steps-3.onnx
models/vocos-22khz-univ.onnx
```

注意：TTS 模型本身是 offline TTS，不是 token 级 TTS。当前流式是"Qwen 输出层按句流式 + 每句独立 TTS + PCM 管道播放"。

### 6. 确认播报

配置：

```yaml
models:
  tts:
    ack_text: 好的，我先思考一下。
```

唤醒并识别出用户指令后，会先把这句确认文本放进 TTS 队列，同时继续调用 Qwen。这样用户能立即听到反馈，不用等 Qwen 首句输出。

### 7. 常驻编排

实现文件：

- [voice_assistant/orchestrator.py](voice_assistant/orchestrator.py)
- [voice_assistant/cli.py](voice_assistant/cli.py)

`VoiceAssistant.listen_forever()` 是常驻循环：

```text
等待唤醒
-> 处理一轮
-> 打印完整回答
-> 清理临时文件
-> 回到等待唤醒
```

单轮失败时会打印错误并继续下一轮。`Ctrl+C` 退出。

## 流程图

### 总体数据流

```mermaid
flowchart TD
    A["外部声音"] --> B["arecord raw PCM<br/>plughw:4,0 16kHz stereo"]
    B --> C["Wake: SherpaKeywordWake<br/>取 left channel + wake_input_gain<br/>内存 KWS 检测"]
    C -->|"未命中"| B
    C -->|"命中：鲁班猫"| D["AudioRecorder<br/>录制 command.wav 6 秒"]
    D --> E["ASR: SherpaAsr<br/>left channel + asr_input_gain"]
    E --> F["中文文本"]
    F --> G["QwenRunner.ask_stream"]
    G --> H["Qwen demo<br/>RKLLM"]
    H --> I["stdout robot: 流式文本"]
    I --> J["SentenceBuffer<br/>按标点或长度切句"]
    J --> K["StreamingTtsPlayer queue"]
    K --> L["SherpaTts Matcha+Vocos<br/>逐句生成 audio.samples"]
    L --> M["samples_to_pcm16<br/>44100Hz stereo S16_LE"]
    M --> N["aplay stdin raw PCM"]
    N --> O["外接喇叭播放"]
```

### 时序与通信排队

```mermaid
sequenceDiagram
    participant User as 用户
    participant KWS as KWS唤醒
    participant ASR as STT
    participant Qwen as QwenRunner demo
    participant Queue as TTS队列
    participant TTS as SherpaTts worker
    participant Speaker as aplay speaker

    User->>KWS: 说唤醒词
    KWS-->>ASR: 唤醒成功并录制指令
    User->>ASR: 说问题
    ASR-->>Queue: 先入队 ack_text
    Queue-->>TTS: 播放确认语
    TTS-->>Speaker: raw PCM 播放
    ASR-->>Qwen: 中文文本
    Qwen-->>Queue: 第一句回答
    Qwen-->>Queue: 第二句回答
    Queue-->>TTS: 按顺序取一句
    TTS-->>Speaker: 写入 PCM
    Note over Queue,TTS: 如果喇叭未播完，TTS worker 会等待 aplay 写入完成，Qwen 仍可继续入队。
    Note over Queue,TTS: 如果喇叭播完但 Qwen 还没出下一句，TTS worker 会等待队列新文本。
    Qwen-->>User: 终端打印完整回答
```

## 临时文件策略

默认目录：

```text
/tmp/qwen_voice_assistant
```

当前策略：

- 唤醒阶段 KWS 不保存无效录音。
- 唤醒后只保存本轮有效指令为 `command.wav`，STT 后删除。
- STT fallback 模式的 `wake_chunk_*.wav` 会在每个 chunk 后删除。
- 回答 TTS 不落盘，只在内存中生成 samples 和 PCM bytes。
- Qwen 回答文本不保存日志，只打印到终端。

检查临时文件：

```bash
find /tmp/qwen_voice_assistant -maxdepth 3 -type f -ls 2>/dev/null
```

没有输出表示没有残留文件。

## 文件树

```text
/home/cat/ai/qwen3vl2b
├── readme.md
│   └── 当前项目级说明文档。
├── .venv/
│   └── lib/python3.12/site-packages/
│       ├── sherpa_onnx/
│       │   └── sherpa-onnx Python 包，KWS/STT/TTS 都通过它调用。
│       ├── pexpect/
│       │   └── QwenRunner 用它驱动交互式 demo 的 stdin/stdout。
│       ├── yaml/
│       │   └── PyYAML，config.py 用它读取 default.yaml。
│       └── numpy/
│           └── 音频样本处理、声道选择、增益、重采样和 PCM 转换。
├── config/
│   ├── default.yaml
│   │   └── 总配置：路径、音频设备、模型路径、KWS阈值、Qwen参数。
│   └── wake_keywords.txt
│       └── sherpa-onnx KWS 唤醒词，当前为"鲁班猫"。
├── voice_assistant.py
│   └── Python CLI 入口，调用 voice_assistant.cli.main()。
├── voice_assistant/
│   ├── __init__.py
│   │   └── Python package 标记。
│   ├── cli.py
│   │   └── 命令行子命令：record、stt、tts-stream、wake、ask、listen、listen-forever、cleanup。
│   ├── config.py
│   │   └── 加载 YAML 配置。
│   ├── orchestrator.py
│   │   └── 总编排：唤醒、录音、STT、Qwen、流式 TTS、常驻循环。
│   ├── wake.py
│   │   └── KWS 唤醒和 STT fallback 唤醒。
│   ├── asr.py
│   │   └── sherpa-onnx 中文 STT。
│   ├── intent.py
│   │   └── 预留的意图路由接口。
│   ├── qwen_runner.py
│   │   └── pexpect 驱动 Qwen demo，支持完整回答和流式按句回调。
│   ├── tts.py
│   │   └── SherpaTts，加载 Matcha+Vocos，本地生成 audio.samples。
│   ├── streaming_tts.py
│   │   └── StreamingTtsPlayer，队列化逐句 TTS 和播放。
│   ├── audio_io.py
│   │   └── 录音、麦克风 mixer 设置、raw PCM 管道播放。
│   ├── audio_utils.py
│   │   └── WAV读取、声道选择、输入增益、重采样、samples到PCM转换。
│   └── text_clean.py
│       └── 清洗 Qwen 输出，过滤 Markdown、日志碎片、OOV符号，避免无效 TTS。
├── scripts/
│   ├── run_listen.sh
│   │   └── 单次唤醒问答入口。
│   ├── run_listen_forever.sh
│   │   └── 常驻唤醒问答入口。
│   ├── test_once_voice.sh
│   │   └── 测试完整流程：录音 → STT → Qwen → TTS → 播放。
│   ├── test_qwen_text.sh
│   │   └── 文本直接问 Qwen。
│   ├── test_stt_record.sh
│   │   └── 录一段中文并做 STT。
│   ├── test_tts_play.sh
│   │   └── 流式 TTS 到外接喇叭。
│   └── test_wake_record.sh
│       └── 录一段唤醒词，分别测试 KWS 和 STT。
├── models/
│   ├── sherpa-onnx-conformer-zh-stateless2-2023-05-23/
│   │   └── 中文 STT 模型文件。
│   ├── sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20/
│   │   └── KWS 唤醒词模型文件。
│   ├── matcha-icefall-zh-baker/
│   │   └── 中文 Matcha TTS 声学模型和词典文件。
│   └── vocos-22khz-univ.onnx
│       └── TTS 声码器模型文件。
├── demo
│   └── Qwen3-VL RKLLM 交互式 demo 二进制。
├── qwen3-vl-2b-instruct_w8a8_rk3588.rkllm
│   └── LLM RKLLM 模型。
└── librkllmrt.so
    └── RKLLM runtime 动态库。
```

## 常用诊断命令

查看 CLI 帮助：

```bash
.venv/bin/python voice_assistant.py --help
```

单独测试唤醒词：

```bash
./scripts/test_wake_record.sh 3
```

单独测试 STT：

```bash
./scripts/test_stt_record.sh 5
```

单独测试流式 TTS：

```bash
./scripts/test_tts_play.sh "你好，我是本地中文语音助手。"
```

文本直接问 Qwen，不播报：

```bash
.venv/bin/python voice_assistant.py ask "请介绍一下你自己" --no-speak --no-play
```

## 运行边界

- 当前没有做 `systemd service`，常驻模式是前台 Python 进程。
- 唤醒后指令录音仍是固定秒数，默认 6 秒；还没有做 VAD 自动断句。
- 常驻 KWS 模式不保存无效录音。
- 如果进程被 `kill -9` 或设备断电，程序无法执行清理逻辑；可下次启动前手动运行 `cleanup`。
- 流式 TTS 是句子级流式，不是 TTS 模型内部 token 级流式。

## 鸣谢

本项目的本地语音与板端推理流程受益于以下官方项目、模型生态和运行时工具。仓库中不重新分发这些第三方模型和 runtime；使用时请遵循各自项目的许可证和使用条款。

- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 与 [sherpa-onnx 文档](https://k2-fsa.github.io/sherpa/onnx/index.html)：本项目 KWS、STT、TTS 的本地 ONNX 语音模型运行基础。
- [ONNX](https://onnx.ai/) 与 [ONNX Runtime](https://onnxruntime.ai/)：本项目中 sherpa-onnx 语音模型所依赖的开放模型格式与推理运行时生态。
- [Rockchip RKNN-LLM / RKLLM](https://github.com/airockchip/rknn-llm)：RK3588 上 RKLLM 大语言模型部署、runtime 和 demo 生态。
