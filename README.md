# 本地中文语音问答助手

常驻监听唤醒词「鲁班猫」，唤醒后录制语音指令，本地 ASR 转成文本，交给 LLM 生成回答，再按句流式合成语音通过喇叭播报。整条链路为纯语音交互，不含摄像头/视觉功能。

基于 [Qwen-Chat-Assistant](https://github.com/zyp0424/Qwen-Chat-Assistant) 改编，去掉了 YOLO 视觉部分，只保留语音问答能力。

## 相对原版的改动与优化

> 原版是「语音 + 视觉（YOLO 拍照问答）」双链路，本项目只保留语音链路，并做了如下优化。

**功能范围**

- 去掉 YOLO 视觉 / 拍照问答，只保留「唤醒 → 录音 → ASR → LLM → 流式 TTS 播报」纯语音链路。

**语音模型换代**

- ASR：离线 Conformer（`conformer-zh-stateless2`）→ 流式中英 Zipformer，识别更快、支持中英混说。
- TTS：`matcha-icefall-zh-baker` + `vocos-22khz-univ` → `matcha-icefall-zh-en` + `vocos-16khz-univ`，播放链路统一为 16kHz 双声道内存 PCM。

**交互体验优化**

- **VAD 动态录音**：固定 6 秒录制 → 能量 VAD 自动检测语音起止，停顿自动结束（带回声沉降、自适应噪声底噪、语音前导缓存）。
- **唤醒语音回应**：唤醒后立即播报「我在呢，有什么需要我帮助？」，并用 `wait_room_settle()` 自适应等待回声衰减，避免回灌麦克风。
- **确认语播报**：识别出指令后 `ack_text` 先入 TTS 队列，LLM 思考期间用户立刻听到反馈。
- **模块预加载**：初始化时一次性加载 ASR / KWS / TTS / LLM，降低首轮响应延迟。
- **流式 TTS 双线程流水线**：synth / play 双线程 + 有界 PCM 队列，逐句合成播放、全程不落盘。

**LLM 与工程化**

- LLM 从仅本地 RKLLM demo（`qwen_runner.py` pexpect 驱动）扩展为 `cloud` / `local` / `fake` 三模式（`llm_runner.py`），默认走云端 API，无需板端模型即可使用。
- 唤醒词 KWS 调优：词表增加第二套音素写法、`keywords_score` / `keywords_threshold` 可调，附 debug 录音开关。
- 播报文本清洗（`text_clean.py`）：过滤 Markdown、日志碎片与特殊符号，提升中文播报稳定性。
- 一键启动脚本（`scripts/`）统一为 CLI 子命令；临时文件策略收紧，无效录音不落盘、回答不生成 `answer.wav`。

## 功能链路

```
唤醒词 KWS → 唤醒语音回应 → VAD 录音（回声沉降后开始）→ ASR 转写 → LLM → 按句流式 TTS → aplay 喇叭播放
```

```mermaid
flowchart TD
    A["外部声音"] --> B["arecord 16kHz 双声道"]
    B --> C["KWS 唤醒（鲁班猫）"]
    C -->|"命中"| D["播报唤醒回应 + wait_room_settle 回声沉降"]
    D --> E["VAD 录音 / 固定时长录制"]
    E --> F["ASR（流式 zipformer 中英）"]
    F --> G["LLM：cloud / local / fake"]
    G --> H["按句切分"]
    H --> I["TTS 队列（synth 线程）"]
    I --> J["PCM 播放线程 → aplay"]
    J --> K["外接喇叭"]
```

- **唤醒**：sherpa-onnx KWS，唤醒词见 `config/wake_keywords.txt`（当前为「鲁班猫」）。
- **录音**：默认 VAD 自动检测语音起止（`vad_enabled: true`），也可用 `--vad` 强制；失败回退固定时长录制（默认 6s）。
- **播报**：LLM 每输出一句即送入 TTS 队列，双线程「合成 ↔ 播放」流水线，内存转 16kHz 双声道 PCM 写入 `aplay`，全程不落盘。

## 环境搭建

### 1. 安装依赖（推荐 venv）

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

已全局安装依赖也可直接使用 `python3 voice_assistant.py ...`。

### 2. 准备模型资产

`models/` 目录已被 [.gitignore](.gitignore) 忽略，需自行下载或软链到项目根目录，并确保 `config/default.yaml` 中的相对路径与之匹配：

| 用途 | 目录 / 文件 |
|---|---|
| ASR（中英流式转写） | `models/sherpa-onnx-streaming-zipformer-bilingual-zh-en-2023-02-20/` |
| KWS（唤醒词） | `models/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20/` |
| TTS（Matcha + Vocos） | `models/matcha-icefall-zh-en/` |
| LLM 本地模式（可选） | `Qwen2.5-0.5B-Instruct_W8A8_RK3588.rkllm` 及 RKLLM demo 启动器 |

模型来自 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 与 [RKNN-LLM](https://github.com/airockchip/rknn-llm) 生态，请遵守各自许可证。

### 3. 调整配置

修改 [config/default.yaml](config/default.yaml)：

- `paths.project_dir` / `paths.rkllm_dir`：改成实际仓库路径（模型相对路径基于 `project_dir` 解析）。
- `audio.mic_device` / `audio.speaker_device`：设置你的录音/播放 ALSA 设备（当前为 `none`，走系统默认设备）。
- `audio.mixer_card`：采集声卡编号，用于 `amixer` 设置 ES8388 采集增益。
- `llm.mode`：见下方「LLM 模式」。

## 快速使用

以下命令在激活 venv 后运行（`.venv/bin/python voice_assistant.py ...` 等效）。

**常驻唤醒问答**（核心用法，每轮结束回到等待唤醒）：

```bash
python voice_assistant.py listen-forever
```

**单次唤醒问答**：

```bash
python voice_assistant.py listen
```

唤醒后说指令，例如「请介绍一下你自己」「今天天气怎么样」「讲个笑话」。

**完整流程（不唤醒，直接录音问答）**：

```bash
python voice_assistant.py once
```

**文本直接问 LLM（不播报）**：

```bash
python voice_assistant.py ask "请介绍一下你自己" --no-speak --no-play
```

## 分模块测试

| 模块 | 命令 |
|---|---|
| 录一段语音并转写 | `python voice_assistant.py record --seconds 5 --out /tmp/t.wav` 然后 `python voice_assistant.py stt /tmp/t.wav` |
| 单独测 KWS（对录音文件检测唤醒词） | `python voice_assistant.py kws-file /tmp/t.wav` |
| 流式 TTS 到喇叭 | `python voice_assistant.py tts-stream "你好，我是本地中文语音助手。"` |
| 等唤醒词 | `python voice_assistant.py wake --mode kws` |
| 手动清理临时目录 | `python voice_assistant.py cleanup` |

## 命令行帮助

安装依赖后（模块导入需要 `sherpa-onnx`），随时可用 `--help` 查看用法：

```bash
# 查看所有子命令
python voice_assistant.py --help

# 查看某个子命令的选项（以 listen 为例）
python voice_assistant.py listen --help
```

`--help` 在参数解析阶段输出帮助后即退出，不会加载模型或占用音频设备。**全局选项 `--config <path>` 必须写在子命令之前**，如：

```bash
python voice_assistant.py --config config/default.yaml listen --wake-mode kws
```

各子命令常用选项一览（均可在运行前先执行 `<子命令> --help` 确认）：

| 子命令 | 主要选项 | 说明 |
|---|---|---|
| `record` | `--seconds N`、`--out PATH` | 录制一段语音 WAV |
| `stt` | `<wav>` | 转写 WAV 为文本 |
| `tts-stream` | `<text>` | 合成文本并通过喇叭流式播放 |
| `wake` | `--mode {kws,stt}`、`--timeout N` | 等待唤醒词 |
| `kws-file` | `<wav>` | 在 WAV 文件中检测唤醒词 |
| `ask` | `<text>`、`--no-speak`、`--no-play` | 文本直接问 LLM |
| `once` | `--seconds N`、`--vad`、`--no-speak`、`--no-play` | 完整流程：录音→STT→LLM→TTS→播放 |
| `listen` | `--wake-mode {kws,stt}`、`--wake-timeout N`、`--seconds N`、`--vad`、`--no-speak`、`--no-play` | 唤醒后执行一轮指令 |
| `listen-forever` | 同 `listen` | 常驻唤醒问答，每轮结束回到等待唤醒 |
| `cleanup` | — | 清理临时目录 |

说明：

- `--vad` 启用 VAD 动态检测语音起止（替代固定时长录制）；省略时按配置 `audio.vad_enabled` 决定，默认开启。
- `--no-speak` / `--no-play` 关闭语音播报，只把回答打印到终端；两者当前行为等价（任一即可），主要用于纯文本测试。

## LLM 模式

`config/default.yaml` 的 `llm.mode` 支持三种：

| 模式 | 说明 |
|---|---|
| `cloud`（默认） | 走 OpenAI 兼容的 Anthropic Messages API（如 DeepSeek），通过环境变量 `DEEPSEEK_API_KEY` 提供密钥 |
| `local` | pexpect 驱动板端 RKLLM demo（`llm_launch` + `.rkllm` 模型），完全离线 |
| `fake` | 返回固定测试文本，用于不接模型时验证语音链路 |

相关参数：`llm.stream_sentence_chars` / `stream_sentence_hard_chars` 控制按句流式的切分长度。

## 核心配置速览

| 配置项 | 说明 |
|---|---|
| `audio.sample_rate` / `channels` / `input_channel` | 采集格式，默认 16kHz 双声道取左声道 |
| `audio.wake_input_gain` / `asr_input_gain` | 唤醒 / 识别输入软件增益 |
| `audio.capture_channel_gain` | ES8388 采集硬件增益上限 |
| `audio.vad_*` | VAD 参数（静音超时、最短/最长录音等） |
| `models.tts.ack_text` / `wake_ack_text` | 确认语 / 唤醒回应语 |
| `models.kws.keywords_score` / `keywords_threshold` | 唤醒灵敏度，调优见 [docs/kws_vad_optimization.md](docs/kws_vad_optimization.md) |

## 目录结构

```text
.
├── voice_assistant.py            # CLI 入口
├── config/
│   ├── default.yaml              # 总配置：路径、音频、模型、LLM、VAD
│   └── wake_keywords.txt         # 唤醒词音素表
├── voice_assistant/
│   ├── cli.py                    # 命令行子命令分发
│   ├── config.py                 # YAML 加载与相对路径解析
│   ├── orchestrator.py           # 主编排：唤醒→录音→ASR→LLM→流式TTS
│   ├── wake.py                   # KWS 唤醒 + STT 回退唤醒
│   ├── asr.py                    # sherpa-onnx 中文转写
│   ├── tts.py                    # Matcha+Vocos 本地合成
│   ├── streaming_tts.py          # 流式 TTS 队列（synth/play 双线程）
│   ├── audio_io.py               # 录音、混音器增益、VAD、PCM 播放
│   ├── audio_utils.py            # 声道选择、增益、重采样、PCM 转换
│   ├── llm_runner.py             # LLM 封装：cloud / local / fake
│   ├── text_clean.py             # TTS 播报文本清洗
│   └── intent.py                 # 预留意图路由（当前 no-op）
├── models/                       # 本地模型资产（git 忽略）
├── docs/                         # 补充技术文档
├── requirements.txt
└── LICENSE
```

## 临时文件策略

- 所有中间文件在 `paths.temp_dir`（默认 `/tmp/voice_assistant`），无效录音不保留，指令 WAV 转写后删除。
- 唤醒阶段 KWS 不保存无效录音；`models.kws.debug: true` 时才保存调试录音。
- 回答 TTS 只在内存生成 PCM 直接播放，不落盘。
- 常驻模式下 `Ctrl+C` 退出；被 `kill -9` 后可用 `cleanup` 手动清理残留。

## 运行边界

- 当前无 `systemd` 服务，常驻为前台进程。
- 无打断/多轮对话能力；唤醒为单次指令问答。
- 常驻唤醒时如 KWS 误检多，可降低 `keywords_score`；详情见 [docs/kws_vad_optimization.md](docs/kws_vad_optimization.md)。
- 流式 TTS 是句子级流式，不是 TTS 模型内部 token 级流式；架构细节见 [docs/voice_ai_stream_flow.md](docs/voice_ai_stream_flow.md)。

## 许可证与鸣谢

代码与文档使用 [MIT License](LICENSE)；不覆盖仓库外的第三方模型与运行时，请遵循各自许可证。

- [Qwen-Chat-Assistant](https://github.com/zyp0424/Qwen-Chat-Assistant)：本项目由它改编而来，去掉了视觉部分，仅保留并强化了语音链路。
- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)：KWS / ASR / TTS 本地推理基础。
- [RKNN-LLM](https://github.com/airockchip/rknn-llm)：RK3588 本地 LLM 部署与 runtime。
