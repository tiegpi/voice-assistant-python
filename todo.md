# 中文语音问答助手 TODO

目标：通过已配置好的板载麦克风接收中文语音指令，识别唤醒词和问题文本；将文本交给本地 Qwen LLM；再把模型回答用中文 TTS 合成为语音，并通过已配置好的外接喇叭模块播放。

## 0. 已确认条件

- [x] Qwen3-VL LLM 离线推理包已在当前目录：
  - `demo`
  - `qwen3-vl-2b-instruct_w8a8_rk3588.rkllm`
  - `librkllmrt.so`
- [x] 板载麦克风已配置：
  - ALSA 录音设备：`hw:4,0`
  - 文档见 `onboard_mic_status.md`
- [x] 外接喇叭模块已配置：
  - 文档见 `speaker_status.md`
  - 当前接线记录为只接 `SPK_R`
  - 播放链路需要按该文档复核，不再称为"板载喇叭"

## 1. 当前最终约束

- [x] STT 必须中文。
- [x] TTS 必须中文；已从不可懂的 VITS 方案切换到中文 `matcha-icefall-zh-baker` + `vocos-22khz-univ.onnx`。
- [x] STT/TTS 优先本地离线，不走联网服务。
- [x] 必须做唤醒词或关键词检测。
- [x] 先不做 `systemd service`。
- [x] 不保存回答文本日志。
- [x] 不保存无效录音。
- [x] 整个流程的中间文件都放进 `/tmp`。

## 2. 架构

纯语音流程：

```text
麦克风流
  -> 本地唤醒词检测
  -> 录制一次有效中文指令到 /tmp
  -> 本地中文 STT
  -> Qwen LLM wrapper
      -> 启动交互式 demo
      -> 写入问题文本
      -> 流式捕获回答
  -> 按句调用本地中文 TTS
  -> 直接转 raw PCM 写入外接喇叭播放
  -> 删除 /tmp 中本轮临时文件
```

说明：麦克风可以常驻监听，但不需要持续写硬盘。监听阶段只在内存里跑唤醒词；只有命中唤醒词后，才把本轮有效语音短片段写到 `/tmp` 送给 STT。

## 3. 模块选择

### 3.1 唤醒词 / 关键词检测

- [x] 首选：`sherpa-onnx` KWS
  - 原因：同一项目覆盖 ASR、TTS、VAD、KWS，适合减少模块数量。
- [x] 保底：先用 STT 流式识别关键词（`SttKeywordWake`）

### 3.2 中文 STT

- [x] 首选：`sherpa-onnx` 中文 ASR

### 3.3 中文 TTS

- [x] 首选：`sherpa-onnx` 中文 TTS
  - 当前默认使用 Matcha Baker 中文模型，Vocos 作为声码器。

## 4. Qwen demo 交互适配

第一版 `QwenRunner` 行为：

```text
输入：
  image_path（占位图）
  text

步骤：
  1. 按 image_path 启动 ./demo
  2. 等待进入 user prompt
  3. 写入 text + "\n"
  4. 捕获 robot 回答，同时按句流式回调
  5. 不保存回答日志
  6. 每句交给 TTS，直接转 raw PCM 写入 aplay stdin 播放
  7. 回答后退出 demo
```

## 5. 临时文件策略

所有中间文件放 `/tmp/qwen_voice_assistant/`：

```text
/tmp/qwen_voice_assistant/
  wake_chunk_*.wav        # 可选，默认不保留
  command_*.wav           # 本轮有效指令，STT 后删除
```

默认策略：

- [x] 无效录音不落盘。
- [x] 有效指令音频只临时放 `/tmp`，STT 后删除。
- [x] 回答 TTS 不落盘，只用内存 raw PCM 流写入外接喇叭播放。
- [x] 不保存回答文本日志。

## 6. 外接喇叭播放

播放模块名为 `PcmSpeakerStream`，注释和文档中明确写"外接喇叭模块"，不要写"板载喇叭"。

已验证可用播放命令：

```bash
aplay -q -D plughw:4,0 -t raw -f S16_LE -r 44100 -c 2
```

说明：`hw:4,0` 会拒绝当前 TTS 播放参数，`plughw:4,0` 加上播放前在内存中转为 44100Hz 双声道 PCM 可以稳定输出，所以配置中默认使用 `plughw:4,0`。

## 7. 实施阶段

- [x] Phase 1：安装并验证本地中文 STT/TTS/KWS
- [x] Phase 2：验证 Qwen 交互式 wrapper
- [x] Phase 3：整合单次完整流程
- [x] Phase 4：项目简化，移除摄像头和视觉相关功能

## 8. 当前不做

- [ ] 不做联网 STT/TTS。
- [ ] 不做 systemd service。
- [ ] 不保留回答文本日志。
- [ ] 不保留无效录音。
- [ ] 不强行改 `demo` 二进制。

## 9. 需要下载安装到本机的东西

- [x] 本地中文 STT/TTS/KWS 运行框架：`sherpa-onnx`
- [x] 中文 ASR 模型
- [x] 中文 TTS 模型/声音
- [x] 中文/英文 KWS 模型
- [x] Python 侧进程交互库：`pexpect`

## 10. 建议固定决策

- STT/TTS/KWS：优先本地 `sherpa-onnx` 中文方案。
- 唤醒词：必须做，优先复用 `sherpa-onnx` KWS；不行再换独立唤醒词。
- Qwen：先用交互式 `demo`，写 wrapper 驱动 stdin/stdout。
- 中间文件：全部 `/tmp/qwen_voice_assistant/`，用完删除。
- 服务化：暂时不做。
