"""
LangGraph Agent 工作流编排模块。
流程：意图识别 → 加载患者档案 → 知识库检索 → Agent（可调用工具，ReAct 循环）
      → 风险评估与警告追加

血糖数据不再由 load_patient_context 预先注入，改由 Agent 通过
get_blood_sugar_stats 工具按需查询，days 由模型自己决定。
"""
from typing import Annotated, Dict, Optional, TypedDict
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from app.core.health_analyzer import health_analyzer
from app.core.llm_client import llm_client
from app.core.rag_engine import rag_engine
from app.core.tools import TOOLS
from app.models.patient import Patient

# 工具回环上限。不加会死循环烧钱
MAX_TOOL_ROUNDS = 4

class AgentState(TypedDict,total=False):
    """
        LangGraph 流水线中各节点共享的状态结构
        total=False 不强制要求全部填充，未赋值字段默认为None
    """
    # 患者id
    patient_id: int
    # 意图：blood_sugar(血糖) / diet_query(饮食) / medication_query(用药) / health_query(其他)
    input_type: str
    # 用户消息
    user_message : str
    # 最近若干轮历史对话，格式 [{"role": "user"/"assistant", "content": "..."}]
    chat_history: list
    # 患者档案
    patient_context: str
    # health_analyzer结构化结果
    blood_sugar_data: Optional[Dict] = None
    # RAG检索结果
    rag_context: str
    # LLM生成建议(不包含风险追加文案)
    recommendations: str
    # 风险等级: 高/中/低
    risk_level: str
    # 最终回复：建议+风险警告
    response: str
    # Agent 循环里的消息序列（LangChain 消息对象），由 add_messages 累加
    messages: Annotated[list, add_messages]
    # 已经执行过的工具轮数，用于 MAX_TOOL_ROUNDS 封顶
    tool_rounds: int
    # 是否允许调用工具。风险建议生成时数字已经在提问里，不需要再查一遍库，
    # 关掉能省一轮 LLM（约一半耗时）
    use_tools: bool

_INTENT_KEYWORDS = {
    "blood_sugar": ("血糖", "空腹血糖", "餐后血糖", "测糖", "mmol", "低血糖", "高血糖",
                    "血糖值", "糖化", "hba1c", "监测"),
    "diet_query": ("饮食", "吃什么", "能吃", "该吃", "食谱", "食物", "营养",
                   "碳水", "gi", "升糖", "忌口", "主食", "水果"),
    "medication_query": ("用药", "吃药", "服药", "药物", "胰岛素", "打针", "二甲双胍",
                         "剂量", "停药", "副作用", "格列", "达格列净", "阿卡波糖"),
}
# 同分时的优先级：涉及用药宁可走用药检索（安全优先）
_INTENT_PRIORITY = ("medication_query", "blood_sugar", "diet_query")


async def classify_input(state:AgentState) -> AgentState:
    '''
    意图识别：按关键词命中数打分，取最高分。
    命中数全为 0 则归入 health_query（通用问答）。
    '''
    message = state['user_message'].lower().strip()

    scores = {
        intent: sum(1 for kw in kws if kw in message)
        for intent, kws in _INTENT_KEYWORDS.items()
    }
    best = max(scores.values())

    if best == 0:
        state['input_type'] = 'health_query'
        return state

    # 同分时按 _INTENT_PRIORITY 的顺序取第一个
    for intent in _INTENT_PRIORITY:
        if scores[intent] == best:
            state['input_type'] = intent
            return state

    state['input_type'] = 'health_query'
    return state

async def load_patient_context(state:AgentState)->AgentState:
   '''
   从数据库中加载患者基础档案。
   注意：这里不再预先注入血糖统计，血糖由 agent 通过 get_blood_sugar_stats 工具按需查询。
   '''
   patient_id = state['patient_id']
   patient = await Patient.get_or_none(id=patient_id)
   if patient:
      context = f"""患者信息：
      - 姓名：{patient.name}，年龄：{patient.age}岁，性别：{patient.gender}
      - 糖尿病类型：{patient.diabetes_type}
      - BMI：{patient.bmi}（{patient.bmi_category}）
      - 病史：{patient.medical_history or '无特殊'}
      - 过敏：{patient.allergies or '无'}"""
      # 将患者情况写入状态
      state['patient_context'] = context
   else:
      # 获取患者信息
      state['patient_context'] = "(未找到患者档案)"
   return state

async def retrieve_knowledge(state: AgentState) -> AgentState:
  """
   知识库检索
   """
  # 获取用户意图
  input_type = state.get("input_type","")

  if input_type == "health_query":
    # 通用健康知识检索，不限制分类，检索全量知识库
    state['rag_context'] = rag_engine.retrieve(
      query=state['user_message'],
      category=None
     )
  else:
    # 根据意图检索相关文档
    _INTENT_CATEGORY_MAP = {
      "blood_sugar": "血糖管理",
      "diet_query": "饮食管理",
      "medication_query": "用药管理",
     }
    category = _INTENT_CATEGORY_MAP.get(input_type, "")
    state['rag_context'] = rag_engine.retrieve(
      query=state['user_message'],
      category=category
     )
  print(state['rag_context'])
  return state

def _build_system_prompt(state: AgentState) -> str:
  """组装系统提示。患者档案和 RAG 结果在这里，血糖统计交给工具。"""
  return f"""你是糖尿病健康管理AI助手。请根据以下信息为患者提供个性化建议。
{state.get('patient_context', '')}

相关医学知识：
{state.get('rag_context', '')}

你可以调用工具查询患者真实的血糖统计数据。需要具体数字时先调用工具，
不要凭印象编造数值；不需要具体数字时可以不调。

请提供：
1. 对患者当前状况的分析
2. 具体可执行的建议
3. 需要注意的事项

请用温和关怀的语气，给出简洁实用的建议。"""


