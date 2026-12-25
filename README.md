# 糖尿病健康管理助手（AI 健康助手）

基于 **LangGraph 流水线 + RAG + 工具调用** 的健康助手：记录血糖 / 饮食 / 运动 / 用药，输出可溯源的饮食、用药与风险建议。

## 功能

- **数据记录**：血糖（按测量类型分时段）、饮食、运动、用药、健康报告，7 张表（Tortoise ORM + MySQL）
- **对话问答**：LangGraph 流水线 —— 关键词意图分类 → 加载患者档案 → RAG 检索医学指南 → ReAct Agent 调工具 → 风险评估追加
- **工具调用**：`get_blood_sugar_stats`（`InjectedState` 取 `patient_id`，`days` 仅允许 7 / 14 / 30 / 90，防止模型传 365 拖死 SQL）
- **成本控制**：只有高风险才调 LLM，低 / 中风险走静态文案（<100ms）；按分析结果指纹缓存（新增记录才重算），per-key 锁挡住并发重复调用
- **知识库**：医学指南入 Chroma（`paraphrase-multilingual-MiniLM-L12-v2`），检索结果带「分类 + 来源」编号注入 prompt

## 技术栈

Python 3.12 · LangGraph · FastAPI · Tortoise ORM · MySQL(asyncmy) · Chroma · sentence-transformers · DeepSeek · uv

## 流水线

```
classify_input → load_patient_context → rag_retrieve → agent(ReAct, ToolNode) → risk_append → END
                                                            ↕ 最多 MAX_TOOL_ROUNDS=4 轮
```

## 快速开始

```bash
uv sync
cp .env.example .env        # 填 DB_* / LLM_API_KEY / CHROMA_*
uv run python main.py
```

## 目录结构

```
main.py               FastAPI 入口 + lifespan（初始化知识库）
app/
  config.py           .env 读取、Tortoise 连接
  core/
    langgraph_agent.py  意图分类 + StateGraph + Agent 节点
    tools.py            get_blood_sugar_stats（InjectedState、days 白名单）
    health_analyzer.py  血糖统计（按类型 / 趋势 / pattern / 风险分级 / alerts）
    advice.py           风险建议：分级降级 + 指纹缓存 + per-key 锁
    knowledge_base.py   医学指南文本 + 切片入库
    vector_store.py     Chroma 封装
    rag_engine.py       检索 + 带来源编号的上下文拼装
    diet_advisor.py / llm_client.py
  models/             7 张表（patient / blood_sugar / diet_record / exercise / medication / health_report / chat_history）
  routers/            REST 接口（增删改查 + /stats + /advice + /chat）
  schemas/
data/                 示例数据
```

## 关键设计

- **`days` 白名单**：模型自己决定统计周期，但只允许 7 / 14 / 30 / 90，超范围直接返回提示让它重试。
- **ReAct 轮数上限**：`MAX_TOOL_ROUNDS = 4`，不加会死循环烧钱。
- **风险分级降本**：低 / 中风险用静态文案，高风险才调 LLM；指纹缓存按分析结果计算，新增一条血糖记录指纹变化才重新生成；仪表盘和血糖页并发请求用 per-key 锁只调一次。

<!-- 界面截图：把截图放到 docs/screenshots/ 后，取消下面注释并改文件名
## 界面截图

![界面截图](docs/screenshots/home.png)
-->
