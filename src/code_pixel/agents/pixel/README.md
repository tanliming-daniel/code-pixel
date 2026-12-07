# Pixel Agent

独立进程读取固定分镜表和 Code 发布的素材清单。播放时间与生成顺序分开。Pixel 可以引用后续镜头首帧作为本镜尾帧。Code 不读取 Pixel 的结果，也不需要等待它。输出是可选的生成候选，剪辑器自行选择是否采用。

## 模型决策模式

`--strategy agentic` 开启逐镜头决策。默认策略仍为 `fixed`。两者只读取 Code 清单，互不复用输出目录。[架构调研](docs/agentic-architecture.md)记录了设计目标，下文描述已实现的功能。

### 只读预览

从仓库根目录运行。无需密钥、FFmpeg 或视频服务。预览只检查依赖和文件信息，不请求模型、不写任务记录。

```powershell
$env:PYTHONPATH = "src"
$p = "src/code_pixel/agents/pixel/example"
python -m code_pixel.agents.pixel "$p/agentic.json" --strategy agentic --state runs/shared/state.json
python -m code_pixel.agents.pixel runs/turntable-v1/plans/000.json --strategy agentic --bindings "$p/bindings.json" --state runs/shared/state.json
```

- [唱片机分镜](example/agentic.json)以 60 FPS 描述第 3–8 秒。时间窗 `[180, 300)` 表示第 3–5 秒可以加手，后 3 秒需要保持 Code 运镜。生成请求覆盖 5 秒。编辑范围用于提示与审片，未实现逐像素遮罩和自动剪辑。
- `depends_on` 等待指定 Code 阶段完成。`pixel.required` 指定必须就绪的素材，`pixel.optional` 允许缺失。素材 ID 采用 `S03.video` 格式，路径相对[清单](example/replay-state.json)目录。hybrid 必须带上本镜 Code 视频，S04 的可选首帧未发布也能启动。
- 直接输入 Planner 的已选计划时，程序会读取相邻的 `storyboard.json` 与 `script.json` 补全机位、时间和事件。旧绑定中的 `refs` 默认成为必需素材，`prompt` 提供写作提示。模型从清单中选取参考与生成模式。首尾帧输入需要已发布的图片，检查时抽取的图片仅供决策。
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
python -m code_pixel.agents.pixel "$p/agentic.json" --strategy agentic --state "$d/replay-state.json" --replay "$d/replay.json" --out "$d/out"
```

回放对真实视频解码、抽帧。模型动作和评价由 [replay.json](example/replay.json) 预设，第一轮要求修改手部动作，第二轮返回 `needs_composite`。查看 `$d/out/replay/pixel.json` 中的 `simulated: true`。该结果只验证控制流程。重新执行最后一条命令可验证恢复，不会上传文件或生成新视频。

### 接入决策、视觉和视频模型

| 角色 | 环境变量 | 部署要求 |
| --- | --- | --- |
| 决策 | `LLM_BASE_URL`、`LLM_MODEL`、可选 `LLM_API_KEY` | 兼容 Chat Completions 的 GPT、Qwen 等部署。基础地址包含所需版本路径，例如 `https://host.example/v1`。返回单个 JSON 动作 |
| 审片 | `VLM_BASE_URL`、`VLM_MODEL`、可选 `VLM_API_KEY` | 支持多张 JPEG data URL 与 JSON 文本响应。可与决策使用同一个多模态部署，需分别配置 |
| 生成 | `MINIMAX_H3_BASE_URL`、可选 `MINIMAX_H3_MODEL` 和 `MINIMAX_H3_API_KEY` | 自托管 H3 服务根地址，客户端追加 `/v1/videos` |

确认地址可信、密钥已注入环境且允许上传素材后，再使用以下命令。真实执行可能产生费用。决策服务默认只收到结构化上下文，添加 `--vision` 后可收到检查帧。配置审片服务后它会收到候选帧和可用的底片对照帧。H3 收到生成提示词和选中的原始参考素材。

```powershell
python -m code_pixel.agents.pixel "$p/agentic.json" --strategy agentic --state runs/shared/state.json --out runs/pixel --execute --watch --interval 5 --max-turns 6 --max-generations 2 --max-seconds 30
```

仅检查当前就绪任务时去掉 `--watch`，轮询等待默认上限为 1200 秒，可通过 `--timeout` 调整。每个输出目录仅运行一个进程。默认每镜头每版最多 6 轮决策，格式修复和检查都计入轮次。同一输出目录的同一镜头跨版本累计最多 2 次视频提交、30 秒请求时长。此处不计算货币成本或语言模型 token 费用。

