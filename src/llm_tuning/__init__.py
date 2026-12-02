"""Публичный интерфейс для PEFT fine-tuning локальной LLM."""

from typing import TYPE_CHECKING

from llm_tuning.config import FineTuningPipelineConfig, load_fine_tuning_config

if TYPE_CHECKING:
    from llm_tuning.pipeline import FineTuningPipeline

__all__ = [
    "FineTuningPipeline",
    "FineTuningPipelineConfig",
    "load_fine_tuning_config",
]


def __getattr__(name: str):
    """Загружает PyTorch только при обращении к самому пайплайну обучения."""
    if name == "FineTuningPipeline":
        from llm_tuning.pipeline import FineTuningPipeline

        return FineTuningPipeline
    raise AttributeError(f"Модуль {__name__!r} не содержит {name!r}")
