# Qi 交付：app.py 与 assets/

Qi 的 `app.py` 与 `assets/` 已通过 [PR #6](https://github.com/milinkway64/Pawgress/pull/6) 合并至 `main`。应用最初基于团队主分支 `1123821` 完成，产品采用任务优先的白色／雾蓝界面。本文仅说明 Qi 两部分的安装、运行与验收；团队主 README 仍由原负责人维护。

## 第一部分：app.py — 用户实际使用的界面

| 功能 | 完成内容 |
| --- | --- |
| 目标输入 | 项目名称、目标和截止日期；Generate plan 调用团队 `planner.py` 与本地 Ollama。 |
| 计划审核 | 编辑里程碑、任务与日期；明确勾选确认后才允许 Save plan。无效日期不写入数据库。 |
| 保存与时间线 | 调用团队 `db.py` 保存，随后重新读取数据库展示真实项目、任务和时间线。 |
| 任务控制 | To do / In progress / Blocked / Complete；对应实际存储状态 `not_started / in_progress / blocked / done`。 |
| 专注按钮 | 选择任务、开始、结束；活动计时持久化，结束经 `db.record_focus_session()` 写入真实时长。 |
| 进度判断 | 调用团队 `progress.py`，展示状态、完成比例和原因。 |
| Chatbox | 连接 Yuri 的真实只读 Agent，从同一数据库查询进度、风险和下一步；可查看工具证据、失败后重试。 |

`ui_backend.py` 是界面所需的薄适配层，负责实际接口映射与 UI 状态持久化。团队原有的 `planner.py`、`db.py`、`progress.py`、`schemas.py` 和 `agent_demo/` 未被替换。

**关键规则：结束专注只记录时长，不会自动完成任务。**

## 第二部分：assets/ — 宠物状态与产品视觉

| 文件 | 状态与触发条件 |
| --- | --- |
| `idle.png` / `idle.webp` | 没有活动专注时，宠物等待。 |
| `focusing.png` / `focusing.webp` | 真实活动专注开始后，宠物进入建设动作。 |
| `session_finished.png` / `session_finished.webp` | 结束专注并成功记录后，显示正向反馈。 |

此外包含室内房间、室外家园阶段、零食、球、床铺与主题样式。完成任务和里程碑后获得物品；重复完成不会重复领奖。已有奖励在任务重新打开后保留。

这些是已随仓库提交的静态素材，运行不调用图像生成服务、不需要付费图像 API。制作来源、提示词和文件映射见 [assets/README.md](../assets/README.md)。

## 组员怎样获取并运行

需要 Python 3.11 或更新版本。新电脑直接获取团队主分支：

```bash
git clone --branch main https://github.com/milinkway64/Pawgress.git
cd Pawgress
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Windows 可用 `py -3.11 -m venv .venv` 创建环境，再在 PowerShell 执行 `.venv\Scripts\Activate.ps1`；后面的 `python -m ...` 命令相同。

已克隆仓库的组员先执行：

```bash
git fetch origin
git switch main
git pull --ff-only origin main
```

浏览器打开 Streamlit 打印的本地地址，通常为 `http://localhost:8501`。

macOS/Linux 安装依赖后，也可用 `sh scripts/start.sh` 启动界面。启动脚本不会自动安装依赖或下载模型。

### 先验收界面和数据库，不安装模型也能检查

1. 点击 **Explore with an example**，查看明确标为示例的计划。
2. 审核并勾选确认，点击 **Save plan**。
3. 查看已保存的项目和时间线，更新一项任务。
4. 选择任务，点击 **Start focus session**；宠物切换为 focusing。
5. 至少一秒后点击 **End focus session**；宠物切换为 session finished，保存专注时长。
6. 确认任务没有因专注结束而自动变成 Complete。
7. 重启应用，确认计划、任务状态、专注记录和奖励仍存在。

### 验收真实 AI

按 [Ollama 官方安装说明](https://ollama.com/download) 安装并启动 Ollama，然后下载模型：

```bash
ollama pull qwen3:4b
```

如果 Ollama 尚未运行，在另一个终端执行 `ollama serve` 并保持运行。macOS/Linux 也可用 `sh scripts/start_model.sh` 启动已安装的 Ollama；该脚本不会自动下载 Ollama 或模型。

在应用 **Settings → Check model connection** 检查连接。随后输入自己的目标并 Generate plan → 审核 → Save plan，再通过 Chatbox 查询实际进度。

Chatbox 目前只能读取，不会自动修改日期、完成任务或保存重排计划。真实模型可能需要几十秒到几分钟；离线示例不会冒充真实 AI。

## 测试、数据和协作边界

本地已通过 21 项应用／数据库／规划测试及 14 项 Agent 测试，并完成真实模型和浏览器验收。证据与限制见 [verification.md](verification.md)。GitHub Actions 另外检查 Python 3.11、3.12，具体结果以对应提交的 Checks 页面为准。

开发验收先安装 `python -m pip install -r requirements-dev.txt`，然后在仓库根目录运行 `python -m pytest tests -q`。Agent 测试在 `agent_demo` 目录中运行 `python -m unittest discover -s tests -v`。

GitHub 共享源码；每台电脑默认使用自己的 `data/local/pawgress.sqlite3`。模型下载、个人数据库、聊天记录和密钥不提交。当前仓库为私有仓库，具有仓库访问权限的组员可以查看主分支与 PR。

应用 Settings 可调整模型和时区；环境变量 `PAWGRESS_DB_PATH`、`OLLAMA_HOST`、`PAWGRESS_MODEL`、`PAWGRESS_TIMEZONE` 分别覆盖数据库路径、模型地址、模型名称与时区。默认值为仓库下 `data/local/pawgress.sqlite3`、`http://127.0.0.1:11434`、`qwen3:4b`、`America/Los_Angeles`。

在线部署需要应用服务器能够访问的模型服务及持久化数据存储。服务器的 `127.0.0.1` 指服务器自身。当前版本没有用户账号和跨电脑项目同步。

字段、职责与部署边界见 [qi-integration.md](qi-integration.md)。
