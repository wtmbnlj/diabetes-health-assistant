"""血糖记录 API 路由。"""
from datetime import datetime, timedelta,timezone
from typing import List
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query, HTTPException
from tortoise.expressions import Q
from app.models.patient import Patient
from app.models.blood_sugar import BloodSugar
from app.schemas.blood_sugar import (
  BloodSugarCreate,
  BloodSugarUpdate,
  BloodSugarResponse,
  BloodSugarStatsResponse,
  RiskAdviceResponse,
)
from app.core.health_analyzer import health_analyzer
from app.core import advice as advice_service

router = APIRouter(prefix="/blood-sugar", tags=["blood-sugar"])
BEIJING_TZ = ZoneInfo("Asia/Shanghai")

@router.post("/",response_model=BloodSugarResponse)
async def create_record(data: BloodSugarCreate) :
    await Patient.get_or_none(id=data.patient_id)
    record = await BloodSugar.create(**data.model_dump())

    return BloodSugarResponse(
    id=record.id,
    patient_id=record.patient_id,
    value=record.value,
    measure_type=record.measure_type,
    measured_at=record.measured_at,
    note=record.note,
    status=record.status,
    created_at=record.created_at,
   )

@router.get("/patient/{patient_id}",response_model=List[BloodSugarResponse])
async def get_records(patient_id: int,days: int=Query(7,ge=1,le=90)):
    await Patient.get_or_none(id=patient_id)
    # 获取指定患者指定天数的血糖记录
    since = datetime.now(BEIJING_TZ).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days)
    records = await BloodSugar.filter(patient_id=patient_id,measured_at__gte=since).order_by("-measured_at").all()
    
    return [
    BloodSugarResponse(
      id=r.id,
      patient_id=r.patient_id,
      value=r.value,
      measure_type=r.measure_type,
      measured_at=r.measured_at,
      note=r.note,
      status=r.status,
      created_at=r.created_at,
     )
    for r in records
   ]

@router.put('/{record_id}',response_model=BloodSugarResponse)
async def update_record(record_id: int,data: BloodSugarUpdate):
    record = await BloodSugar.get_or_none(id=record_id)
    if not record:
        raise HTTPException(status_code=404,detail="记录不存在")
    # 提取已设置字段进行更新,exclude_unset=True：排除未设置
    update_data = data.model_dump(exclude_unset=True)
    for key,value in update_data.items():
        setattr(record,key,value)

    await record.save()
    # 返回更新后的记录 从数据库重新加载模型实例的最新数据
    await record.refresh_from_db()

    return BloodSugarResponse(
    id=record.id,
    patient_id=record.patient_id,
    value=record.value,
    measure_type=record.measure_type,
    measured_at=record.measured_at,
    note=record.note,
    status=record.status,
    created_at=record.created_at,
   )

# 删除血糖记录
@router.delete("/{record_id}")
async def delete_record(record_id: int):
  record = await BloodSugar.get_or_none(id=record_id)
  if not record:
    raise HTTPException(status_code=404, detail="血糖记录不存在")
  await record.delete()
  return {"message": "删除成功"}

# 获取患者血糖统计
@router.get("/patient/{patient_id}/stats", response_model=BloodSugarStatsResponse)
async def get_stats(patient_id: int, days: int = Query(7, ge=1, le=90)):
  """获取患者近N天血糖统计数据，包含平均血糖、达标率、趋势和风险等级。"""
  await Patient.get_or_none(id=patient_id)
  analysis = await health_analyzer.analyze_blood_sugar(patient_id, days)
  return BloodSugarStatsResponse(**analysis)


# 获取风险建议：高风险自动调 Agent 生成，低/中风险走静态文案
@router.get("/patient/{patient_id}/advice", response_model=RiskAdviceResponse)
async def get_advice(patient_id: int, days: int = Query(7, ge=1, le=90)):
  """低频接口。高风险第一次调用约 20 秒（要跑 Agent），之后命中缓存秒回。"""
  patient = await Patient.get_or_none(id=patient_id)
  if not patient:
    raise HTTPException(status_code=404, detail="患者不存在")
  return await advice_service.get_advice(patient_id, days)
