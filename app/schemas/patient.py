from pydantic import BaseModel,ConfigDict
from typing import Optional
from datetime import date,datetime

class PatientBase(BaseModel):
  name: str
  age: int
  gender: str = "未知"
  diabetes_type: str = "2型"
  diagnosis_date: Optional[date] = None # 指定类型，该数据可以缺失
  height: Optional[float] = None 
  weight: Optional[float] = None
  phone: Optional[str] = None
  emergency_contact: Optional[str] = None
  emergency_phone: Optional[str] = None
  medical_history: Optional[str] = None
  allergies: Optional[str] = None
# 创建患者 请求体
class PatientCreate(PatientBase):
  pass

# 更新患者 请求体
class PatientUpdate(BaseModel):
  name: Optional[str] = None
  age: Optional[int] = None
  gender: Optional[str] = None
  diabetes_type: Optional[str] = None
  diagnosis_date: Optional[date] = None
  height: Optional[float] = None
  weight: Optional[float] = None
  phone: Optional[str] = None
  emergency_contact: Optional[str] = None
  emergency_phone: Optional[str] = None
  medical_history: Optional[str] = None
  allergies: Optional[str] = None

  # 患者信息的响应体
class PatientResponse(PatientBase):
  id: int
  created_at: datetime
  updated_at: datetime
  bmi: Optional[float] = None
  bmi_category: Optional[str] = None

  # Pydantic v2 的新配置写法
  # from_attributes=True 会按字段名去模型上取同名属性：
  # bmi 对应 Patient.bmi，bmi_category 对应 Patient.bmi_category。
  # 注意字段名必须和模型里的 @property 名字完全一致，写错了会静默返回 None。
  model_config = ConfigDict(from_attributes=True)