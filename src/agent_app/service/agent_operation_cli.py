"""Исполнитель фоновых агентских операций из доверенного снимка конфигурации."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from agent_app.config import load_agent_config
from agent_app.multi_agent.models import ComparisonScenario, ComparisonScenarioSuite
from agent_app.multi_agent.runtime import MultiAgentRuntime
from agent_app.observability.logging import configure_service_logging
from agent_app.service.operations import public_data

LOGGER = logging.getLogger(__name__)


def main() -> None:
    """Запускает один доверенный профиль и записывает результат до сигнала об ошибке."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument(
        "--kind", choices=("multi-agent", "agent-compare"), required=True
    )
    parser.add_argument("--request", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    request = json.loads(Path(args.request).read_text(encoding="utf-8"))
    config = load_agent_config(args.config)
    configure_service_logging(
        config.logging.level, json_format=config.logging.json_format
    )
    LOGGER.info("Агентская операция начата: kind=%s", args.kind)
    runtime = MultiAgentRuntime(config)
    try:
        if args.kind == "multi-agent":
            response = runtime.ask(**request).response
            result = {
                "kind": args.kind,
                "result": response.model_dump(mode="json"),
                "comparison": None,
            }
            degraded = response.degraded
        else:
            suite = ComparisonScenarioSuite(
                scenarios=[
                    ComparisonScenario(
                        id="web-request",
                        title="Запрос пользователя",
                        request=request["message"],
                    )
                ]
            )
            report = runtime.compare(
                suite, user_id=request["user_id"], session_prefix=request["session_id"]
            )
            result = {
                "kind": args.kind,
                "result": None,
                "comparison": report.model_dump(mode="json"),
            }
            degraded = any(case.multi.degraded for case in report.cases)
        Path(args.output).write_text(
            json.dumps(public_data(result), ensure_ascii=False), encoding="utf-8"
        )
        if degraded:
            raise RuntimeError(
                "Агентская операция завершилась в деградированном режиме."
            )
        LOGGER.info("Агентская операция завершена: kind=%s", args.kind)
    except Exception:
        LOGGER.exception("Агентская операция завершилась ошибкой: kind=%s", args.kind)
        raise
    finally:
        runtime.close()


if __name__ == "__main__":
    main()
