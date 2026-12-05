"""Clientes LLM: mock (sin costo), Ollama (local) y Anthropic (nube).

LangChain se usa solo para cliente, prompt y parser de salida estructurada.
"""

from dataclasses import dataclass
from typing import Any, Protocol

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel

from src.config import Settings
from src.llm.mock import mock_suggestion
from src.llm.prompts.triage_v3 import (
    PROMPT_VERSION,
    RETRY_NOTE,
    SYSTEM_PROMPT,
    USER_TEMPLATE,
)
from src.llm.schemas import TriageSuggestion

DEFAULT_MODELS = {"mock": "mock-rules-v1", "ollama": "qwen2.5:7b", "anthropic": "claude-haiku-5-5"}
MAX_OUTPUT_TOKENS = 1024


class LLMError(Exception):
    """El proveedor falló o devolvió una salida que no valida contra el esquema."""


@dataclass(frozen=True)
class LLMResult:
    suggestion: TriageSuggestion
    provider: str
    model: str
    prompt_version: str
    input_tokens: int = 0
    output_tokens: int = 0


class TriageLLM(Protocol):
    def suggest(self, text: str, retry_terms: tuple[str, ...] = ()) -> LLMResult:
        """`retry_terms`: términos clínicos rechazados en el intento anterior."""
        ...


class MockTriageLLM:
    """Determinístico y sin red: para tests y para correr todo sin credenciales."""

    def suggest(self, text: str, retry_terms: tuple[str, ...] = ()) -> LLMResult:
        return LLMResult(mock_suggestion(text), "mock", DEFAULT_MODELS["mock"], PROMPT_VERSION)


class LangChainTriageLLM:
    """Prompt versionado + modelo de chat + salida estructurada validada con Pydantic."""

    def __init__(self, provider: str, model_name: str, chat_model: BaseChatModel) -> None:
        self._provider = provider
        self._model_name = model_name
        structured = chat_model.with_structured_output(
            TriageSuggestion, method="json_schema", include_raw=True
        )
        first = ChatPromptTemplate.from_messages(
            [("system", SYSTEM_PROMPT), ("human", USER_TEMPLATE)]
        )
        retry = ChatPromptTemplate.from_messages(
            [("system", SYSTEM_PROMPT), ("human", f"{USER_TEMPLATE}\n\n{RETRY_NOTE}")]
        )
        self._chain = first | structured
        self._retry_chain = retry | structured

    def suggest(self, text: str, retry_terms: tuple[str, ...] = ()) -> LLMResult:
        try:
            if retry_terms:
                output: Any = self._retry_chain.invoke(
                    {"text": text, "terms": ", ".join(retry_terms)}
                )
            else:
                output = self._chain.invoke({"text": text})
        except Exception as exc:  # errores de red/proveedor, de cualquier SDK
            raise LLMError(f"{self._provider}: fallo al invocar el modelo: {exc}") from exc
        parsed, raw = output.get("parsed"), output.get("raw")
        if output.get("parsing_error") is not None or not isinstance(parsed, BaseModel):
            raise LLMError(f"{self._provider}: salida inválida: {output.get('parsing_error')}")
        suggestion = TriageSuggestion.model_validate(parsed.model_dump())
        tokens_in, tokens_out = _usage(raw)
        return LLMResult(
            suggestion, self._provider, self._model_name, PROMPT_VERSION, tokens_in, tokens_out
        )


def _usage(raw: object) -> tuple[int, int]:
    if isinstance(raw, AIMessage) and raw.usage_metadata:
        return raw.usage_metadata["input_tokens"], raw.usage_metadata["output_tokens"]
    return 0, 0


def _chat_model(settings: Settings, model_name: str) -> BaseChatModel:
    if settings.triage_llm_provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(
            model=model_name,
            base_url=settings.triage_ollama_base_url,
            temperature=settings.triage_llm_temperature,
            num_predict=MAX_OUTPUT_TOKENS,
        )
    from langchain_anthropic import ChatAnthropic

    if settings.anthropic_api_key is None:
        raise LLMError("anthropic: falta ANTHROPIC_API_KEY")
    # Los modelos Claude actuales rechazan temperature distinta del default: no se envía.
    # Effort bajo: es una clasificación corta sobre listas cerradas.
    return ChatAnthropic(
        model_name=model_name,
        api_key=settings.anthropic_api_key,
        max_tokens_to_sample=MAX_OUTPUT_TOKENS * 4,
        output_config={"effort": "low"},
        timeout=60,
        stop=None,
    )


def build_llm(settings: Settings) -> TriageLLM:
    provider = settings.triage_llm_provider
    if provider == "mock":
        return MockTriageLLM()
    model_name = settings.triage_llm_model or DEFAULT_MODELS[provider]
    return LangChainTriageLLM(provider, model_name, _chat_model(settings, model_name))
