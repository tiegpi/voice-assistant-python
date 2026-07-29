# KWS 唤醒与 VAD 录音优化记录

> 整理时间：2026-07-29
>
> 本文档记录对话助手的唤醒词检测（KWS）和语音活动检测（VAD）两个模块的优化过程、参数含义和调试方法，方便后续回溯和调参。

---

## 1. 整体交互流程

```
KWS 唤醒 → wait_room_settle() → VAD 录音 → ASR → LLM → 流式 TTS → 播报
```

对应代码：`voice_assistant/orchestrator.py` `VoiceAssistant.listen_once()`

---

## 2. KWS（Keyword Spotting）唤醒词检测

### 2.1 模块结构

| 组件 | 文件 | 类/函数 |
|---|---|---|
| KWS 主检测 | `voice_assistant/wake.py` | `SherpaKeywordWake` |
| 词表文件 | `config/wake_keywords.txt` | 唤醒词音素序列 |
| 模型 | `models/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20/` | Zipformer 3M 参数 |
| 配置 | `config/default.yaml` → `models.kws` | 参数组 |

### 2.2 模型说明

- **模型**: `sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20`
- **架构**: Zipformer transducer (encoder + decoder + joiner), int8 量化
- **词汇量**: 263 tokens（中文音素 + 英文 ARPABET 音素）
- **上下文**: chunk-16 (每帧 16 个采样点), left-64 (左侧 64 帧上下文)

### 2.3 核心参数

定义在 `config/default.yaml` 的 `models.kws` 下：

```yaml
kws:
  keywords_score: 5.0        # beam search boost 分
  keywords_threshold: 0.10   # 每帧 token 通过门槛
  debug: false               # 调试录音开关
```

### 2.4 参数调优

#### keywords_score（beam search boost 分）

- **含义**: 解码器 beam search 中给唤醒词路径的加分。**值越高越容易触发**。
- **默认**: 1.0（sherpa-onnx 官方默认值）
- **调优经验**:
  - 原始 4.0 → 很难唤醒
  - 1.5 → 稍好但仍不达预期
  - 当前 5.0（用户根据实测调整后的值）
- **方向**: 漏检 → 提高 score；误报 → 降低 score

#### keywords_threshold（token 通过门槛）

- **含义**: 每帧解码器输出中，token 概率超过此值才算候选。**值越低越容易触发**。
- **默认**: 0.25（sherpa-onnx 官方默认值）
- **调优经验**:
  - 0.07 → beam search 被噪声 token 淹没，信噪比极差，反而难唤醒
  - 0.10 → 当前值（用户根据实测调整）
- **方向**: score 和 threshold 配合使用：score 给 boost，threshold 控制 beam search 干净度

#### 踩过的坑

1. **`keywords_threshold` 过低（0.07）**: 每一帧都有大量"垃圾 token"超过门槛，beam search 被噪声路径淹没，真正的唤醒词路径反而没有相对优势
2. **`wake_input_gain` 过高（8.0）**: 音频信号被 `apply_input_gain()` 硬裁剪（clip）到 [-1.0, 1.0]，正常语音峰值只要超过 0.125 就被削波。改到 2.0-5.0 后改善
3. **调参顺序建议**: 先保证音频质量（增益合适、不削波），再调 threshold（保持 0.15-0.25 让 beam search 干净），最后调 score（逐渐提高直到灵敏）

### 2.5 唤醒词格式

文件 `config/wake_keywords.txt`：

```
l ǔ b ān m āo @鲁班猫
l u b an m ao @鲁班猫
```

- **格式**: `<token1> <token2> ... [@显示文本]`
- 每个 token 必须存在于模型词汇表（`tokens.txt`）
- 当前词汇表共 263 个 token，包含带声调（`ǔ`, `ā`, `ān`）和无声调（`u`, `a`, `an`）两种音素
- 两条线同时匹配能提高容错：实际说话声调不一定发得准，无声调版本作为补充

### 2.6 调试录音（debug 模式）

#### 启用

