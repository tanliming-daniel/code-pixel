# Pixel Agent

独立进程读取 Planner 已选分镜表和 Code 发布的素材清单。播放时间与生成顺序分开。Pixel 可以引用后续镜头首帧作为本镜尾帧。Code 不读取 Pixel 的结果，也不需要等待它。输出是可选的生成候选，剪辑器自行选择是否采用。

## 执行流程

每个镜头由同一个多模态模型负责选素材、编写提示词和审片。程序校验输入、限制预算并提交 H3。只读预览只检查依赖，离线回放使用记录的动作，两者都不会提交真实视频请求。详见[架构调研](docs/agentic-architecture.md)。

上游先写完素材，再原子替换清单。文件路径相对清单目录，缺失必需素材时该镜头等待。每次启动读取一次分镜表，修改计划后需重启。

### 只读预览

从仓库根目录运行。无需密钥、FFmpeg 或视频服务。预览只检查依赖和文件信息，不请求模型、不写任务记录。

```powershell
$env:PYTHONPATH = "src"
$p = "src/code_pixel/agents/pixel/example"
python -m code_pixel.agents.pixel "$p/agentic.json" --state runs/shared/state.json
python -m code_pixel.agents.pixel runs/turntable-v1/plans/000.json --bindings "$p/bindings.json" --state runs/shared/state.json
```

