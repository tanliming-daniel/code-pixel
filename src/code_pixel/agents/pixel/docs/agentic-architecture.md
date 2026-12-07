# Pixel Agent 仓库架构调研与设计建议

2026-12-07 · 基线 [Code-Pixel 1cc319d](https://github.com/tanliming-daniel/code-pixel/tree/1cc319d6c95c7d9693e9eb126fc68a00c8d0bed9/src/code_pixel/agents/pixel) · 设计提案，未接入新依赖

**建议保留现有 Worker，新增一个能看素材、选动作、根据结果修改决定的 Pixel Agent。** Planner 决定故事和制作路线。Code 独立生成可交付底片。Pixel 在给定镜头、可用素材和成本上限内决定如何补充画面。即使 Pixel 失败，也不能使已完成的 Code 任务失效。

先检验一个问题：在相同的参考素材和付费生成预算下，能基于视觉证据决定下一步的策略，能否比固定提示词和固定重试更可靠地完成局部编辑，同时保留原有运镜？

## 1. 同类仓库如何分工

以下观察来自官方仓库、技术文档与论文。固定提交链接便于复查，指向 main 的链接可能随上游变化。未运行外部项目或复现论文分数。

| 参考实现 | 在哪里读、实际做什么 | 对 Pixel 的启发 |
| --- | --- | --- |
| ViMax | [AgentLoop](https://github.com/HKUDS/ViMax/blob/01b4696ebb54805dc465f5f815f5ee87891909d8/agent_runtime/loop.py#L43-L144) 让模型选择工具，结果回到下一轮。[ToolExecutor](https://github.com/HKUDS/ViMax/blob/01b4696ebb54805dc465f5f815f5ee87891909d8/agent_runtime/tool_executor.py#L29-L46) 负责检查和记录工具执行 | 决策循环独立于视频制作流程。保留完整轨迹，只把必要证据送回模型 |
| Aurora | [样本处理](https://github.com/yeates/Aurora/blob/7bf4c534d1cbeb6d216fb5444110bf045d5eb947/aurora/agent.py#L644-L726) 抽帧、生成计划、选择参考图、按需提取遮罩。[计划归一化](https://github.com/yeates/Aurora/blob/7bf4c534d1cbeb6d216fb5444110bf045d5eb947/aurora/agent.py#L253-L285) 和 [API 适配](https://github.com/yeates/Aurora/blob/7bf4c534d1cbeb6d216fb5444110bf045d5eb947/aurora/agent_api.py#L159-L224) 分开 | 先判断编辑目标、区域、参考图用途。单次结构化规划可以作为独立实验基线 |
| CineCrew | [分镜审查](https://github.com/Ironieser/CineCrew/blob/3eac773704088f65ae2e24054c48fccbd4172f2d/src/agents/dailies_reviewer/dailies_reviewer_agent.py#L82-L177) 利用邻镜和签名；[生成后检查](https://github.com/Ironieser/CineCrew/blob/3eac773704088f65ae2e24054c48fccbd4172f2d/src/agents/production_operator/production_operator_agent.py#L291-L334) 用抽帧反馈修改请求并限制尝试次数 | 先查计划能否执行，再查真实画面；关键接触区间应加密抽帧。候选已生成与质量已通过分别记录 |
| smolagents | [多步循环](https://github.com/huggingface/smolagents/blob/d70f95ee6f03f670b05db903504b5d4c31d388c2/src/smolagents/agents.py#L542-L618) 有步数和终态校验，[memory.py](https://github.com/huggingface/smolagents/blob/d70f95ee6f03f670b05db903504b5d4c31d388c2/src/smolagents/memory.py#L51-L154) 记录动作、工具结果和错误 | 每次决策产生可回放的动作记录；限制决策轮数，单独限制付费生成次数 |
| OpenAI Agents SDK、Qwen-Agent | [Runner](https://github.com/openai/openai-agents-python/blob/main/docs/running_agents.md#the-agent-loop)、[Model 接口](https://github.com/openai/openai-agents-python/blob/main/src/agents/models/interface.py) 和 [Qwen FnCallAgent](https://github.com/QwenLM/Qwen-Agent/blob/main/qwen_agent/agents/fncall_agent.py#L66-L99) 展示模型、工具和循环边界 | 不用为 GPT 与 Qwen 各复制一份镜头流程。按部署能力选择工具调用或结构化动作 |
| Pydantic AI | [输出模式](https://github.com/pydantic/pydantic-ai/blob/main/docs/output.md)、[延迟工具](https://github.com/pydantic/pydantic-ai/blob/main/docs/deferred-tools.md)、[测试替身](https://github.com/pydantic/pydantic-ai/blob/main/docs/testing.md) | 让同一个动作协议支持真实模型和录制的模型输出。长任务等待期间可结束当前模型轮次 |
| LangGraph、Temporal | [检查点重放](https://docs.langchain.com/oss/python/langgraph/checkpointers#replay)、[中断恢复](https://docs.langchain.com/oss/python/langgraph/interrupts)、[外部操作幂等性](https://docs.temporal.io/develop/python/best-practices/error-handling#make-activities-idempotent) | 保存执行进度不保证外部请求只发生一次。付费提交与查状态分离，异常时先对账 |

**选型建议。** 目前已有文件状态、异步任务和单进程命令行，优先用小型 Python 决策循环和可注入的模型接口。若团队需要统一的模型校验与测试替身，可选择 Pydantic AI 作为适配层。若出现多分支人工复核、跨进程恢复或分布式调度需求，再评估 LangGraph 或 Temporal。第一轮实验无需同时引入多个运行时。

## 2. 现有代码可以保留什么

| 现有入口 | 当前行为 | 下一步建议 |
| --- | --- | --- |
| [worker.jobs](../worker.py) | 提前要求 prompt、input、refs，且把 H3 时长限制放在任务解析中 | 保留原始固定绑定路径。新路径先读镜头意图和可用资产，再由策略选取素材。具体时长限制移入视频后端 |
| [worker.resolve](../worker.py) | 只读 Code 清单，检查版本、路径、文件和输入类型 | 分开判断必需素材和可选素材。按需读取选定文件。清单未变时复用摘要，避免每轮重复读取整段视频 |
| [worker.advance](../worker.py) | 按请求摘要建目录，提交前独占声明，记录任务号，下载后原子替换 | 继续由程序掌管有费用的操作。分离已提交任务对账和当前计划，避免旧任务在上游改版后无人跟踪 |
| [worker.tick](../worker.py) | 每轮只读取一次 Code 快照，写出当前 pixel.json | 发布前重新核对版本；发布记录携带输入摘要，下游消费时再核对。旧结果标成 stale 并保留费用 |
| [h3.py](../h3.py) | 实现自托管 H3 的 multipart 请求与异步下载，只检查 MP4 文件头 | 将模式、参考数量、帧率和时长约束封装在适配器，另做媒体解码、时长、画幅和音轨检查 |
| [命令行](../__main__.py) | 从计划和可选绑定启动，支持预览和监听 | 默认保留 fixed；未来增加 agentic、replay 选项。预览不调用任何外部模型 |

当前 [示例计划](../example/plan.json) 的 S02 用 S04.first_frame 作尾帧，验证了生成顺序可以不同于播放顺序。实际影片中如果 S02 紧接 S03，应先检查该绑定在语义上是否合理。素材可用不代表它适合切点。对于固定计划 `plans/000.json` 这类本地运行产物，应额外关联同次运行的 storyboard.json 与 script.json，补回镜头的事件、时码和机位。只读计划行会缺少这些信息。

## 3. 推荐目录和依赖方向

以下均为 Pixel 包内的增量设计。保留现有 CLI、worker.py、h3.py 和固定模式测试。文件名表示职责，无需先建大量空目录。

```text
src/code_pixel/agents/pixel/
├── __main__.py          # 只组装配置、策略、服务和输出位置
├── worker.py            # 依赖检查、调度、提交、轮询与恢复
├── agent.py             # 输入观测，运行有限轮决策，遇到外部等待即返回
├── contracts.py         # ShotIntent、Observation、Action、Finding、Verdict
├── context.py           # 从计划、资产清单和邻镜截取本次决策所需信息
├── policy.py            # 固定、一次规划、反馈修正三种可互换策略
├── models/              # 决策和审片模型的协议、适配器、能力声明
├── tools/               # 读素材、抽帧、比较、估价，按白名单注册
├── h3.py                # 保留部署协议，作为首个 VideoProvider
├── review.py            # 合成画面检查、缺陷定位、证据充分性
├── ledger.py            # 输入版本、付费请求、任务号、候选和实际消耗
├── prompts/             # 角色、决策动作、H3 模式与审片规则分开版本化
├── example/             # 旧计划、意图式计划、可回放的失败轨迹
└── tests/               # 模型契约、状态机、故障恢复、视觉回归
```

```mermaid
flowchart TD
    P[固定 Planner 输出] --> W[Worker]
    C[Code 只读素材清单] --> W
    W -->|新输入版本或新观察| A[Pixel 决策循环]
    A -->|查询证据| T[只读工具]
    T --> A
    A -->|提出生成规格| G[参数与预算校验]
    G -->|通过| H[Worker 提交并保存任务号]
    H --> V[视频后端]
    V -->|完成| R[检查原始视频和合成结果]
    R -->|缺陷与证据| A
    R -->|满足要求| F[复核版本并发布候选]
    G -->|无法执行| B[等待、退回底片或请求人工检查]
```

**禁止反向等待。** 生成依赖指向具体产物，如 S03.code.video@v7。叙事关系只用于补充上下文。S03.pixel 等待本镜底片不会形成环，因为 S03.code 不等待 S03.pixel。可选的下一镜参考图缺失时，策略可以继续；若它是必须满足的边界，则先等待。不能将前后镜头的所有叙事依赖直接升级为生成依赖。

## 4. 最小决策协议

Planner 只负责镜头语义、允许修改的内容、硬约束和预算。以下是建议在 Pixel 内部归一化的表示，当前 CLI 尚不能直接解析。若现有分镜表缺字段，先通过 Pixel 自己的绑定文件补充。

```json
{
  "shot": "S03",
  "mode": "hybrid",
  "timeline": {"fps": 60, "start": 180, "end": 480},
  "intent": "双手放下唱片并退出，镜头继续推进至唱纹",
  "required": ["S03.code.video"],
  "optional": ["S04.code.first_frame", "S04.code.opening_clip"],
  "edit_window": [180, 300],
  "preserve": ["主轴和唱片几何", "相机轨迹", "转速与相位", "第 8 秒边界"],
  "limits": {"model_turns": 6, "paid_submissions": 2}
}
```

示例使用 26 秒广告的全片帧号与左闭右开区间。示例上限仅供实验配置。S03 持续 5 秒，允许编辑前 2 秒。**成片长度、允许修改时段和模型请求时长分开保存**。H3 的 [公开规格](https://github.com/MiniMax-AI/MiniMax-H3#system-overview) 支持 4–15 秒、24 FPS；本地部署仍应以探测结果为准。请求 5 秒参考视频也可以只采用前 2 秒生成区域，后续全部沿用原始 Code。精确首尾帧模式和多参考模式分开验证，参考图不能充当硬性对齐保证。参考对象和保留要求可映射到 [H3 多参考写作规范](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/skills/h3-prompt-writing/references/ref-en.txt)。

| 动作 | 谁决定 | 执行与限制 |
| --- | --- | --- |
| inspect | 模型提出需要哪些证据 | 本地工具只接受清单内素材 ID、帧区间、裁剪区域，返回关键帧和时间戳 |
| propose_generation | 模型给出模式、参考用途、生成提示词、预计使用时段 | 程序校验模型能力、资产版本、预算、输出格式和重复请求；只由 Worker 发起 POST |
| inspect_candidate | 模型指出应复核位置 | 程序核对媒体参数和视觉差异，VLM 对指定帧窗给出有证据的判断 |
| revise | 模型选择修复方式 | 优先区分生成、遮罩、时间对齐和上游底片缺陷。只在需要新视频时扣减生成额度 |
| finish | 模型建议接受、退回或人工检查 | 发布必须通过硬约束与版本校验。纯 Pixel 无可用底片时标记缺失，不能伪造完成 |

例：工具发现主轴在原生成片中对齐，合成后才出现双影，应输出修正遮罩或时间对齐的建议。只有手指在原生成片中就穿过盘面，且剩余额度允许，才考虑重写接触动作重新生成。若底片的唱片几何已穿过转盘，输出给 Planner 的诊断，停止消耗视频额度。Pixel 只交付候选与修复建议，修改 Code 资产由上游决定。

## 5. 模型替换边界

| 接口 | 职责 | 接入前需实际验证 |
| --- | --- | --- |
| DecisionModel | 例如 GPT 或 Qwen，输入镜头上下文与可用动作，输出一个 Action | 工具参数、严格结构化输出、错误修复、上下文限制 |
| VisualReviewer | 支持视觉的模型，输入对照帧和审片条目，输出带帧区间的 Finding | 多图顺序、帧定位能力、遮挡判断、低置信度时能否弃权 |
| VideoProvider | 例如已有 H3，提供能力声明、请求提交、查状态和下载 | 视频编辑、关键帧控制、参考上限、计费、种子和任务 ID |

先实现一个经过契约测试的 OpenAI-compatible Chat Completions 适配器，再按需求增加其他协议。兼容请求格式不等于支持相同的工具、多图和严格 JSON Schema，详见 [模型兼容性说明](https://openai.github.io/openai-agents-python/models/#structured-outputs-support)。原生工具能力不足时，允许只返回 JSON 动作，经本地校验和有限次数修复后执行。若没有视觉能力，转交独立审片模型或标记 unverified。绝不根据纯文字描述宣称真实画面合格。

模型只能引用公开给本次镜头的资源编号。凭据、任意文件路径、外部地址、执行命令和预算上限都不作为模型可写参数。视频字幕、文件元数据和供应商返回的文本按观测数据处理。

## 6. 什么时候唤醒、如何恢复

1. **素材事件。** 初版沿用轮询。只在新版本满足必需条件、工具完成、审片有新证据或明确要求复核时触发决策。等待期间不反复请求 LLM。文件发布顺序为媒体先写完、清单后原子替换。
2. **按版本冻结决策。** 输入摘要包含镜头意图、所选素材摘要、策略、模型、模板版本和预算配置。相关输入相同则复用已经校验的决定。付费请求另按实际视频参数和素材摘要去重，避免切换决策模型后重复购买相同候选。
3. **处理不确定性。** 网络失败后按任务 ID 恢复查询。提交可能成功但响应丢失时进入 submission_unknown，优先按服务端幂等键或查询接口核实。若部署不支持查询，人工确认前不自动重复 POST。传输重试、格式修复与主动购买新候选分别计数。
4. **发布。** downloaded 表示文件已落盘，accepted 表示经过审核，unverified 表示证据不足。生成过程中素材更新时，原任务仍要对账，旧产物标记 stale。发布前复核当前版本，输出携带版本以便下游拒绝过期结果。
5. **预算。** 生成前预留额度，实际完成后对账；超时未明时保留预留。限制模型轮次、付费提交次数、总成本和等待期限。失败或无法确认时保留原底片和诊断记录。

## 7. 唱片机的回归测试与论文实验

将 V1–V4 作为故障案例库，不能直接拿不同版本的效果差异证明策略有效。版本间的底片、机位、提示词、合成和时间处理都在变化。建议固定同一个 Blender 底片和同一个评测协议。

| 检查点 | 观察什么 | 怎么判 |
| --- | --- | --- |
| 3–5 秒接触 | 对照 Code、H3 原片和合成结果，在落平前后、松手时密集抽帧 | 检查手指是否被夹入盘缝、遮挡方向是否反转、主轴是否连续。2D 画面不能证明真实三维碰撞，模糊时提交人工复核 |
| 5–8 秒推进 | 对齐时间戳，比较盘心、标签角度、边缘椭圆和高光轨迹 | 分开计量机位漂移和盘面旋转偏差。重编码容差用纯 Code 重编码对照标定 |
| 第 8 秒切点 | 对比切点两侧多个连续帧和 Blender 预期轨迹 | 同时检查位置、运动方向、速度与重帧。单张首帧只能提供构图目标，无法证明速度连续 |
| 执行可靠性 | 录制 ready 重复通知、版本切换、提交超时、审片异常 | 相同输入不产生第二次付费请求，旧版本不发布，无法评估不自动通过 |

先用固定工具结果和录制的模型动作离线回放，做四组递进对照：固定绑定；模型一次选参考与提示词；加入按需查看素材；加入生成后验证与修复。另加同等调用上限的盲重采样对照，区分反馈收益与多采样收益。统一底片、提示信息、后端、素材权限和预算，报告成功率、保护区域误差、切点速度偏差、实际生成秒数、总成本及失败占比。不同任务、随机种子和模型分开报告，最终评审独立于提出重试的模型。

相关研究已经涉及[视频生成工具选择与验证](https://arxiv.org/abs/2609.24997)、[将感知结果压缩后返回代码生成流程](https://arxiv.org/abs/2611.34237)以及[按审核标准收集视觉证据](https://arxiv.org/abs/2608.05485)。因此应把研究问题具体化到受保护的 Code 区域、时间边界与有限预算下的修复选择。评测同时保留动作轨迹与最终环境结果，可参考[智能体评测方法](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)。

## 8. 推荐迁移顺序

1. **先让决策可替换。** 保持旧命令和七项测试，增加固定策略、脚本化假模型及只读回放。验收要求是旧计划的请求语义不变、零外部请求。
2. **再接 GPT 和 Qwen。** 在同一个 S03 输入上验证两种模型能输出可校验动作，非法引用、超预算和无效参数都不触发视频请求。
3. **补齐视觉反馈。** 分别检查生成片和合成片。构造穿模、遮罩错位、切点跳跃和无需重试四类样例，要求输出证据与不同修复动作。
4. **最后接真实付费闭环。** 保持显式执行开关，验证重启、素材更新、超时语义、预算停止和人工复核，再扩展其他视频后端。

上述为后续实现建议。当前仓库已经具备固定策略的执行基础，本次仅增加这份调研说明。