### 结果与恢复

- 真实输出位于 `<out>/agentic/`。查看 `pixel.json` 汇总状态，`sessions/<shot>/<revision>/checkpoint.json` 保存模型动作、审片记录和进度，`requests/<shot>/<hash>/` 保存视频请求、任务编号和候选视频。清单版本变化会重新决策，提交前和发布前再次核对。使用相同输出目录重启可恢复任务。
- 下载成功后先检查时长。审片模型可以要求重试，指出需要修正底片或合成，或转人工复核。混合镜头的 `accepted` 需要编辑区及存在的受保护尾段有对应的底片和候选帧证据。抽样无法证明全片无穿模或切点速度完全连续。缺少审片模型或证据不合格时为 `unverified`。
- `needs_composite` 和 `needs_source` 分别交给合成和上游处理，`fallback` 表示保留 Code 底片。Pixel 不改写 Code 资产。纯 Pixel 镜头无法回退到底片时转人工处理。
- 查询连续失败 3 次进入 `poll_error`，重启后按原任务编号继续查询。提交结果不明时保留 `submission_unknown` 并阻止该镜头自动重发，需向服务端核实。变更输出目录会丢失原目录的去重与额度保护。
- 扩展入口见 [模型协议](contracts.py)、[Chat Completions 适配器](models/__init__.py)、[决策循环](agent.py)、[审片](review.py)与[请求记录](ledger.py)。其他协议需要适配器，视频参数校验和提示词目前面向 H3。

## 固定模式试跑

```powershell
$env:PYTHONPATH = "src"
$p = "src/code_pixel/agents/pixel/example"
python -m code_pixel.agents.pixel "$p/plan.json" --state "$p/state.json"
python -m unittest code_pixel.agents.pixel.test_pixel code_pixel.agents.pixel.test_http -v
```

示例没有附带媒体，因此 S02 等待 S04 首帧，S03 等待本镜 Code 底片。直接使用现有 Planner 输出时，额外提供提示词与素材绑定。Planner 的原始 storyboard.json 只有候选方案，需使用已选定路线的计划文件。

```powershell
python -m code_pixel.agents.pixel runs/turntable-v1/plans/000.json --bindings "$p/bindings.json" --state runs/shared/state.json
```

### 固定模式的状态与触发

上游先完整写入媒体，再原子替换一份与 example/state.json 同结构的清单。路径相对清单目录，不允许越界。Code 端暂未实现发布器，可由调用方写清单。文件未出现时按空状态处理。每次调用只读一份计划，修改计划后重启进程。

- code 镜头不会被本模块调度。hybrid 默认依赖自身 Code 底片的 ready 信号。depends_on 中的 code 和 hybrid 指向对应 Code 阶段。纯 Pixel 的叙事依赖不阻塞执行。refs 明确指定要上传的素材并自动增加依赖，顺序等于上传顺序。
- 输入模式 text 无素材，first 或 last 绑定一张图，pair 按首尾顺序绑定两张图，reference 使用图片或视频。源素材角色和生成用途独立，例如用 first_frame 作为 last。帧图需要上游提供，当前不自动抽帧。
- 每项依赖需要 ready、非空 version，绑定文件必须存在且非空。failed 标记 blocked。版本或素材内容改变后重新计算相应任务。依赖尚未就绪时不会阻塞其他镜头。
- 无 --execute 时只读预览。真实调用使用所给部署包的 /v1/videos 异步接口，目标地址从 MINIMAX_H3_BASE_URL 读取，模型和密钥可用 MINIMAX_H3_MODEL 和 MINIMAX_H3_API_KEY 设置。使用可信地址。执行会上传绑定的文件与提示词并可能产生费用。默认 16:9，短于 4 秒按 4 秒请求，保留原始生成结果，剪裁由下游负责。
- 在上面的命令后加 --execute --watch --interval 5 --out runs/pixel 以每 5 秒检查状态，直到 Ctrl+C。只加 --execute 时处理当前就绪任务，等待已提交任务完成后退出。每个输出目录使用一个进程。不要与上游共享同一个状态文件。
- pixel.json 汇总当前状态，镜头与输入摘要子目录保存 request.json、task.json 和 video.mp4。重启复用任务编号，已完成的相同请求不重复提交。旧版本任务可能继续在服务端运行，但不会作为当前版本发布。提交结果未知时保留 submission_unknown，先向服务端核实，避免重复扣费。失败后调整 seed 或提示词发起新尝试。

固定模式只消费 Code 输出，不包含视觉审片和决策重试。两种模式均未实现 Pixel 之间的素材依赖、自动剪辑或跨镜头预算调度。
