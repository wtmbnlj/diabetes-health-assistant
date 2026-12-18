"""风险建议服务：低风险给静态鼓励，高风险才调 Agent。

三个关键设计：
1. **只有高风险才花 LLM 调用**。低/中/无数据用静态文案，响应 < 100ms。
2. **按分析结果指纹缓存**。新增一条血糖记录会改变指纹 → 自动重新生成；
   没有新数据时无论刷新多少次都命中缓存。
3. **同指纹并发只调一次**。仪表盘和血糖页可能同时请求，用 per-key 锁挡住，
   避免同一时刻付两次钱。
"""
import asyncio
import random
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from app.core.health_analyzer import health_analyzer

# 达到这些等级才自动调 Agent。想放宽到中风险，把 "中风险" 加进来即可。
AGENT_TRIGGER_LEVELS = ("高风险", "极高风险")

# 缓存有效期。指纹变化会立即失效，这个 TTL 只兜底"同一份数据放太久"
CACHE_TTL = timedelta(hours=2)
# 缓存条目上限，超过就清一遍过期的
CACHE_MAX = 200

# 低风险：鼓励
ENCOURAGEMENTS: List[str] = [
    "血糖控制得不错，保持现在的饮食和运动节奏就好，继续加油！",
    "各项指标都在目标范围内，说明你最近的自我管理很到位，值得表扬。",
    "数据很漂亮！规律监测加上稳定的生活习惯，这就是最好的状态。",
    "控制得很好，别松懈也别焦虑，按现在的节奏走下去就行。",
]

# 中风险：提醒（不调 Agent，避免每次进页面都等 20 秒）
MID_HINTS: List[str] = [
    "部分指标有点飘，建议这几天加密监测，看看是偶发还是趋势。",
    "整体可控但已有临界超标，注意主食分量和进餐顺序，观察一周再看。",
    "波动略微偏大，先别急着调整用药，把监测频率提上来更有参考价值。",
]

# 无数据 / 无法判断
NO_DATA_HINTS: List[str] = [
    "这段时间还没有血糖记录，先测几天空腹和餐后 2 小时，才好判断情况。",
    "数据不足以下结论。建议连续记录 3 天以上，每天空腹和餐后各测一次。",
]

GLUCOSE_DISCLAIMER = "以上内容由 AI 根据您的记录生成，仅供参考，不能替代医生诊断。用药调整请务必咨询主治医生。"

_cache: Dict[str, Dict[str, Any]] = {}
_locks: Dict[str, asyncio.Lock] = {}


def _pick(pool: List[str], key: str) -> str:
    """按"日期 + 患者"取文案，同一天同一患者文案稳定，第二天会换。"""
    rnd = random.Random(f"{date.today().isoformat()}|{key}")
    return pool[rnd.randrange(len(pool))]


def _risk_level(analysis: Dict[str, Any]) -> str:
    return (analysis.get("risk") or {}).get("level") or "未知"


def _fingerprint(analysis: Dict[str, Any]) -> str:
    """分析结果指纹。新增记录会改变 record_count / avg / max，指纹随之变化。"""
    risk = analysis.get("risk") or {}
    parts = (
        analysis.get("patient_id"),
        analysis.get("period_days"),
        analysis.get("record_count"),
        analysis.get("avg"),
        analysis.get("max"),
        risk.get("level"),
    )
    return "|".join(str(p) for p in parts)


def needs_agent(analysis: Dict[str, Any]) -> bool:
    return _risk_level(analysis) in AGENT_TRIGGER_LEVELS


def _build_question(analysis: Dict[str, Any]) -> str:
    """把分析结果写进提问里，避免模型凭空发挥。"""
    risk = analysis.get("risk") or {}
    level = risk.get("level") or "未知"
    days = analysis.get("period_days")
    pattern_text = analysis.get("pattern_text") or ""
    reasons = risk.get("reasons") or []
    reason_text = "；".join(reasons[:3]) if reasons else "无"

    return (
        f"我的血糖分析结果是{level}（近{days}天共{analysis.get('record_count')}次记录，"
        f"平均{analysis.get('avg')} mmol/L，最高{analysis.get('max')} mmol/L，"
        f"达标率{analysis.get('time_in_range')}%，波动CV {analysis.get('cv')}）。"
        f"系统判断：{pattern_text}。风险依据：{reason_text}。\n"
        f"请针对我的实际情况给出 3 条最关键的改善建议，每条不超过两句话，"
        f"要具体可执行，不要说套话。"
    )