```yaml
kws:
  debug: true
```

#### 行为

每次 `SherpaKeywordWake.wait()` 运行时，将麦克风采集的原始 PCM 保存为 WAV 文件到临时目录 `/tmp/qwen_voice_assistant/`：

```
/tmp/qwen_voice_assistant/
├── kws_debug_detected_20260729_180000.wav   # 唤醒成功
├── kws_debug_timeout_20260729_180500.wav    # 超时 / 中断程序
```

文件名包含 `detected`/`timeout` 标签和精确时间戳。

#### 调试方法

1. 开启 `debug: true`
2. 运行 `listen-forever`，正常说"鲁班猫"
3. 在日志中查看保存路径（会打印 `KWS debug: saved ...`）
4. 回放 WAV 文件分析：
   - **音量是否足够** — 波形太小 → 需要提高 `wake_input_gain`
   - **是否有削波失真** — 波形平头 → 需要降低 `wake_input_gain`
   - **环境噪声是否太大** — 背景持续有声音 → 调整麦克风位置或使用 `--wake-mode stt`
   - **硬件是否正常** — 完全静音 → 检查 `mic_device` 和 `mixer_card` 配置

#### 注意

- debug 模式下 `cleanup_temp()` 会跳过，不会删除任何已有文件
- 关掉 `debug: false` 后恢复正常清理逻辑

---

## 3. VAD（Voice Activity Detection）语音采集

### 3.1 模块结构

| 组件 | 文件 | 类/函数 |
|---|---|---|
| VAD 录音器 | `voice_assistant/audio_io.py` | `VadRecorder` |
| 房间沉降 | `voice_assistant/audio_io.py` | `wait_room_settle()` |
| 固定时长录音 | `voice_assistant/audio_io.py` | `AudioRecorder` |
| 配置 | `config/default.yaml` → `audio` | 参数组 |

### 3.2 状态机

VAD 内部使用三状态状态机：

```
presilence ──→ silence ──→ speech ──→ done
```

#### presilence（声学沉降）

- 初始状态。启动后不假定环境安静，而是**主动等待房间回声衰减**
- 每帧计算 RMS 能量，建立自适应噪声底噪（指数滑动平均）
- 连续检测到 800ms 低能量帧后，才认为环境稳定，进入 silence
- 如果有回声持续出现，计数器归零，继续等待
- 对比固定 `time.sleep()` 的优势：回声早衰减完就早返回，回声久就多等

#### silence（正常 VAD）

- 环境已稳定，正常等待用户开口
- 持续更新噪声底噪
- 检测到能量超过自适应阈值 → 进入 speech

#### speech（录制中）

- 开始缓冲音频数据
- 检测到连续静音超过 2 秒 → 结束录制
- 超过最大录制时长（15 秒）→ 安全截断
- **静音检测使用自适应阈值**（`max(energy_threshold, noise_floor * 2.0)`）而不是固定阈值，避免环境噪声稍大时静音检测失效

### 3.3 房间沉降（wait_room_settle）

用于播报唤醒回应后等待回声衰减的独立函数。

```python
def wait_room_settle(config: dict, settle_ms: int = 800)
```

- 启动 arecord 管道监听麦克风
- 与 VAD presilence 同样算法：建立噪声底噪 → 连续检测到 800ms 安静 → 返回
- 在 `_play_wake_ack()` 中调用，确保无论后续走 VAD 还是固定时长录音，回声都已衰减完毕

### 3.4 能量检测算法

```python
# 每帧计算 RMS 能量
energy = sqrt(mean(samples^2))

# 自适应噪声底噪（指数滑动平均）
noise_floor = 0.95 * noise_floor + 0.05 * energy

# 自适应阈值
threshold = max(energy_threshold, noise_floor * 2.0)
```

- `energy_threshold: 0.02` — 固定底噪（config 中配置）
- `noise_floor * 2.0` — 自适应部分，跟踪环境噪声变化

### 3.5 参数参考

