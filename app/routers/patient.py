""" 患者管理 API 路由 """
from fastapi import APIRouter, HTTPException, Query
from typing import List
from app.models.patient import Patient
from app.schemas.patient import PatientResponse,PatientCreate,PatientUpdate

router = APIRouter(prefix="/patients",tags=["patients"])

#获取患者列表，使用PatientResponse 来校验过滤。将其生成还有PatientResponse类元素的列表，剔除敏感信息
@router.get("/",response_model=List[PatientResponse])
async def list_patients(
    skip: int=0,#跳过指定数量记录，达到分页效果
    limit: int=20,#分页数量
):
    patients = await Patient.all().offset(skip).limit(limit)
    return patients

@router.get("/{patient_id}",response_model=PatientResponse)
async def get_patient(patient_id: int):
    patient = await Patient.get(id=patient_id)
    if not patient:
        raise HTTPException(status_code=404,detail="患者不存在")
    return patient

@router.post("/",response_model=PatientResponse)
async def create_patient(patient: PatientCreate):
    #model_dump()将PatientCreate类对象转为字典
    patient = await Patient.create(**patient.model_dump())
    return patient

@router.put("/{patient_id}",response_model=PatientResponse)
async def update_patient(patient_id: int,data: PatientUpdate):
    patient = await Patient.get(id=patient_id)
    if not patient:
        raise HTTPException(status_code=404,detail="患者不存在")
    # 提取已设置的字段进行更新
    # exclude_unset=True：排除未设置的字段。
    update_data = data.model_dump(exclude_unset=True)
    for key,value in update_data.items():
        #动态设置对象的属性 setattr(object, name, value)
        setattr(patient,key,value)
    await patient.save()
    return patient

@router.delete("/{patient_id}")
async def delete_patient(patient_id: int):
  """删除患者"""
  patient = await Patient.get_or_none(id=patient_id)
  if not patient:
    raise HTTPException(status_code=404, detail="患者不存在")
  
  await patient.delete() # 异步删除
  return {"message": "删除成功"}