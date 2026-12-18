from typing import Annotated

from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from app.core.health_analyzer import health_analyzer

# 允许 LLM 选择的统计周期，防止它传 365 把库拖死
ALLOWED_DAYS = (7, 14, 30, 90)
DEFAULT_DAYS = 7


@tool
async def get_blood_sugar_stats(
    # 从图状态注入患者ID和统计周期参数
    state: Annotated[dict, InjectedState], days: int = DEFAULT_DAYS
) -> str:
    """
    查询当前患者指定天数内的血糖统计。
    """
    patient_id = state.get("patient_id")
    if not patient_id:
        return "无法获取患者ID，血糖统计查询失败。"

    if days not in ALLOWED_DAYS:
        return f"days 只能取 {list(ALLOWED_DAYS)} 之一，请换成其中一个重试。"

    result = await health_analyzer.analyze_blood_sugar(patient_id, days=days)
    return health_analyzer.generate_summary(result)

TOOLS = [get_blood_sugar_stats]