def _prune() -> None:
    if len(_cache) <= CACHE_MAX:
        return
    now = datetime.now()
    for k in [k for k, v in _cache.items() if now - v["at"] > CACHE_TTL]:
        _cache.pop(k, None)


def _static_result(
    patient_id: int,
    days: int,
    analysis: Dict[str, Any],
    source: str = "static",
) -> Dict[str, Any]:
    level = _risk_level(analysis)
    key = f"{patient_id}-{date.today().isoformat()}"

    if level in AGENT_TRIGGER_LEVELS:
        raise ValueError("高风险不应走静态分支")
    if level == "中风险":
        text, kind = _pick(MID_HINTS, key), "warning"
    elif analysis.get("record_count", 0) == 0 or level == "未知":
        text, kind = _pick(NO_DATA_HINTS, key), "info"
    else:
        text, kind = _pick(ENCOURAGEMENTS, key), "success"

    return {
        "patient_id": patient_id,
        "period_days": days,
        "risk_level": level,
        "need_agent": False,
        "display_kind": kind,
        "advice": text,
        "source": source,
        "disclaimer": "",
    }


async def get_advice(patient_id: int, days: int) -> Dict[str, Any]:
    """按风险等级返回建议。高风险调 Agent，其余走静态文案。"""
    analysis = await health_analyzer.analyze_blood_sugar(patient_id, days)

    if not needs_agent(analysis):
        return _static_result(patient_id, days, analysis)

    key = _fingerprint(analysis)
    now = datetime.now()

    hit = _cache.get(key)
    if hit and now - hit["at"] < CACHE_TTL:
        return {
            "patient_id": patient_id,
            "period_days": days,
            "risk_level": hit["level"],
            "need_agent": True,
            "display_kind": "error",
            "advice": hit["advice"],
            "source": "cache",
            "disclaimer": GLUCOSE_DISCLAIMER,
        }

    # 同一指纹并发只放一个进去
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        # 二次检查：等锁期间别的请求可能已经算完了
        hit = _cache.get(key)
        if hit and datetime.now() - hit["at"] < CACHE_TTL:
            return {
                "patient_id": patient_id,
                "period_days": days,
                "risk_level": hit["level"],
                "need_agent": True,
                "display_kind": "error",
                "advice": hit["advice"],
                "source": "cache",
                "disclaimer": GLUCOSE_DISCLAIMER,
            }

        # 延迟导入：langgraph_agent 会拉进 tools / llm_client，模块级导入容易成环
        from app.core.langgraph_agent import run_agent

        level = _risk_level(analysis)
        try:
            # use_tools=False：分析数字已经写进提问里，不让模型再查一遍，
            # 省一轮 LLM（实测 52s → 25s 左右）
            result = await run_agent(patient_id, _build_question(analysis), use_tools=False)
            advice = (result.get("response") or "").strip()
        except Exception as exc:  # noqa: BLE001
            # Agent 挂了不能把页面拖挂，退化成静态提示 + 错误说明
            return {
                "patient_id": patient_id,
                "period_days": days,
                "risk_level": level,
                "need_agent": True,
                "display_kind": "error",
                "advice": f"AI 建议暂时生成失败（{type(exc).__name__}），请稍后重试或直接咨询医生。",
                "source": "error",
                "disclaimer": "",
            }

        if not advice:
            advice = "AI 未能生成有效建议，请稍后重试或直接咨询医生。"

        _cache[key] = {"advice": advice, "at": datetime.now(), "level": level}
        _prune()
        _locks.pop(key, None)

        return {
            "patient_id": patient_id,
            "period_days": days,
            "risk_level": level,
            "need_agent": True,
            "display_kind": "error",
            "advice": advice,
            "source": "agent",
            "disclaimer": GLUCOSE_DISCLAIMER,
        }


def clear_cache() -> int:
    """测试和调试用：清空建议缓存。"""
    n = len(_cache)
    _cache.clear()
    _locks.clear()
    return n
