import logging
from typing import Type

from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from core.config import settings

logger = logging.getLogger(__name__)

def build_llm(
    base_url: str = settings.LLM_BASE_URL,
    model: str = settings.LLM_MODEL,
    temperature: float = 0.0,
) -> ChatOpenAI:
    logger.info("Building LLM client for base_url=%s model=%s", base_url, model)
    return ChatOpenAI(
        model=model,
        base_url=base_url,
        api_key="not-needed",
        temperature=temperature,
    )

def build_structured_llm(llm: ChatOpenAI, schema: Type[BaseModel]):
    """Binds the ExtractionResult schema to the model via tool calling."""
    return llm.with_structured_output(schema)