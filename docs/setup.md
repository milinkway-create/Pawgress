# Pawgress 本地安装与运行

需要 Python 3.11+。所有命令在仓库根目录执行。

## 首次安装

```bash
git clone https://github.com/milinkway-create/Pawgress.git
cd Pawgress
# PR 合并前查看本轮修改：
git switch codex/existing-project-editor
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

PR 合并后使用 `main`。Windows 创建环境可运行 `py -3.11 -m venv .venv`，PowerShell 激活命令为 `.venv\Scripts\Activate.ps1`。浏览器打开 Streamlit 打印的地址，通常是 `http://localhost:8501`；停止程序用 Ctrl+C。

macOS/Linux 可用 `sh scripts/start.sh` 启动，它优先使用 `.venv/bin/python`。脚本不自动安装依赖或下载模型。

## 启用 AI

安装并启动 [Ollama](https://ollama.com/download)，在另一个终端运行：

```bash
ollama pull qwen3:4b
# 仅在 Ollama 应用尚未运行时启动服务：
ollama serve
```

macOS/Linux 也可用唯一的模型启动脚本 `sh scripts/start_model.sh`。应用 **Settings → Check model connection** 确认模型存在，可先点 **Load model now** 预加载。

界面的 Generate plan 与 Chat 均调用同一个 HTTP 客户端。Ollama 是单独的模型服务，不再额外安装 Python ollama SDK。AI 失败会显示错误；不会偷偷替换成固定答案。

## 阶段详细程度

生成前可选 Milestone detail：Auto 由 AI 自行决定；Low 为 3–5 个阶段；Medium 为 5–9 个；High 为至少 10 个；As many as useful 让 AI 尽量细分有意义的阶段，避免重复凑数。5 同时属于 Low 和 Medium，按用户给出的范围保留。

阶段日期和各阶段天数仍由 AI 决定，不平均分配。越详细通常等待越久；高详细程度会获得更大的输出空间。选择会随新项目一起保存，旧项目默认 Auto。

## 快速验收

1. 无模型时点击 **Explore with an example**，审核并勾选确认后 **Save plan**。
2. 更新任务状态、开始/结束专注、重启应用，确认保存成功。结束专注只保存时长；完成任务需另外确认。
3. 模型启动后输入目标、项目开始日和截止日。AI 自行决定阶段数量与各阶段起止日，审核页会显示天数与分配理由。审核、保存；把一项任务改成 Blocked，再问 Chat 当前进度并查看工具证据。
4. 开发测试与模型评估命令统一见 [README](../README.md)；课堂展示见 [Week 9 指南](week9-demo.md)。

生成时会区分模型加载、生成和修正，并显示实际等待进度；模型预加载后保持 15 分钟。输出改为简短的项目第几天范围，再精确换算成日历日期，减少长解释与日期重复；不会平均分配工期。

AI 不固定拆成三阶段，也不把工期平均分配。显示的阶段天数按 AI 选择的起止日计算，包含首尾日期；独立阶段可由 AI 判断并解释重叠。日期冲突时 AI 自动修正一次；仍无效则显示错误，不由代码另造时间表。

旧数据库自动新增可空字段，不会重建或删除已有项目；旧计划未记录的开始日期和理由不会被编造。

## 配置与数据

| 环境变量 | 默认值 | 含义 |
| --- | --- | --- |
| `PAWGRESS_DB_PATH` | `data/local/pawgress.sqlite3` | 当前电脑的数据库 |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | 模型地址 |
| `PAWGRESS_MODEL` | `qwen3:4b` | 已下载模型 |
| `PAWGRESS_TIMEZONE` | `America/Los_Angeles` | 进度日期和专注显示时区 |

Settings 可保存相同偏好；环境变量优先。数据库、聊天记录和模型下载不提交 Git。这里没有共享账户系统；换电脑不会自动同步项目。若主动改用远程模型地址，提示词会发送到该地址。

## 故障排查与可选演示

- 连不上模型：确认 Ollama 已启动、地址正确；检查 `ollama list`，缺少模型先下载。
- 模型超时：先在 Settings 点 Load model now，确认模型已加载；展示机需要足够内存和算力。小模型测试结果不能代替默认模型的验收。
- 计划无效：阅读错误提示、调整目标或日期后重新生成。无效计划不会保存。
- 云端的 `127.0.0.1` 指云服务器自身；要在线部署，需要服务器能访问的模型端点与持久化数据存储。

可选命令不参与正常应用启动：

```bash
python -m scripts.agent_demo --inspect --project at-risk  # 模拟快照，无模型调用
python -m scripts.agent_demo --project at-risk           # 真实模型 + 模拟数据
python -m scripts.demo_minyun_storage --reset             # 独立示例数据库与 CSV
python -m scripts.demo_minyun_storage --show
```

存储演示只重建 `data/local/minyun_showcase.sqlite3`，不修改正常应用数据库。示例 CSV 是 SQLite 的导出，不是第二份事实来源。

## 自然语言聊天和项目管理

聊天可直接输入普通句子，例如 `im tired, only got 20 mins`、`这个任务卡住了，先做什么？`，不需要固定命令。聊天读取最新项目资料后只调用一次模型，校验最终答案后再显示；回复保留粗体标题。模型较小或硬件较慢时仍可能误解或等待，不能保证每句话都正确。

在已保存项目顶部展开 **Manage project · edit dates or delete**：

- 修改 **Project deadline**，点击 **Save project changes**。
- 如果截止日期提前，展开 **Edit milestones and tasks**，一起调整冲突的阶段/任务日期再保存。系统检查日期一致性，但不平均分配或自动挪动日期。
- 删除项目：勾选永久删除确认，再点击 **Delete project**。会删除该项目的任务、聊天、奖励、专注记录及正在运行的专注计时；其他项目不受影响。

聊天只提供建议，改日期和删除必须通过上述按钮操作。

## 已安装旧版本：更新并打开现有项目编辑

GitHub 合并不会自动更新你电脑上正在运行的程序。先在运行 Streamlit 的终端按 **Ctrl+C**，再在原来项目目录执行：

```bash
git switch main
git pull --ff-only
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

不要换数据库路径或删除数据库。打开 **Settings**，确认版本为 **2026.10.31.4**。如果仍看到旧聊天输入提示或 `The model must request exactly one schedule tool`，先确认启动的是刚更新的目录。

在左侧选择一个已有项目，点击 **Edit selected project**（或 **Edit project** 导航）。可修改项目名、目标、开始日期、截止日期；展开 **Edit milestones and tasks** 可修改现有阶段/任务的文字和日期，点击 **Save project changes**。旧数据库和没有开始日期的旧项目也可编辑。更改目标不会自动重新生成计划；进度、专注记录和奖励保留。

再次点击同一个未回复的问题会重试，不新增相同的用户气泡。旧聊天记录里的连续重复用户气泡只合并显示，原记录不删除。

## 聊天提示长度限制

这与项目天数、截止日期、你输入的句子长短无关。模型输出空间从 384 提高到 768 tokens；仍要求简短回复。如果模型正常结束但输出被 token 上限截断，已有文字会保存并标注 **Partial answer**，点击 **Continue reply** 可继续，不再把整条答案丢掉。如果 token 用完却没有可显示文字，会自动进行一次简短重试；断线或连接失败仍会报错，不能冒充完整答案。计划生成的 JSON 仍执行严格完整性检查，不接受半个计划。

聊天默认简短直接，优先用列表和要点，最多 2–3 小段/部分；通常约 50–100 个英文单词。询问下一步时直接给出一个未完成任务及小行动，不反问你自己决定下一步。模型仍可能偏离格式；输出上限只是保护，不是要求写满。

## 只显示最终回答

当前聊天先收取并校验模型的最终答案，再显示给你。不会逐字显示原始模型输出；`<think>`、推理、草稿和字数检查不应出现在聊天气泡里。旧记录里的这类内容会在显示时过滤，原始历史不删除。聊天中的 **How this answer was checked** 已移除。无有效最终答案时只显示简短重试提示，不展示思考过程。版本请确认 **2026.10.31.4**。
