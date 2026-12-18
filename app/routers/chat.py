"""
AI 对话路由
"""
from typing import List

from fastapi import APIRouter

from app.core.langgraph_agent import run_agent
from app.models.chat_history import ChatHistory
from app.schemas.chat import ChatHistoryResponse, ChatMessage, ChatResponse

router = APIRouter(prefix="/chat", tags=["chat"])

# 带给 LLM 的历史条数上限。太多会撑爆 token，太少则记不住上下文
HISTORY_LIMIT = 10


async def _load_history(patient_id: int) -> List[dict]:
  """
   取最近 N 条历史，按时间正序返回。
   必须在写入本轮用户消息之前调用，否则本轮问题会被当成历史重复带入。
   """
  rows = (
    await ChatHistory.filter(patient_id=patient_id)
     .order_by("-created_at")
     .limit(HISTORY_LIMIT)
   )
  # 按时间正序返回，最新在最后,reversed() 是为了按时间正序返回，而不是倒序
  return [{"role": r.role, "content": r.content} for r in reversed(rows)]


@router.post("/message", response_model=ChatResponse)
async def send_message(data: ChatMessage):
  """
   对话接口
   """
  # 1. 先取历史（必须在入库前）
  history = await _load_history(data.patient_id)

  # 2. 持久化用户消息
  await ChatHistory.create(
    patient_id = data.patient_id,
    role="user",
    content=data.message
   )

  # 3. 触发 LangGraph 工作流，把历史一起传进去
  result = await run_agent(data.patient_id, data.message, chat_history=history)

  # 4. 持久化AI回复
  ai_msg = await ChatHistory.create(
    patient_id = data.patient_id,
    role="assistant",
    content=result["response"]
   )

  # 5. 构造响应体
  return ChatResponse(
    id = ai_msg.id,
    patient_id=data.patient_id,
    user_message=data.message,
    ai_response=result["response"],
    created_at=ai_msg.created_at
   )


@router.get("/history/{patient_id}", response_model=List[ChatHistoryResponse])
async def get_history(patient_id: int, limit: int = 50):
  """
   获取患者的历史对话记录
   """
  records = (
    await ChatHistory.filter(patient_id=patient_id)
     .order_by("-created_at")
     .limit(limit)
   )
  return records
