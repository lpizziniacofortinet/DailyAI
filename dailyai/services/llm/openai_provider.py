"""OpenAI and OpenAI-compatible LLM provider implementation."""

import os
from typing import Any, List, Optional, Type, TypeVar

from pydantic import BaseModel
from tenacity import retry, retry_if_not_exception_type, stop_after_attempt, wait_exponential

from dailyai.logging_config import get_logger
from dailyai.services.llm.base import BaseLLMClient
from dailyai.services.llm.usage import LLMBudgetExceededError

logger = get_logger("llm.openai")

T = TypeVar("T", bound=BaseModel)


def _openai_usage(response):
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    return (getattr(usage, "prompt_tokens", None), getattr(usage, "completion_tokens", None))


def _openai_text(response) -> str:
    try:
        return response.choices[0].message.content or ""
    except Exception:
        return ""


def _messages_text(messages) -> str:
    return "\n".join(str(m.get("content", "")) for m in messages)


class OpenAILLMClient(BaseLLMClient):
    """Client for OpenAI models and OpenAI-compatible endpoints."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: str = "gpt-4o-mini",
        base_url: Optional[str] = None,
    ):
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY")
        if not self.api_key:
            raise ValueError(
                "OpenAI API key not found. Please provide OPENAI_API_KEY in environment or .env file."
            )
        self.model_name = model_name
        self.base_url = base_url

        try:
            from openai import OpenAI
            self.client = OpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
            )
            logger.info(f"Initialized OpenAI client with model '{self.model_name}' (base_url: {self.base_url or 'default'})")
        except Exception as e:
            logger.error(f"Failed to initialize OpenAI client: {e}")
            raise

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1.5, min=2, max=10),
        retry=retry_if_not_exception_type((ValueError, LLMBudgetExceededError)),
    )
    def generate_text(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        temperature: float = 0.2,
    ) -> str:
        """Generate text using OpenAI API."""
        messages: List[Any] = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        response = self.meter.metered_call(
            lambda: self.client.chat.completions.create(
                model=self.model_name,
                messages=messages,
                temperature=temperature,
            ),
            prompt_text=_messages_text(messages),
            usage_from_response=_openai_usage,
            response_text=_openai_text,
        )
        content = response.choices[0].message.content or ""
        return content.strip()

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1.5, min=2, max=10),
        retry=retry_if_not_exception_type((ValueError, LLMBudgetExceededError)),
    )
    def generate_structured(
        self,
        prompt: str,
        response_model: Type[T],
        system_instruction: Optional[str] = None,
        temperature: float = 0.1,
    ) -> T:
        """Generate structured output validated against a Pydantic model."""
        messages: List[Any] = []
        sys_text = (
            "You are a structured data extraction engine. "
            "You MUST respond ONLY with valid JSON conforming to the requested schema. "
        )
        if system_instruction:
            sys_text = f"{system_instruction}\n\n{sys_text}"

        messages.append({"role": "system", "content": sys_text})
        messages.append({
            "role": "user",
            "content": f"{prompt}\n\nStrictly format output as JSON adhering to this schema: {response_model.model_json_schema()}",
        })

        try:
            # Try structured outputs parse if supported
            response = self.meter.metered_call(
                lambda: self.client.beta.chat.completions.parse(
                    model=self.model_name,
                    messages=messages,
                    response_format=response_model,
                    temperature=temperature,
                ),
                prompt_text=_messages_text(messages),
                usage_from_response=_openai_usage,
                response_text=_openai_text,
            )
            parsed = response.choices[0].message.parsed
            if parsed is not None:
                return parsed
        except LLMBudgetExceededError:
            raise
        except Exception as e:
            logger.debug(f"OpenAI beta parse fell back to json_object mode: {e}")

        # Fallback to standard chat completions with json_object
        fallback = self.meter.metered_call(
            lambda: self.client.chat.completions.create(
                model=self.model_name,
                messages=messages,
                response_format={"type": "json_object"},
                temperature=temperature,
            ),
            prompt_text=_messages_text(messages),
            usage_from_response=_openai_usage,
            response_text=_openai_text,
        )
        raw_text = fallback.choices[0].message.content or "{}"
        return self._parse_pydantic_from_json_text(raw_text, response_model)