```yaml
audio:
  # 录音增益
  capture_channel_gain: 8      # amixer 硬件增益
  wake_input_gain: 5.0          # KWS 软件增益
  asr_input_gain: 5.0           # VAD/ASR 软件增益

  # VAD
  vad_enabled: false            # 是否默认启用 VAD（CLI --vad 覆盖）
  vad_silence_timeout_ms: 2000  # 静音超时（ms）
  vad_min_record_ms: 1000       # 最短录制
  vad_max_record_ms: 15000      # 最长录制（安全上限）
  vad_energy_threshold: 0.02    # 能量检测阈值
  vad_frame_duration_ms: 30     # 帧长（ms）

  # 固定时长录音（VAD 关闭时使用）
  command_seconds: 6
```

### 3.6 回声问题修复

**问题**: 唤醒后 TTS 回应（"我在呢，有什么需要我帮助？"）通过喇叭播放后，被麦克风采集到，ASR 将回声当作用户语音识别。

**修复**: `_play_wake_ack()` 中添加 `wait_room_settle()`，播放结束后主动监听环境，等待回声衰减完毕才返回。不依赖固定 `time.sleep()`。

对应代码：

```python
def _play_wake_ack(self) -> None:
    ...
    speaker.close()
    # 自适应等待回声衰减，不等固定时间
    wait_room_settle(self.config)
```

### 3.7 CLI 使用

```bash
# VAD 模式（动态检测语音结束）
python voice_assistant.py listen-forever --vad
python voice_assistant.py listen --vad
python voice_assistant.py once --vad

# 固定时长模式（默认，兼容旧行为）
python voice_assistant.py listen-forever

# 指定时长
python voice_assistant.py listen-forever --seconds 5
```

`--vad`、`--seconds` 均支持直接传值为 None/有效值，由 orchestrator 处理默认逻辑。

---

## 4. 排查流程速查

### KWS 不灵敏

```
1. 听 debug WAV 声音是否正常
   ├─ 声音轻     → 提高 wake_input_gain
   ├─ 削波失真   → 降低 wake_input_gain
   └─ 声音正常   → 调参 keywords_score / keywords_threshold

2. 调参顺序
   ├─ 先保证 threshold 在 0.15-0.25（beam search 干净）
   └─ 再提高 score（从 1.0 开始逐渐加，直到灵敏）

3. 如果还是不行
   ├─ 检查 mixer_card: 4 是否匹配实际硬件
   ├─ 运行 arecord -l 查看可用录音设备
   └─ 尝试 --wake-mode stt（用 ASR 模型做唤醒，更准确但耗 CPU）
```

### VAD 录制异常

```
1. 录音太长（接近 max_record_ms）
   └─ 检查 energy_threshold 是否低于环境噪声底噪（看日志 noise_floor）
   └─ 确认 speech 状态使用自适应阈值（修复后的行为）

2. 录音太短或没录到
   └─ 检查 min_record_ms 设置
   └─ 检查 asr_input_gain 是否足够
   └─ 检查 VAD 录音前是否 wait_room_settle 正常完成

3. 录到回声
   └─ 确认 wait_room_settle 在 _play_wake_ack 中被调用
```

---

## 5. 相关文件索引

| 文件 | 内容 |
|---|---|
| `voice_assistant/wake.py` | KWS 检测器 (`SherpaKeywordWake`)、STT 唤醒回退 (`SttKeywordWake`) |
| `voice_assistant/audio_io.py` | 固定时长录音 (`AudioRecorder`)、VAD 录音 (`VadRecorder`)、扬声器播放 (`PcmSpeakerStream`)、房间沉降 (`wait_room_settle`) |
| `voice_assistant/audio_utils.py` | PCM 工具函数（增益、声道选择、重采样） |
| `voice_assistant/orchestrator.py` | 主协调器 (`VoiceAssistant`)、唤醒回应播报 (`_play_wake_ack`) |
| `voice_assistant/cli.py` | CLI 参数解析 |
| `config/default.yaml` | 所有配置参数 |
| `config/wake_keywords.txt` | 唤醒词音素序列 |
