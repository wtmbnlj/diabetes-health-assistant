from pydantic import BaseModel, ConfigDict
from typing import Dict, List, Optional
from datetime import datetime

class BloodSugarBase(BaseModel):
  value: float
  measure_type: str
  measured_at: datetime
  note: Optional[str] = None

class BloodSugarCreate(BloodSugarBase):
  patient_id: int

class BloodSugarUpdate(BaseModel):
  value: Optional[float] = None
  measure_type: Optional[str] = None
  measured_at: Optional[datetime] = None
  note: Optional[str] = None

class BloodSugarResponse(BloodSugarBase):
  id: int
  patient_id: int
  status: Optional[str] = None
  created_at: datetime

  model_config = ConfigDict(from_attributes=True)


# ---------- 血糖统计（对齐 health_analyzer.analyze_blood_sugar 的新结构）----------

class ByTypeStat(BaseModel):
  """单个测量时段的统计。"""
  count: int
  avg: float
  min: float
  max: float
  target_low: float
  target_high: float
  over_target: int          # 高于目标上限的次数
  over_target_rate: float   # 超标率 0~1
  low_count: int            # 低于目标下限的次数

class PatternMeta(BaseModel):
  """pattern 对应的中文说明与建议。"""
  label: str
  hint: str
  advice: str

class TrendInfo(BaseModel):
  direction: str                       # 上升/下降/平稳/无数据
  slope: Optional[float] = None
  r2: Optional[float] = None
  confidence: str                      # 高/中/低
  description: str

class RiskInfo(BaseModel):
  level: str                           # 极低/低风险/中风险/高风险/极高风险/未知
  score: Optional[float] = None        # 0~100，越高越危险
  reasons: List[str] = []
  advice: str = ""
  pattern: Optional[str] = None

class BloodSugarStatsResponse(BaseModel):
  patient_id: Optional[int] = None
  period_days: int
  record_count: int

  # 总体统计。无数据时全部为 None，前端显示 "—"
  avg: Optional[float] = None
  median: Optional[float] = None
  std: Optional[float] = None
  cv: Optional[float] = None           # 变异系数，波动性
  min: Optional[float] = None
  max: Optional[float] = None
  range: Optional[float] = None
  time_in_range: Optional[float] = None  # 达标率，百分比 0~100

  hypo_count: int = 0
  severe_hypo_count: int = 0
  hyper_count: int = 0
  severe_hyper_count: int = 0

  by_type: Dict[str, ByTypeStat] = {}
  pattern: str = "insufficient"
  pattern_text: str = ""
  pattern_meta: Optional[PatternMeta] = None
  trend: TrendInfo
  risk: RiskInfo
  alerts: List[str] = []


class RiskAdviceResponse(BaseModel):
  """风险建议。高风险由 Agent 生成，其余走静态文案。"""
  patient_id: int
  period_days: int
  risk_level: str
  # 是否走了 Agent（高风险为 True）
  need_agent: bool = False
  # 前端卡片配色：error / warning / success / info
  display_kind: str = "info"
  advice: str
  # agent（本次新生成）/ cache（命中缓存）/ static（静态文案）/ error（Agent 失败）
  source: str = "static"
  disclaimer: str = ""