async def agent_node(state: AgentState) -> Dict:
  """
   Agent 节点：带工具的 LLM。
   首轮负责组装上下文消息；后续轮次沿用已有的 messages（含工具返回）。
   到达 MAX_TOOL_ROUNDS 后不再绑定工具，逼模型基于已有信息给结论。
  """
  messages = state.get("messages") or []
  is_first = not messages

  if is_first:
    messages = llm_client.build_messages(
      _build_system_prompt(state),
      state['user_message'],
      state.get('chat_history'),
     )

  if not state.get("use_tools", True):
    # 调用方已经把数据写进提问里了，再让模型查一遍纯属浪费一轮调用
    llm = llm_client.llm
  elif (state.get("tool_rounds") or 0) >= MAX_TOOL_ROUNDS:
    # 不能再调工具，否则会一直循环
    llm = llm_client.llm
  else:
    llm = llm_client.llm.bind_tools(TOOLS)

  ai = await llm.ainvoke(messages)

  if is_first:
    return {"messages": messages + [ai], "recommendations": ai.content or ""}
  return {"messages": [ai], "recommendations": ai.content or ""}


_tool_node = ToolNode(TOOLS)


async def run_tools(state: AgentState) -> Dict:
  """执行 LLM 请求的工具调用，并把轮数 +1。"""
  result = await _tool_node.ainvoke(state)
  return {
    "messages": result.get("messages", []),
    "tool_rounds": (state.get("tool_rounds") or 0) + 1,
   }


def should_continue(state: AgentState) -> str:
  """有未执行的 tool_calls 且没到上限就继续调工具，否则收口。"""
  messages = state.get("messages") or []
  if not messages:
    return "finish"
  last = messages[-1]
  if getattr(last, "tool_calls", None) and (state.get("tool_rounds") or 0) < MAX_TOOL_ROUNDS:
    return "tools"
  return "finish"


async def risk_assessment(state: AgentState) -> AgentState:
  """
   风险评估节点：自己查库判断风险等级，不依赖 LLM 是否调用了工具。
   风险警示是安全底线，必须确定出现，不能取决于模型的选择。
   """
  result = await health_analyzer.analyze_blood_sugar(state['patient_id'], days=7)
  risk = result.get('risk') or {}
  risk_level = risk.get('level') or "低风险"

  # 回写到状态，run_agent 的返回值要用
  state['blood_sugar_data'] = result
  state['risk_level'] = risk_level

  # 根据风险等级生成警告
  advice = risk.get('advice') or ""
  warning = ""
  if risk_level in ("极高风险", "高风险"):
    warning = f"\n\n⚠️ **{risk_level}警告**：{advice or '建议尽快联系主治医生调整治疗方案。'}"
  elif risk_level == "中风险":
    warning = f"\n\n⚡ **提醒**：{advice or '近期血糖波动较大，请注意饮食和用药规律。'}"

  answer = state.get('recommendations') or ""
  if not answer:
    # 命中工具轮数上限时，最后一条 AI 消息可能只有 tool_calls 没有正文
    answer = "抱歉，我暂时无法生成完整建议，请再问一次或直接咨询医生。"

  # 将警告追加到 LLM 生成的建议末尾
  state["response"] = answer + warning

  return state

def create_agent_workflow():
  """
   创建 LangGraph 工作流
   """
  # 创建并添加节点
  workflow = StateGraph(AgentState)
  workflow.add_node("classify", classify_input)
  workflow.add_node("load_context", load_patient_context)
  workflow.add_node("retrieve", retrieve_knowledge)
  workflow.add_node("agent", agent_node)
  workflow.add_node("tools", run_tools)
  workflow.add_node("assess_risk", risk_assessment)

  # 串联节点：意图识别 → 患者档案 → 知识库检索 → Agent（可回环调工具）→ 风险评估
  workflow.set_entry_point("classify")
  workflow.add_edge("classify", "load_context")
  workflow.add_edge("load_context", "retrieve")
  workflow.add_edge("retrieve", "agent")
  # Agent 之后：有 tool_calls 走 tools，否则收口
  workflow.add_conditional_edges(
    "agent",
    should_continue,
    {"tools": "tools", "finish": "assess_risk"},
   )
  # 工具执行完回到 Agent
  workflow.add_edge("tools", "agent")
  workflow.add_edge("assess_risk", END)

  # 编译工作流
  return workflow.compile()

# 实例化单例对象
agent_app = create_agent_workflow()

async def run_agent(
    patient_id: int,
    user_message: str,
    chat_history: Optional[list] = None,
    use_tools: bool = True,
) -> Dict:
  """
   对外服务：接收患者ID、用户消息和历史对话，调用完整工作流并返回结果
   chat_history: [{"role": "user"/"assistant", "content": "..."}]，由调用方从 chat_history 表读出
   use_tools: 是否允许模型调工具。风险建议生成时传 False，省一轮 LLM
   """
  # 创建初始状态
  initial_state =  {
    "patient_id": patient_id,
    "user_message": user_message,
    "chat_history": chat_history or [],
    "input_type": "",
    "patient_context": "",
    "blood_sugar_data": None,
    "rag_context": "",
    "recommendations": "",
    "risk_level": "",
    "response": "",
    "messages": [],
    "tool_rounds": 0,
    "use_tools": use_tools,
   }
  # 执行工作流
  result = await agent_app.ainvoke(initial_state)
  return {
    "response": result['response'] or "",
    "risk_level": result['risk_level'] or "",
    "input_type": result['input_type'] or "",
    "blood_sugar_data": result['blood_sugar_data']
   }