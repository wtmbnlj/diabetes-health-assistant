from typing import List, Optional
from app.core.knowledge_base import search_knowled

class RAGEngine:
    """RAG引擎。"""
    def retrieve(self, query: str,category: Optional[str] = None,top_k: int = 5,min_score: float = 0.3)-> str:
        '''检索知识库'''
        raw_docs = search_knowled(query,category,top_k)
        docs = [doc for doc in raw_docs if doc['score'] >= min_score]
        return self._build_context(docs)


    def _build_context(self, knowledge_docs: List[dict]) -> str:
        '''
        将检索结果列表转化成带编号的引用字符串
        格式： [参考1](分类|来源：xxx)\n文档内容正文
        ''' 
        if not knowledge_docs: return '暂无相关参考知识'
        parts : List[str] = []

        for i, doc in enumerate(knowledge_docs,start=1):
            category = doc.get('category','未分类')
            meta = doc['metadata'] or {}
            source = meta.get('source','未知来源')
            parts.append(f'[参考{i}]({category}|来源：{source})\n{doc["content"]}')
        return '\n\n'.join(parts)

rag_engine = RAGEngine()