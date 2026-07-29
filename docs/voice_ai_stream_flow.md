# 语音 AI 流式处理架构

## 概览

```
┌─────────────────────────────────────────────────────────────────┐
│                       主线程 (Main Thread)                      │
│                                                                 │
│  LLM 流式输出 ──→ _SentenceBuffer 按句切分 ──→ enqueue()        │
│                                                      │          │
│                                            (text queue)         │
│                                                      │          │
├──────────────────────────────────────────────────────┼──────────┤
│                                                      ▼          │
│                  Thread-1: tts-synth                            │
│                  SherpaTts(text → PCM)                          │
│                                                      │          │
│                                            (pcm queue maxsize)  │
│                                                      │          │
├──────────────────────────────────────────────────────┼──────────┤
│                                                      ▼          │
│                  Thread-2: tts-play                             │
│                  PcmSpeakerStream → aplay stdin                 │
│                                                      │          │
│                                              (aplay 子进程)     │
│                                                      ▼          │
│                                                     ALSA       │
└─────────────────────────────────────────────────────────────────┘
```

---

## 1. 线程 / 进程模型

| # | 角色 | 类型 | 代码位置 |
|---|------|------|---------|
| 1 | **主线程** — LLM 流式读取 + 切句 + enqueue | Python 线程 | `llm_runner.py` / `orchestrator.py` |
| 2 | **tts-synth** — 文本→PCM 合成 | Python 线程（daemon） | `streaming_tts.py:24` |
| 3 | **tts-play** — PCM→ALSA 播放 | Python 线程（daemon） | `streaming_tts.py:25` |
| 4 | **aplay** — 从 stdin 读 PCM 写入 ALSA 驱动 | 子进程（`subprocess.Popen`） | `audio_io.py:117` |
| 5★ | **RKLLM demo 进程**（local 模式） / **HTTP 连接**（cloud 模式） | 子进程 / 网络 I/O | `llm_runner.py:127` |

> 所有子线程均为 `daemon=True`，主线程退出时进程自动终止，无需显式等待。

---

## 2. 文本流断句机制（`_SentenceBuffer`）

