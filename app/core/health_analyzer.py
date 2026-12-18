"""健康数据分析引擎：负责血糖数据的数学统计、趋势识别及风险等级评估。"""
import statistics
import os
from datetime import datetime, timedelta
from dotenv import load_dotenv
from typing import Any, Dict, List, Optional, Tuple
from app.models import BloodSugar
from zoneinfo import ZoneInfo

# 加载环境变量
load_dotenv()

TZ=ZoneInfo("Asia/Shanghai")

MEASURE_TARGETS = {
    "空腹":   (4.4, 7.0),
    "餐前":   (4.4, 7.0),
    "餐后2h": (4.4, 10.0),
    "睡前":   (4.4, 7.8),
    "凌晨":   (4.4, 7.0),
}
DEFAULT_TARGET = (4.4, 10.0)

# 风险阈值（mmol/L）
HYPO_SEVERE  = 3.0    # 严重低血糖
HYPO_MILD    = 3.9    # 低血糖
HYPER_MILD   = 10.0   # 轻度高血糖
HYPER_SEVERE = 13.9   # 显著高血糖

# pattern 元信息
PATTERN_META = {
    "fasting_dominant": {
        "label": "空腹为主",
        "hint": "夜间肝糖输出、基础胰岛素不足或黎明现象可能相关",
        "advice": "关注睡前/凌晨血糖，复诊时与医生讨论基础胰岛素或夜间用药",
    },
    "postprandial_dominant": {
        "label": "餐后为主",
        "hint": "饮食结构、餐时用药、进食顺序可能相关",
        "advice": "关注碳水总量与进食顺序，复诊时讨论餐时用药",
    },
    "both_high": {
        "label": "两者均高",
        "hint": "整体血糖控制不佳",
        "advice": "建议尽快复诊，整体调整治疗方案",
    },
    "borderline": {
        "label": "临界",
        "hint": "部分时段临界超标",
        "advice": "加强监测，关注饮食与用药依从性",
    },
    "in_target": {
        "label": "达标",
        "hint": "已测量时段整体达标",
        "advice": "维持当前管理方案",
    },
    "insufficient": {
        "label": "数据不足",
        "hint": "样本不足以下结论",
        "advice": "建议补充空腹与餐后 2 小时各至少 3 条记录",
    },
}

