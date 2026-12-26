"""The only place that talks to OpenAI. Answers must match a Pydantic schema or they are refused."""
from __future__ import annotations

import logging
from typing import TypeVar

from pydantic import BaseModel, ValidationError

import config

T = TypeVar("T", bound=BaseModel)
log = logging.getLogger(__name__)


class LLMError(Exception):
    """An AI problem, phrased for the user. Never contains the API key or the prompt."""


class LLMClient:
    def __init__(self, api_key: str, model: str, client: object | None = None):
        if client is None:
            from openai import OpenAI
            client = OpenAI(api_key=api_key, timeout=90, max_retries=2)
        self._client, self.model = client, model

    def parse(self, instructions: str, user_input: str, schema: type[T]) -> T:
        import openai
        try:
            r = self._client.responses.parse(model=self.model, instructions=instructions, input=user_input,
                                             text_format=schema, store=False)
        except openai.AuthenticationError as exc:
            raise LLMError("the API key was refused; check OPENAI_API_KEY") from exc
        except openai.RateLimitError as exc:
            raise LLMError("the usage limit is reached or the account has no credit") from exc
        except openai.APITimeoutError as exc:
            raise LLMError("the service took too long to answer") from exc
        except openai.APIConnectionError as exc:
            raise LLMError("there is no connection to OpenAI") from exc
        except openai.NotFoundError as exc:
            raise LLMError(f"the model '{self.model}' is not available for this key") from exc
        except openai.APIError as exc:
            log.warning("OpenAI error: %s", type(exc).__name__)
            raise LLMError("OpenAI returned an error") from exc
        except ValidationError as exc:
            raise LLMError("the answer did not have the expected structure") from exc
        out = getattr(r, "output_parsed", None)
        if out is None:
            raise LLMError("the model gave no usable answer")
        return out


def get_llm() -> LLMClient | None:
    """A client when a key is configured and AI is not switched off, otherwise None."""
    return LLMClient(config.openai_api_key(), config.openai_model()) if config.ai_enabled() else None
