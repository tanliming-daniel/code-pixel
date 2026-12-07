# Pixel Agent

独立进程读取固定分镜表和 Code 发布的素材清单。播放时间与生成顺序分开。Pixel 可以引用后续镜头首帧作为本镜尾帧。Code 不读取 Pixel 的结果，也不需要等待它。输出是可选的生成候选，剪辑器自行选择是否采用。

## 在仓库根目录试跑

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

## 状态与触发

上游先完整写入媒体，再原子替换一份与 example/state.json 同结构的清单。路径相对清单目录，不允许越界。Code 端暂未实现发布器，可由调用方写清单。文件未出现时按空状态处理。每次调用只读一份计划，修改计划后重启进程。

- code 镜头不会被本模块调度。hybrid 默认依赖自身 Code 底片的 ready 信号。depends_on 中的 code 和 hybrid 指向对应 Code 阶段。纯 Pixel 的叙事依赖不阻塞执行。refs 明确指定要上传的素材并自动增加依赖，顺序等于上传顺序。
- 输入模式 text 无素材，first 或 last 绑定一张图，pair 按首尾顺序绑定两张图，reference 使用图片或视频。源素材角色和生成用途独立，例如用 first_frame 作为 last。帧图需要上游提供，当前不自动抽帧。
- 每项依赖需要 ready、非空 version，绑定文件必须存在且非空。failed 标记 blocked。版本或素材内容改变后重新计算相应任务。依赖尚未就绪时不会阻塞其他镜头。
- 无 --execute 时只读预览。真实调用使用所给部署包的 /v1/videos 异步接口，目标地址从 MINIMAX_H3_BASE_URL 读取，模型和密钥可用 MINIMAX_H3_MODEL 和 MINIMAX_H3_API_KEY 设置。使用可信地址。执行会上传绑定的文件与提示词并可能产生费用。默认 16:9，短于 4 秒按 4 秒请求，保留原始生成结果，剪裁由下游负责。
- 在上面的命令后加 --execute --watch --interval 5 --out runs/pixel 以每 5 秒检查状态，直到 Ctrl+C。只加 --execute 时处理当前就绪任务，等待已提交任务完成后退出。每个输出目录使用一个进程。不要与上游共享同一个状态文件。
- pixel.json 汇总当前状态，镜头与输入摘要子目录保存 request.json、task.json 和 video.mp4。重启复用任务编号，已完成的相同请求不重复提交。旧版本任务可能继续在服务端运行，但不会作为当前版本发布。提交结果未知时保留 submission_unknown，先向服务端核实，避免重复扣费。失败后调整 seed 或提示词发起新尝试。

这里只消费 Code 输出，尚未实现 Pixel 之间的素材依赖、自动剪辑、生成质量审核或共享预算调度。