- [唱片机分镜](example/agentic.json)以 60 FPS 描述第 3–8 秒。时间窗 `[180, 300)` 表示第 3–5 秒可以加手，后 3 秒需要保持 Code 运镜。生成请求覆盖 5 秒。编辑范围用于提示与审片，未实现逐像素遮罩和自动剪辑。
- `depends_on` 等待指定 Code 阶段完成。`pixel.required` 指定必须就绪的素材，`pixel.optional` 允许缺失。素材 ID 采用 `S03.video` 格式，路径相对[清单](example/replay-state.json)目录。hybrid 必须带上本镜 Code 视频，S04 的可选首帧未发布也能启动。
- 直接输入 Planner 的已选计划时，程序会读取相邻的 `storyboard.json` 与 `script.json` 补全机位、时间和事件。通过 `--bindings` 可为分镜补充 `required`、`optional` 或 `intent`。旧版预填的 `input`、`prompt`、`refs` 已移除。生成方式、提示词和参考顺序由模型决定。首尾帧输入需要已发布的图片，检查时抽取的图片仅供决策。
- `inspect` 可以请求 1–6 个相对素材起点的秒数，`generate` 给出输入模式、有序素材 ID 和提示词，`stop` 结束并说明原因。模型不能直接提供文件路径、设置费用上限或提交视频。生成前检查引用、解码和[H3 参考素材规格](https://github.com/MiniMax-AI/MiniMax-H3#model-variants-and-input-specifications)。

### 本地回放和测试

```powershell
python -B -m unittest discover -s src/code_pixel/agents/pixel -t src -v
```

测试使用临时数据和本地 HTTP 服务，无需真实模型或媒体。完整回放需要 FFmpeg 在 PATH 内，也可以用环境变量 `FFMPEG` 指定可执行文件。下例使用本机已有的三段视频，仓库示例只包含 JSON。没有这些视频时可用自己的素材替换，保持清单中的相对路径。

```powershell
$d = Join-Path "runs" ("pixel-replay-" + [guid]::NewGuid())
New-Item -ItemType Directory -Force -Path "$d/v3","$d/v4" | Out-Null
Copy-Item "$p/replay*.json" $d
Copy-Item "creative/side-a/H3/run/v3/Code-03.mp4","creative/side-a/H3/run/v3/hands.mp4" "$d/v3"
Copy-Item "creative/side-a/H3/run/v4/hands.mp4" "$d/v4"
python -m code_pixel.agents.pixel "$p/agentic.json" --state "$d/replay-state.json" --replay "$d/replay.json" --out "$d/out"
```

回放对真实视频解码、抽帧。模型动作和评价由 [replay.json](example/replay.json) 预设，第一轮要求修改手部动作，第二轮返回 `needs_composite`。查看 `$d/out/replay/pixel.json` 中的 `simulated: true`。该结果只验证控制流程。重新执行最后一条命令可验证恢复，不会上传文件或生成新视频。

### 配置一个多模态模型

**Agent 模式要求模型支持多图输入与 JSON 文本输出。** 决策、素材检查和审片共用同一个 Chat Completions 客户端。请选择具备视觉能力的 GPT 或 Qwen 等模型。视频生成仍由 H3 执行。

下方 YAML 展示配置结构。CLI 直接读取环境变量，无需创建 YAML 文件。

```yaml
model:
  provider: openai_compatible
  model: ${LLM_MODEL}
  base_url: ${LLM_BASE_URL}
  api_key: ${LLM_API_KEY}
```

基础地址包含所需版本路径，例如 `https://host.example/v1`。无需鉴权的部署可省略 `LLM_API_KEY`。H3 仍使用 `MINIMAX_H3_BASE_URL`、可选的 `MINIMAX_H3_MODEL` 与 `MINIMAX_H3_API_KEY`。

首次有镜头需要决策或提交时，客户端用两张本地生成的纯色图检查多图输入。每个进程只检查一次，可能产生一次额外的模型费用，独立于每镜头决策轮数。检查失败时停止新提交，检查配置后重启。该检查无法保证复杂画面的识别质量。只读预览、等待素材和离线回放均不触发检查。

确认地址可信、密钥已注入环境且允许上传素材后，再使用以下命令。真实执行可能产生费用。同一多模态服务会收到镜头上下文、按需抽取的检查帧、候选帧和可用的底片对照帧。H3 收到生成提示词和选中的原始参考素材。

```powershell
python -m code_pixel.agents.pixel "$p/agentic.json" --state runs/shared/state.json --out runs/pixel --execute --watch --interval 5 --max-turns 6 --max-generations 2 --max-seconds 30
```

仅检查当前就绪任务时去掉 `--watch`，轮询等待默认上限为 1200 秒，可通过 `--timeout` 调整。每个输出目录仅运行一个进程。默认每镜头每版最多 6 轮决策，格式修复和检查都计入轮次。同一输出目录的同一镜头跨版本累计最多 2 次视频提交、30 秒请求时长。此处不计算货币成本或语言模型 token 费用。

### 结果与恢复

- 真实输出位于 `<out>/agentic/`。查看 `pixel.json` 汇总状态，`sessions/<shot>/<revision>/checkpoint.json` 保存模型动作、审片记录和进度，`requests/<shot>/<hash>/` 保存视频请求、任务编号和候选视频。清单版本变化会重新决策，提交前和发布前再次核对。使用相同输出目录重启可恢复任务。
- 下载成功后先检查时长。审片模型可以要求重试，指出需要修正底片或合成，或转人工复核。混合镜头的 `accepted` 需要编辑区及存在的受保护尾段有对应的底片和候选帧证据。抽样无法证明全片无穿模或切点速度完全连续。审片证据不足或返回格式无效时为 `unverified`。
- `needs_composite` 和 `needs_source` 分别交给合成和上游处理，模型主动停止时记录 `stopped` 和原因，不发布候选。Pixel 不改写 Code 资产。
- 查询连续失败 3 次进入 `poll_error`，重启后按原任务编号继续查询。提交结果不明时保留 `submission_unknown` 并阻止该镜头自动重发，需向服务端核实。变更输出目录会丢失原目录的去重与额度保护。
- 扩展入口见 [模型协议](contracts.py)、[Chat Completions 适配器](models/__init__.py)、[决策循环](agent.py)、[审片](review.py)与[请求记录](ledger.py)。其他协议需要适配器，视频参数校验和提示词目前面向 H3。