class HealthAnalyzer:
    async def analyze_blood_sugar(self, patient_id: int,days:int=7)-> Dict[str, Any]:

        #计算统计起始日期
        since=datetime.now(TZ)-timedelta(days=days)
        records = await BloodSugar.filter(patient_id=patient_id,measured_at__gte=since).order_by('measured_at').all()
        if not records:
            return self._empty_result(patient_id,days)
        # 计算全局统计
        overall = self._compute_overall(records)
        # 计算按类型统计
        by_type = self._compute_by_type(records)
        # 计算 pattern
        pattern, pattern_text = self._classify_pattern(by_type)
        # 计算趋势
        trend = self._detect_trend(records)
        # 计算风险等级
        risk = self._risk_with_pattern(overall, trend, pattern)

        return {
            "patient_id": patient_id,
            "period_days": days,
            "record_count": len(records),
            **overall,                       # avg/std/time_in_range/min/max...
            "by_type": by_type,
            "pattern": pattern,
            "pattern_text": pattern_text,
            "pattern_meta": PATTERN_META[pattern],
            "trend": trend,
            "risk": risk,
            "alerts": self._build_alerts(overall, risk),
        }

    def generate_summary(self, analysis: Dict[str, Any]) -> str:
        """把结构化结果压成一段给人看的摘要。"""
        if analysis.get("record_count", 0) == 0:
            return analysis.get("pattern_text") or "所选周期内无血糖记录"

        lines = [
            f"近{analysis['period_days']}天共记录{analysis['record_count']}次，"
            f"平均{analysis['avg']} mmol/L（中位数{analysis['median']}，"
            f"范围{analysis['min']}–{analysis['max']}），"
            f"达标率{analysis['time_in_range']}%，波动CV {analysis['cv']:.0%}。"
        ]

        # 分时段
        for mtype, st in analysis.get("by_type", {}).items():
            lines.append(
                f"{mtype}：{st['count']}次，均值{st['avg']}，"
                f"超{st['target_high']}共{st['over_target']}次"
                f"（{st['over_target_rate']:.0%}），低于{st['target_low']}共{st['low_count']}次。"
            )

        # 结论
        lines.append(f"总体判断：{analysis['pattern_text']}。")

        trend = analysis.get("trend") or {}
        if trend.get("description"):
            lines.append(f"趋势：{trend['description']}。")

        risk = analysis.get("risk") or {}
        if risk.get("level"):
            lines.append(f"风险等级：{risk['level']}（{risk.get('score')}分）。")
            for reason in (risk.get("reasons") or [])[:3]:
                lines.append(f"· {reason}")
            if risk.get("advice"):
                lines.append(f"建议：{risk['advice']}")

        for alert in analysis.get("alerts") or []:
            lines.append(alert)

        return "\n".join(lines)

    # 空数据结果
    def _empty_result(self, patient_id: int, days: int) -> Dict[str, Any]:
        return {
            "patient_id": patient_id,
            "period_days": days,
            "record_count": 0,
            "avg": None, "std": None, "time_in_range": None,
            "min": None, "max": None,
            "by_type": {},
            "pattern": "insufficient",
            "pattern_text": "所选周期内无血糖记录",
            "pattern_meta": PATTERN_META["insufficient"],
            "trend": {
                "direction": "无数据", "slope": None,
                "r2": None, "confidence": "低",
                "description": "所选周期内无血糖记录",
            },
            "risk": {
                "level": "未知", "score": None,
                "reasons": ["无数据"], "advice": "建议开始记录血糖",
            },
            "alerts": [],
        }
                
    # 1. 总体统计
    def _compute_overall(self, records: List[BloodSugar]) -> Dict[str, Any]:
        values = [float(r.value) for r in records]
        n = len(values)
        mean = statistics.fmean(values)
        # 计算标准差，评估波动性
        std = statistics.stdev(values) if n >= 2 else 0.0

        # 总体达标率（每条按各自类型取目标）
        in_range = 0
        for r in records:
            low, high = MEASURE_TARGETS.get(r.measure_type, DEFAULT_TARGET)
            if low <= float(r.value) <= high:
                in_range += 1
        tir = in_range / n if n else 0.0
        # 计算变异系数，消除了血糖绝对水平的干扰
        cv = (std / mean) if mean else 0.0

        return {
            "avg": round(mean, 2),
            # 计算中位数
            "median": round(statistics.median(values), 2),
            "std": round(std, 2),
            "cv": round(cv, 4),
            "min": round(min(values), 2),
            "max": round(max(values), 2),
            "range": round(max(values) - min(values), 2),
            "time_in_range": round(tir * 100, 1),     # 百分比，对齐示例
            "hypo_count": sum(1 for v in values if v < HYPO_MILD),
            "severe_hypo_count": sum(1 for v in values if v < HYPO_SEVERE),
            "hyper_count": sum(1 for v in values if v > HYPER_MILD),
            "severe_hyper_count": sum(1 for v in values if v > HYPER_SEVERE),
        }
    # 2. 分时段统计（over_target 只算高血糖；low_count 单列不污染 rate）            
    def _compute_by_type(self, records: List[BloodSugar]) -> Dict[str, Dict[str, Any]]:
        groups: Dict[str, List[float]] = {}
        for r in records:
            #先初始化空列表，在追加值
            groups.setdefault(r.measure_type or "未知", []).append(float(r.value))

        out: Dict[str, Dict[str, Any]] = {}
        for mtype, vals in groups.items():
            low, high = MEASURE_TARGETS.get(mtype, DEFAULT_TARGET)
            over = sum(1 for v in vals if v > high)
            low_cnt = sum(1 for v in vals if v < low)
            out[mtype] = {
                "count": len(vals),
                "avg": round(statistics.fmean(vals), 2),
                "min": round(min(vals), 2),
                "max": round(max(vals), 2),
                "target_low": low,
                "target_high": high,
                "over_target": over,
                "over_target_rate": round(over / len(vals), 3), # 超标率
                "low_count": low_cnt,        # 低血糖次数
            }
        return out
    
    # 3. pattern 确定性判定（不让 LLM 猜）
    def _classify_pattern(
        self, by_type: Dict[str, Dict[str, Any]]
    ) -> Tuple[str, str]:
        f = by_type.get("空腹")
        p = by_type.get("餐后2h")

        # 样本不足：每类至少 3 条才有资格下结论
        f_rate = f["over_target_rate"] if f and f["count"] >= 3 else None
        p_rate = p["over_target_rate"] if p and p["count"] >= 3 else None

        if f_rate is None and p_rate is None:
            return "insufficient", "空腹/餐后样本均不足 3 条，暂无法判断主导类型"

        # 餐后为主
        if p_rate is not None and p_rate >= 0.5 and (f_rate is None or f_rate < 0.3):
            side = "（空腹样本不足）" if f_rate is None else ""
            return (
                "postprandial_dominant",
                f"餐后 2 小时血糖超标为主（{p['over_target']}/{p['count']} 次超 "
                f"{p['target_high']}），空腹相对可控{side}",
            )

        # 空腹为主
        if f_rate is not None and f_rate >= 0.5 and (p_rate is None or p_rate < 0.3):
            side = "（餐后样本不足）" if p_rate is None else ""
            return (
                "fasting_dominant",
                f"空腹血糖超标为主（{f['over_target']}/{f['count']} 次超 "
                f"{f['target_high']}），餐后相对可控{side}",
            )

        # 两者都高
        if (f_rate or 0) >= 0.5 and (p_rate or 0) >= 0.5:
            return "both_high", "空腹与餐后 2 小时均超标，建议整体评估治疗方案"

        # 临界兜底：任一侧超标率 ≥0.3 但未达主导阈值
        if (f_rate is not None and f_rate >= 0.3) or (p_rate is not None and p_rate >= 0.3):
            parts = []
            if f_rate is not None and f_rate >= 0.3:
                parts.append(f"空腹超标 {f['over_target']}/{f['count']}")
            if p_rate is not None and p_rate >= 0.3:
                parts.append(f"餐后超标 {p['over_target']}/{p['count']}")
            return "borderline", f"部分时段临界超标（{'；'.join(parts)}）"

        # 整体达标（可能含某侧样本不足）
        note = ""
        if f_rate is None and p_rate is None:
            note = "（两侧样本均不足）"
        elif f_rate is None:
            note = "（空腹样本不足）"
        elif p_rate is None:
            note = "（餐后样本不足）"
        return "in_target", f"已测量时段整体达标{note}"
    
    # 4. 趋势识别（最小二乘）
    def _detect_trend(self, records: List[BloodSugar]) -> Dict[str, Any]:
        n = len(records)
        if n < 3:
            return {
                "direction": "样本不足",
                "slope": None,
                "r2": None,
                "confidence": "低",
                "description": "记录少于 3 条，无法可靠识别趋势",
            }

        t0 = records[0].measured_at
        #.total_seconds()将时间差转换为秒数，再除以 3600 转换为小时数
        xs = [(r.measured_at - t0).total_seconds() / 3600.0 for r in records]
        ys = [float(r.value) for r in records]

        x_mean = statistics.fmean(xs)
        y_mean = statistics.fmean(ys)
        #时间的离差平方和，斜率的分母
        denom = sum((x - x_mean) ** 2 for x in xs)
        #标准化斜率
        slope = (
            sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys)) / denom
            if denom else 0.0
        )

        #R² 值，趋势置信度
        ss_tot = sum((y - y_mean) ** 2 for y in ys)
        ss_res = sum((y - (y_mean + slope * (x - x_mean))) ** 2 for x, y in zip(xs, ys))
        r2 = 1 - ss_res / ss_tot if ss_tot else 0.0

        if slope > 0.05:
            direction = "上升"
        elif slope < -0.05:
            direction = "下降"
        else:
            direction = "平稳"

        confidence = "高" if r2 >= 0.6 else ("中" if r2 >= 0.3 else "低")

        return {
            "direction": direction,
            "slope": round(slope, 4),
            "r2": round(r2, 3),
            "confidence": confidence,
            "description": f"{direction}趋势（每小时约 {slope:+.3f} mmol/L，R²={r2:.2f}）",
        }

    # 5. 风险评分
    def _assess_risk(
        self, overall: Dict[str, Any], trend: Dict[str, Any]
    ) -> Dict[str, Any]:
        score = 0.0
        reasons: List[str] = []

        # 低血糖优先级最高
        if overall["severe_hypo_count"] > 0:
            score += 50
            reasons.append(f"出现 {overall['severe_hypo_count']} 次严重低血糖(<{HYPO_SEVERE})")
        elif overall["hypo_count"] > 0:
            score += 25
            reasons.append(f"出现 {overall['hypo_count']} 次低血糖(<{HYPO_MILD})")

        # 高血糖
        if overall["severe_hyper_count"] > 0:
            score += 30
            reasons.append(f"出现 {overall['severe_hyper_count']} 次显著高血糖(>{HYPER_SEVERE})")
        elif overall["hyper_count"] > 0:
            score += 15
            reasons.append(f"出现 {overall['hyper_count']} 次高血糖(>{HYPER_MILD})")

        # 达标率
        tir = overall["time_in_range"] / 100.0
        if tir < 0.5:
            score += 25
            reasons.append(f"目标范围达标率仅 {tir:.0%}")
        elif tir < 0.7:
            score += 15
            reasons.append(f"目标范围达标率偏低 {tir:.0%}")

        # 波动性
        cv = overall["cv"]
        if cv > 0.5:
            score += 20
            reasons.append(f"血糖波动大(CV={cv:.0%})")
        elif cv > 0.36:
            score += 10
            reasons.append(f"血糖波动偏高(CV={cv:.0%})")

        # 趋势
        if trend["direction"] == "上升" and trend["confidence"] in ("高", "中"):
            score += 10
            reasons.append("血糖呈上升趋势")
        elif trend["direction"] == "下降" and trend["confidence"] in ("高", "中"):
            if overall["avg"] is not None and overall["avg"] < 5.5:
                score += 10
                reasons.append("血糖下降且均值偏低，警惕低血糖")

        score = min(score, 100.0)
        if score >= 70:
            level = "极高风险"
        elif score >= 45:
            level = "高风险"
        elif score >= 20:
            level = "中风险"
        else:
            level = "低风险"

        if not reasons:
            reasons.append("各项指标均在目标范围内")

        return {
            "level": level,
            "score": round(score, 1),
            "reasons": reasons,
            "advice": self._advice(level),
        }

    def _advice(self, level: str) -> str:
        return {
            "极高风险": "建议立即就医或联系主治医生调整治疗方案。",
            "高风险":   "建议尽快复诊，加强监测频率（每日≥4次）。",
            "中风险":   "建议保持监测，关注饮食与用药依从性。",
            "低风险":   "控制良好，继续保持当前管理方案。",
        }[level]

    def _risk_with_pattern(
        self, overall: Dict[str, Any], trend: Dict[str, Any], pattern: str
    ) -> Dict[str, Any]:
        """pattern 只追加建议文案，不改分数，保证可解释性。"""
        risk = self._assess_risk(overall, trend)
        suffix = {
            "both_high": "；空腹与餐后均超标，建议整体评估",
            "postprandial_dominant": "；以餐后管理为重点",
            "fasting_dominant": "；以空腹/夜间管理为重点",
            "borderline": "；部分时段临界超标，建议加强监测",
        }.get(pattern)
        if suffix:
            risk["advice"] += suffix
        risk["pattern"] = pattern
        return risk

    # 6. 告警
    def _build_alerts(
        self, overall: Dict[str, Any], risk: Dict[str, Any]
    ) -> List[str]:
        alerts = []
        if overall["severe_hypo_count"] > 0:
            alerts.append("⚠️ 检出严重低血糖事件，请立即处理")
        if overall["severe_hyper_count"] > 0:
            alerts.append("⚠️ 检出显著高血糖事件")
        if risk["level"] in ("高风险", "极高风险"):
            alerts.append(f"📌 综合风险等级：{risk['level']}")
        return alerts
health_analyzer = HealthAnalyzer()