[`llm_runner.py`](../voice_assistant/llm_runner.py#L271-L306)

LLM 输出的字符流逐字喂入 `_SentenceBuffer.feed()`，按三种条件触发"句子发射"（`on_sentence` 回调）：

```python
class _SentenceBuffer:
    _END = set("。！？!?；;\n")        # 硬终止符
    _SOFT_END = set("，,、 ")           # 软终止符
```

| 条件 | 触发时机 | 配置项 | 默认值 |
|------|---------|--------|--------|
| **硬终止** | 遇到 `。！？!?；;\n` 任意字符 | — | 始终触发 |
| **软终止** | 遇到 `，,、 ` **且** 缓冲区 ≥ `soft_limit` | `llm.stream_sentence_chars` | 80 |
| **硬截断** | 缓冲区 ≥ `hard_limit` | `llm.stream_sentence_hard_chars` | 140 |

流程图：

```
LLM token 流
    │
    ▼ 字符逐个 feed()
_SentenceBuffer
    │
    ├── 遇到 。！？ → 立即发射
    ├── 遇到 ，且缓冲区 ≥ 80 字 → 发射
    ├── 缓冲区 ≥ 140 字 → 强制发射
    │
    ▼
on_sentence(text)
    │
    ▼ player.enqueue(text)
```

### 示例

```
输入流: "今天天气真好啊，我们一起去公园散步吧。你觉得呢？"

处理过程:
  "今" "天" "天" "气" "真" "好" "啊" 
    → 缓冲区 7 字，"啊" 不在终止符中，继续
  "，"
    → 缓冲区 8 字 < soft_limit(80)，不发射，继续
  "我" "们" ... "吧"
  "。"
    → 硬终止！发射 "今天天气真好啊，我们一起去公园散步吧。"
  "你" "觉" "得" "呢"
  "？"
    → 硬终止！发射 "你觉得呢？"
```

---

## 3. 文本清洗（`sanitize_tts_text`）

[`text_clean.py`](../voice_assistant/text_clean.py#L51-L96)

每个句子入列前经过清洗，确保 TTS 模型拿到的是干净、可播报的中文：

```
输入:  "This API (v2) needs RKLLM_DIR set. 我们开始吧！"

         ↓  替换特定词汇
         ↓  删除/替换英文标点（: → ，, "" → 删除）
         ↓  删除代码块、URL、HTML 标签
         ↓  删除列表标记（-, *, 1.）
         ↓  删除多余空白
         ↓  NFKC Unicode 归一化

输出:  "我们需要设置环境变量，我们开始吧。"
```

### 关键变换

- **词汇替换**：`Qwen` → `千问`，`Coca-Cola` → `可口可乐`，`RKLLM`/`RKNN` → 删除
- **标点处理**：英文 `:;/\` 转为中文逗号 `，`；引号、括号、星号等全部删除
- **超长截断**（`stream_max_speak_chars`，默认 220）：
  ```python
  if len(text) > max_chars:
      text = text[:max_chars]
      last_stop = max(text.rfind("。"), text.rfind("！"), text.rfind("？"))
      if last_stop >= 40:
          text = text[: last_stop + 1]   # 从最后一个句号截断
  ```
- **补尾句号**：若末尾不是 `。！？` 则自动补 `。`

---

## 4. PCM 缓冲队列限流

[`streaming_tts.py`](../voice_assistant/streaming_tts.py#L19-L21)

`_pcm_queue` 从**无界队列**改为**有界队列**，防止 synth 合成速度远超播放速度时 CPU 空转。

```python
self._pcm_queue = queue.Queue(
    maxsize=int(config["models"]["tts"].get("stream_buffer_queue_size", 4))
)
```

### 工作原理

```
   LLM 流式输出
       │
       ▼  enqueue()         ← 文本队列 _queue（无界，可安全 shutdown）
       │
       ▼  _synth_loop()     ← TTS 合成 text → PCM
       │
       ▼  _pcm_queue.put()  ← **阻塞条件：队列已满**
       │                       ① 队列 ≥ maxsize 时 put() 阻塞
       │                       ② synth 线程休眠，停止消耗 _queue
       │                       ③ play 消费后腾出空间，put() 继续
       │
       ▼  _play_loop()      ← 写 PCM 到 aplay → ALSA
```

### 背压链

`_pcm_queue` 满了 → synth 的 `put()` 阻塞 → synth 不再从 `_queue.get()` 取文本 → `_queue` 积压 → `enqueue()` 在文本端无需阻塞（因为 `_queue` 无界）→ **LLM 继续输出文本入列，但合成节奏自动匹配播放速度**。

### 调优建议

- **值太小（如 2）**：短句（~0.5s）缓存不足，播放可能出现卡顿
- **值太大（如 16）**：合成长句时 CPU 可能短时冲高，但抗抖能力强
- **推荐值 4~8**：兼顾流畅度和 CPU

---

## 5. 完整数据流（端到端）

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ 1. LLM 输出                                                                    │
│    local: pexpect 逐字节读取子进程输出                                          │
│    cloud: httpx 流式读取 SSE (server-sent events)                              │
│    fake:  按句号正则切分                                                       │
├──────────────────────────────────────────────────────────────────────────────┤
│ 2. _SentenceBuffer.feed(chunk)  ← 逐字处理                                    │
│    └─ 遇到 。！？/ 软终止+长度达标 / 硬截断 → on_sentence(text)                │
├──────────────────────────────────────────────────────────────────────────────┤
│ 3. player.enqueue(text)   ← 主线程                                            │
│    └─ sanitize_tts_text(text) → 清洗 / 截断 / 替换                             │
│    └─ self._queue.put((timestamp, text))                                       │
├──────────────────────────────────────────────────────────────────────────────┤
│ 4. _synth_loop (线程-1)                                                        │
│    └─ self._queue.get() → 取文本                                               │
│    └─ SherpaTts.synthesize_samples(text) → (sample_rate, samples)              │
│    └─ self._pcm_queue.put((sr, n_frames, pcm))  ← 可能阻塞                     │
├──────────────────────────────────────────────────────────────────────────────┤
│ 5. _play_loop (线程-2)                                                         │
│    └─ self._pcm_queue.get() → 取 PCM                                          │
│    └─ PcmSpeakerStream.write_samples(sr, samples) → aplay stdin                │
│    └─ aplay → ALSA → 喇叭                                                     │
└──────────────────────────────────────────────────────────────────────────────┘
```

---

## 6. 配置项汇总

所有相关配置集中在 [`config/default.yaml`](../config/default.yaml)：

```yaml
llm:
  stream_sentence_chars: 80        # _SentenceBuffer.soft_limit
  stream_sentence_hard_chars: 140  # _SentenceBuffer.hard_limit

models:
  tts:
    stream_max_speak_chars: 220    # sanitize_tts_text 截断长度
    stream_buffer_queue_size: 4    # _pcm_queue 有界队列上限
```
