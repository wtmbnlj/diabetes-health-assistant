"""
ChromaDB 向量数据库。
​
负责医学知识文档的向量嵌入存储与语义检索。
每个文档由 content（文本内容）、metadata（分类/来源）和 embedding（语义向量）组成。
查询时根据用户问题与文档向量的余弦相似度返回 top_k 条最相关内容。
"""

import hashlib
from pathlib import Path
from typing import Any, Dict, List, Optional
from dotenv import load_dotenv
import chromadb
import os
from langchain_huggingface import HuggingFaceEmbeddings

# 加载环境变量
load_dotenv()

class VectorStore:
    '''ChromaDB 向量数据库管理器'''
    def __init__(self):
        chroma_persist_dir = os.getenv("CHROMA_PERSIST_DIR")
        chroma_collection_name = os.getenv("CHROMA_COLLECTION_NAME")
        #创建目录，parent = True 创建父目录， exist_ok = True 存在则不创建
        Path(chroma_persist_dir).mkdir(parents=True, exist_ok=True)
        #实例化持久化客户端
        self.client = chromadb.PersistentClient(path=chroma_persist_dir)
        #设置中文词嵌入模型
        self.embedding = HuggingFaceEmbeddings(model_name="paraphrase-multilingual-MiniLM-L12-v2",encode_kwargs={"normalize_embeddings": True})
        #创建或者获取集合
        self.collection = self.client.get_or_create_collection(name=chroma_collection_name,metadata={"hnsw:space": "cosine"})
    def add_documents(self, documents: List[str], metadatas: Optional[List[Dict[str, Any]]] = None,ids: Optional[List[str]] = None):
        '''
        向向量库批量添加文档
        documents: 要存入的纯文本文档列表
        metadatas: 文档的元数据列表
        ids: 文档的id列表
        '''
        if ids is None:
            ids = [hashlib.md5(doc.encode("utf-8")).hexdigest() for doc in documents]
        #一次性生成全量向量
        embeddings = self.embedding.embed_documents(documents)
        #分批写入，每批 100 条。
        batch_size = 100
        for start in range(0, len(documents), batch_size):
            end = start + batch_size
            self.collection.add(
                documents=documents[start:end],
                embeddings=embeddings[start:end],
                metadatas=metadatas[start:end] if metadatas else None,
                ids=ids[start:end],
            )

    def delete(self, ids: List[str])-> None:
        self.collection.delete(ids=ids)

    def count(self)-> int:
        '''返回数据库中的文档数量.用于判断知识库是否初始化'''
        return int(self.collection.count())
    def query(
        self,
        query_text: str,
        top_k: Optional[int] = None,
        where: Optional[Dict] = None,
    ) -> Dict:
        """
         语义检索：返回与查询文本最相似的 top_k 条文档
         query_text: 查询文本
         top_k: 返回的文档数量
         where: ChromaDB 元数据过滤条件，例如：{"来源":"医疗期刊"}
         """
        top_k = int(top_k or os.getenv("RAG_TOP_K") or 5)
 
        # 生成语义向量
        query_embedding = self.embedding.embed_query(query_text)

        # 查询集合
        results = self.collection.query(
          query_embeddings=[query_embedding],  # 单个查询向量
          n_results=top_k,         
          where=where,            # 元数据过滤条件
          include=["documents", "metadatas", "distances"], # 返回的字段：文档内容、元数据和余弦距离
         )
        return {
          "documents": results["documents"][0] if results.get("documents") else [],
          "metadatas": results["metadatas"][0] if results.get("metadatas") else [],
          "distances": results["distances"][0] if results.get("distances") else [],
         }

vector_store = VectorStore()