"""Runtime configuration — environment only; secrets never live in code.

On Azure App Service these values come from Key Vault references
(see infra/main.bicep). Locally, copy .env.example to .env.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    # Azure OpenAI
    openai_endpoint: str = ""
    openai_api_key: str = ""
    openai_deployment: str = "gpt-4o"
    openai_api_version: str = "2024-06-01"
    # OpenAI-compatible API (Ollama, vLLM, llama.cpp, etc.)
    openai_compatible_base_url: str = ""

    # Azure AI Document Intelligence
    di_endpoint: str = ""
    di_api_key: str = ""

    # Pipeline behaviour
    max_conversion_retries: int = 3
    temperature: float = 0.0
    max_tokens_page: int = 8000
    max_tokens_plan: int = 8000
    prompt_dir: str = "prompts"

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            openai_endpoint=os.environ.get("AZURE_OPENAI_ENDPOINT", ""),
            openai_api_key=os.environ.get("AZURE_OPENAI_API_KEY", ""),
            openai_deployment=os.environ.get("AZURE_OPENAI_DEPLOYMENT", "gpt-4o"),
            openai_api_version=os.environ.get("AZURE_OPENAI_API_VERSION", "2024-06-01"),
            openai_compatible_base_url=os.environ.get("OPENAI_COMPATIBLE_BASE_URL", ""),
            di_endpoint=os.environ.get("AZURE_DI_ENDPOINT", ""),
            di_api_key=os.environ.get("AZURE_DI_API_KEY", ""),
            max_conversion_retries=int(os.environ.get("MAX_RETRIES", "3")),
            temperature=float(os.environ.get("TEMPERATURE", "0.0")),
            max_tokens_page=int(os.environ.get("MAX_TOKENS_PAGE", "8000")),
            max_tokens_plan=int(os.environ.get("MAX_TOKENS_PLAN", "8000")),
            prompt_dir=os.environ.get("PROMPT_DIR", "prompts"),
        )

    def require_openai(self) -> None:
        if not self.openai_endpoint and not self.openai_compatible_base_url:
            raise RuntimeError(
                "AZURE_OPENAI_ENDPOINT or OPENAI_COMPATIBLE_BASE_URL is not set"
            )

    def require_di(self) -> None:
        if not self.di_endpoint:
            raise RuntimeError("AZURE_DI_ENDPOINT is not set (needed for PDF input)")


settings = Settings.from_env()
