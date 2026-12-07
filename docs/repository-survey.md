# 视频生成 Agent 的论文与仓库架构

调研日期为 2026-12-06。以下对照基于论文摘要、官方仓库说明、文件树和关键源码的静态阅读，未运行模型或复现实验。链接固定到本次查看的提交。仓库可能包含论文发表后加入的功能。

**建议用一条可复现的制作流水线组织项目，把“如何分配 Code 和 Pixel”单独做成可替换的规划策略。** 这样同一份唱片机分镜可以交给不同策略，保持渲染工具、模型和评价协议一致。

## 1. 三个仓库分别看什么

| 论文 | 代码的组织单位 | 最值得读的部分 |
| --- | --- | --- |
| [CineCrew](https://arxiv.org/abs/2609.07720) | 制作阶段、Agent、结构化蓝图 | [主流程](https://github.com/Ironieser/CineCrew/blob/3eac773704088f65ae2e24054c48fccbd4172f2d/src/pipeline.py) 如何在阶段之间传递状态并保存审片结果 |
| [ViMax](https://arxiv.org/abs/2606.07649) | 输入任务、场景、机位、镜头 | [剧本到视频](https://github.com/HKUDS/ViMax/blob/01b4696ebb54805dc465f5f815f5ee87891909d8/pipelines/script2video_pipeline.py) 如何把规划与生成分开，并按镜头组织素材 |
| [VideoCoCo](https://arxiv.org/abs/2607.27380) | Agent 技能、物理草稿、视频编辑推理 | [技能目录](https://github.com/micky-li-hd/VideoCoCo/tree/4afce26a7d012ece8cb3d7931d39117ecf741ade/skill) 如何把自然语言转为 Blender 可执行场景，再交给视频模型 |

### CineCrew 如何组织一条可检查的流水线

从 [run_dataset_story.py](https://github.com/Ironieser/CineCrew/blob/3eac773704088f65ae2e24054c48fccbd4172f2d/run_dataset_story.py) 和 [pipeline_settings.yaml](https://github.com/Ironieser/CineCrew/blob/3eac773704088f65ae2e24054c48fccbd4172f2d/configs/pipeline_settings.yaml) 开始读。主流程按配置中启用的阶段和顺序运行，通过共享上下文传递对象，关键步骤另存 JSON。

- [src/agents](https://github.com/Ironieser/CineCrew/tree/3eac773704088f65ae2e24054c48fccbd4172f2d/src/agents) 按职责拆分，如故事编辑、摄影、美术、技术指导、审片和制作执行。共用能力放在 skills，外部媒体服务放在 adapters。
- [src/schemas](https://github.com/Ironieser/CineCrew/tree/3eac773704088f65ae2e24054c48fccbd4172f2d/src/schemas) 分别描述资产、场景蓝图、审片意见和视频任务。主流程会写出 validation_report.json、dailies_report.json、video_jobs.json 和 video_results.json 等文件。
- **借鉴点**是把计划、检查意见和执行结果分开。S03 手指穿过唱片时，可以追查分镜有没有要求正确遮挡、执行时有没有传入对应条件、生成结果是否满足要求。

### ViMax 如何处理长视频和多个入口

[仓库根目录](https://github.com/HKUDS/ViMax/tree/01b4696ebb54805dc465f5f815f5ee87891909d8) 同时包含 main_idea2video.py、main_script2video.py 等任务入口，以及独立的 agent_runtime。后者包含会话、工具执行和 MCP 相关代码。研究复现可优先阅读任务入口和 pipelines。

- [interfaces](https://github.com/HKUDS/ViMax/tree/01b4696ebb54805dc465f5f815f5ee87891909d8/interfaces) 定义人物、场景、机位、镜头等数据。script2video_pipeline.py 中的 plan_text_artifacts 将人物与机位规划分别写入 characters.json 和 camera_tree.json。
- 后续按机位生成画面、按镜头生成视频，保存到 `shots/<idx>/video.mp4`，最后合并为 final_video.mp4。候选选择也有独立的 selection.json。
- **借鉴点**是让规划阶段能独立结束。先核对唱片机的出场次数、唱臂状态和转盘运动，再决定是否花费视频 API 预算。机位分组之外，还应记录同一资产跨机位、跨场景的复用。

### VideoCoCo 如何连接代码与像素

[官方仓库](https://github.com/micky-li-hd/VideoCoCo/tree/4afce26a7d012ece8cb3d7931d39117ecf741ade) 分开发布了 skill、data、docs 和 [inference/bench_infer](https://github.com/micky-li-hd/VideoCoCo/tree/4afce26a7d012ece8cb3d7931d39117ecf741ade/inference/bench_infer)。五项技能覆盖从物理规划到 Blender 草稿及编辑提示的流程。批量推理脚本与技能说明独立存放。

其 [数据说明](https://github.com/micky-li-hd/VideoCoCo/blob/4afce26a7d012ece8cb3d7931d39117ecf741ade/README.md) 用 manifest.jsonl 索引每个案例的源视频、目标视频和编辑指令。源视频保留运动与空间关系，生成模型负责生成写实画面。

**借鉴点**是保留生成前后的对应关系。对 S05 落针特写，可以同时比较直接使用渲染、以渲染为条件生成，以及只生成背景三种方案。检查针尖接触时刻、唱臂支点和标签图案是否改变。VideoCoCo 的串行方式可作为其中一条基线。

## 2. Code-Pixel 建议架构

下列目录为目标架构。已落地的部分和运行方式见[离线规划框架](framework.md)。首版可只用一个 Python 包，外部渲染器和视频服务通过适配器接入。

```text
code-pixel/
├── README.md
├── docs/                     研究方案、仓库调研、评测协议
├── configs/                  模型、预算、制作阶段与实验配置
├── examples/turntable/       唱片机需求、参考图、固定剧本与分镜
├── src/code_pixel/
│   ├── pipeline.py           控制执行顺序、恢复进度、限制重试
│   ├── schemas/              剧本、镜头、资产、制作计划、结果与审片意见
│   ├── agents/               编剧、导演、审片等需要模型判断的任务
│   ├── planning/             全片规划、逐镜基线、成本估计与重规划
│   ├── state/                资产版本、镜头依赖、时间线状态与实际开销
│   ├── backends/             Blender、Three.js、视频 API、合成与剪辑
│   └── prompts/              随实验版本保存的指令模板
├── experiments/              基线、消融、预算扫描和批量运行入口
├── evaluation/               质量、一致性、成本与编辑性评测
├── tests/                    时间线、依赖传播、预算统计的检查
└── runs/                     每次运行的产物，默认不纳入 Git
```

### 哪些决策交给 Agent

| 环节 | 需要判断的内容 | 可以直接用程序核查的内容 |
| --- | --- | --- |
| 剧本与分镜 | 叙事节拍、构图、何时切镜 | 总时长、镜头编号、资产引用是否合法 |
| 制作规划 | 提议可行的整镜或分层方案、判断可接受的改编 | 资产只计一次建立成本、汇总预算、检查依赖 |
| 执行与审片 | 评价自然度、定位视觉缺陷、提出修复方案 | 文件完整性、帧数、实际开销、受影响镜头集合 |

规划器读取整片分镜、当前资产库和剩余预算，输出每个镜头的制作方式、资产依赖、保留区域、成本预测和备选方案。执行器只消费当前生效的计划版本。审片发现问题后，先记录缺陷与实际开销，再由规划器决定是否修改后续任务。导演意图、实际观察和已确认的状态应分别保存。

### 一次唱片机实验应留下什么

```text
runs/<run_id>/
├── config.yaml               模型版本、预算、随机种子与代码提交
├── script.json               叙事事件与硬性要求
├── storyboard.json           锁定的分镜和时间线
├── assets.json               唱片机、唱片、客厅等资产及版本
├── plans/                    初始制作方案和每轮修订
├── shots/S03/                放碟镜头的预演、遮罩、候选、合成和审片记录
├── trace.jsonl               每次决策、工具调用、失败、重试和实际费用
├── metrics.json              各项评测结果
└── final.mp4                 最终成片
```

例如 S03 的一次失败应能回答三个问题。哪个版本的唱片和手部素材发生了穿插？为什么选择调整遮罩或重生成手部？这次返工花了多少钱，是否影响后续落针镜头？如果只改手部遮罩，S05 无需重做。如果改变唱片厚度，就要重新检查 S05 的针尖高度。

## 3. 第一轮研究应优先验证什么

固定同一份 storyboard.json、模型、候选工具和预算，分别运行固定规则、逐镜成本最小化、考虑未来复用的全片规划。三者共用执行器和评测器。另设纯 Code、纯 Pixel、全片先渲染后生成作为制作方式对照。

先改变唱片机后续出场次数，观察规划器何时愿意承担建模成本。再改变手部接触镜头比例，观察它何时切换到分层或整镜生成。记录失败样本与所有尝试费用，并做全片盲评。这样能区分规划策略、工具能力和额外采样各自带来的收益。
