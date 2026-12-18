"""LLM 大模型客户端封装"""
import os
from typing import Dict, List, Optional
from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

# 加载环境变量
load_dotenv() 

class LLMClient:
    def __init__(self):
        api_key = os.getenv("LLM_API_KEY")
        model = os.getenv("LLM_MODEL")
        base_url = os.getenv("LLM_BASE_URL")
        temperature = os.getenv("LLM_TEMPERATURE")
        max_tokens = os.getenv("LLM_MAX_TOKENS")
        self._llm= ChatOpenAI(
            model=model,
            openai_api_key=api_key,
            openai_api_base=base_url,
            temperature=temperature,
            max_tokens=max_tokens
        )



    def build_messages(self,system_prompt:str,user_message:str,chat_history:Optional[List[Dict]]=None)->List:
        """组装消息列表。chat() 和 LangGraph 的 agent 节点共用"""
        messages = [SystemMessage(content=system_prompt)]
        if chat_history:
            for msg in chat_history[-10:]:
                role = msg.get("role")
                content = msg.get("content")
                if role == "user":
                    messages.append(HumanMessage(content=content))
                elif role in ("assistant","bot"):
                    messages.append(AIMessage(content=content))

        messages.append(HumanMessage(content=user_message))
        return messages

    @property
    def llm(self) -> ChatOpenAI:
        """原始 ChatOpenAI 实例，供 LangGraph 的 bind_tools 使用。"""
        return self._llm

    def chat(self,system_prompt:str,user_message:str,chat_history:Optional[List[Dict]]=None)->str:
        messages = self.build_messages(system_prompt, user_message, chat_history)
        try:
            response = self._llm.invoke(messages)
            return str(response.content)
        except Exception as e:
            return f"抱歉，医学助手暂时无法响应，请稍后再试或咨询医生。错误信息: {e}"

llm_client = LLMClient()