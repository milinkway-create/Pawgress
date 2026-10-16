# Pawgress 期中进度查询 Agent

Yuri 的独立模块：模型请求 `check_schedule(project_id)`，Python 读取项目快照，模型根据工具结果回答。工具只读，不更改日期、任务或计划。

本目录可独立运行，暂不依赖小组的 Streamlit 页面或 SQLite。默认使用三份**模拟项目快照**；它们的状态是预设测试输入，基准日期固定为 **2026-10-15**，不代表今天的实时进度。真实数据接入后由队友的 `progress.py` 提供状态和原因。

## 先运行不需要模型的部分

在本目录打开终端，需要 Python 3.9 或更新版本。没有第三方 Python 依赖。

```bash
python3 demo_agent.py --inspect --project at-risk
python3 -m unittest discover -s tests -v
```

`--inspect` 只检查模拟项目数据，不调用模型，不算 AI agent 演示。单元测试使用脚本化模型响应，仅验证代码流程，也不算真实模型表现。

## 运行真实模型

从 [Ollama 官网](https://ollama.com/download) 安装 Ollama，启动应用或运行 `ollama serve`。在另一个终端下载模型并运行：

```bash
ollama pull qwen3:4b
python3 demo_agent.py --doctor
python3 demo_agent.py --project at-risk
python3 demo_agent.py --project behind --question '项目现在怎么样？我应该先做什么？'
```

默认模型与小组方案一致，为 `qwen3:4b`。可用 `--model` 或 `PAWGRESS_MODEL` 改为展示电脑上已下载、支持工具调用的模型。模型下载需要网络和磁盘空间；测试机速度不代表展示电脑速度。

```bash
python3 demo_agent.py --model qwen3:4b --timeout 180 --project on-track
python3 demo_agent.py --project at-risk --json
```

默认连接 `http://127.0.0.1:11434`。如果端口不同，可设置 `OLLAMA_HOST`。只有主动设置远程地址，数据才会发送到该地址。正常演示使用本地 Ollama，不需要 API key。

这次开发电脑的便携式 Ollama 和模型放在 `.runtime/`，该目录不提交 GitHub。在这台电脑重启服务可运行 `sh start_ollama.sh`，保持该终端打开，再在另一个终端运行 demo。队友从 GitHub 下载代码后，需要自行安装 Ollama 和下载模型；同一启动脚本也能使用已安装的 Ollama。

普通模式会显示工具请求、工具返回数据、最终回答、模型名称和总耗时。模型必须真实返回一次工具调用；不返回工具调用时明确报错，绝不会偷偷改用固定回答。工具返回的数据有验证，但最终自然语言仍由模型生成，需人工检查是否忠于数据。

## 文件分工

| 文件 | 用途 |
| --- | --- |
| `agent.py` | Ollama 接口、模型调用循环、只读工具及数据校验 |
| `demo_agent.py` | 终端运行、环境检查、模拟数据检查 |
| `fixtures/projects.json` | 正常、风险、延期三种模拟快照 |
| `tests/test_agent.py` | 不需要 Ollama 的流程和边界测试 |

## 和队友对接

对外入口如下，`schedule_reader` 是唯一的数据接入点：

```python
from agent import ask_project_agent, AgentError

# read_team_schedule 由对接时实现：调用 db.py 读取项目和任务，
# 再调用 progress.py 取得状态与原因，映射为下表的格式。
try:
    result = ask_project_agent(
        project_id=str(selected_project_id),
        user_message=question,
        schedule_reader=read_team_schedule,
    )
    # 页面显示 result['answer']；展开区显示 result['activity']。
except AgentError as error:
    # 页面显示 str(error)；调试区可显示 error.code / error.activity。
    pass
```

`read_team_schedule(project_id)` 每次读取最新数据，返回字典；项目不存在时返回 `None`。这是待对接接口示意，项目中没有假装存在的 `db.py` 或 `progress.py`。

| 字段 | 类型或约定 |
| --- | --- |
| `project_id` | 字符串，与查询项目一致；数据库若用整数，由适配函数转换 |
| `project_name` | 非空字符串 |
| `as_of` | 实际评估日期，`YYYY-MM-DD` |
| `deadline` | 项目截止日期，`YYYY-MM-DD` |
| `status` | `on_track` / `at_risk` / `behind`，来自 `progress.py` |
| `reason` | `progress.py` 提供的判断原因 |
| `data_source` | 正式接入可写 `team_database`；模拟数据固定为 `synthetic_fixture` |
| `tasks` | 任务列表；每项含 `task_id`、`title`、`due_date`、`status` |

任务 ID 为唯一非空字符串，日期用 `YYYY-MM-DD`。任务状态约定为 `not_started`、`in_progress`、`completed`，队友采用不同名称时在适配函数转换。工具自动计算完成数量；不承担项目状态分类。

返回值包含 `answer`、`activity`、`schedule`、`tool_ok`、`model`、`elapsed_seconds`、`mode`。项目找不到等数据错误会以 `tool_ok=False` 返回；模型或协议失败抛出 `AgentError`。失败后不会显示未经查询的进度答案。

## 演示顺序和验收

1. 选择 `at-risk`，提问 “How is my project doing?”。
2. 展示模型请求的 `check_schedule` 和项目 ID。
3. 展示返回的任务、`at_risk` 状态和原因。
4. 展示模型依据这些事实生成的回答，明确数据是模拟快照。
5. 换成 `behind`、`on-track`，检查解释是否与各自数据一致。
6. 输入不存在的项目 ID，确认不会编造项目进度。

接入数据库后，再修改一项任务并重问，验证读取最新记录。期中展示必须把“真实模型调用”和“已接入真实项目数据库”分开说明。

本模块刻意只支持一次工具调用和一次解释，不支持自动重排任务、多人聊天或长期记忆。它限制工具名和项目 ID，保留调用记录，不执行模型提供的任意代码。团队提供的读取函数也必须保持只读。

## 本次实际验证

2026-10-15 在开发 Mac 上使用 Ollama 0.40.5 和 `qwen3:4b`，以当前配置完成以下真实模型调用。每个场景仅一次成功运行，人工核对最终回答与工具数据一致；这些不是准确率、F1 或稳定性统计。

| 场景 | 结果 | 两次模型请求的总耗时 |
| --- | --- | --- |
| `at-risk`，英文 | 查询工具后说明采访未完成和延期风险 | 22.66 秒 |
| `on-track`，英文 | 查询工具后说明进度正常，明确演示快照日期 | 42.45 秒 |
| `behind`，中文 | 说明访谈已逾期，建议先完成访谈 | 25.20 秒 |
| `missing`，英文 | 明确项目不存在，没有编造进度 | 26.60 秒 |

离线测试：14 项通过。已知初期失败：关闭模型 thinking 的旧配置曾返回重复工具调用，被程序拒绝；当前配置启用 thinking，并要求仅调用一次。内部推理不会作为展示记录输出，但调用协议会保留模型返回消息以完成下一轮请求。若其他输入仍触发重复调用，程序会明确报错，需重试或调整模型。展示机性能、其他输入和团队数据库接入尚未验证。

## 故障排查

- `model_unavailable`：启动 Ollama，确认地址和端口正确。
- HTTP 404：检查模型名称，先用 `ollama pull` 下载，再运行 `--doctor`。
- `model_timeout`：模型首次加载较慢，可增加 `--timeout`。
- `tool_call_required`：模型没有按要求请求工具；重试或换支持工具调用的模型。不能把这次失败算成成功演示。
- `invalid_schedule`：数据字段不符合约定，检查适配函数。

实现参考：[Ollama 工具调用](https://docs.ollama.com/capabilities/tool-calling)、[Chat API](https://docs.ollama.com/api/chat)。
