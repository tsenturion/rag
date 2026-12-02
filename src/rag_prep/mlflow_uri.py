"""Разрешение адреса MLflow для RAG-конвейера."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname
from uuid import uuid4


def resolve_mlflow_tracking_uri(uri: str, *, base_dir: Path) -> str:
    """Разрешает локальный MLflow URI относительно корня конфигурации."""
    value = uri.strip()
    if value.startswith("sqlite:///"):
        database = value.removeprefix("sqlite:///")
        if database == ":memory:":
            return value
        path = Path(database).expanduser()
        if not path.is_absolute() and not path.drive:
            path = base_dir / path
        return f"sqlite:///{path.resolve().as_posix()}"

    if urlparse(value).scheme:
        return value

    path = Path(value).expanduser()
    if not path.is_absolute() and not path.drive:
        path = base_dir / path
    return str(path.resolve())


def _sqlite_artifact_root(uri: str) -> Path | None:
    """Определяет каталог артефактов по местоположению файловой SQLite БД."""
    if not uri.startswith("sqlite:///"):
        return None
    database = uri.removeprefix("sqlite:///")
    if database == ":memory:":
        return None
    return Path(database).resolve().parent


def configure_mlflow_experiment(tracking_uri: str, name: str) -> None:
    """Закрепляет артефакты локального эксперимента рядом с его SQLite БД."""
    import mlflow
    from mlflow.exceptions import MlflowException

    root = _sqlite_artifact_root(tracking_uri)
    if root is not None:
        root.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(tracking_uri)
    if root is None:
        mlflow.set_experiment(name)
        return

    experiment = mlflow.get_experiment_by_name(name)
    if experiment is None:
        try:
            experiment_id = mlflow.create_experiment(
                name, artifact_location=(root / "artifacts" / uuid4().hex).as_uri()
            )
        except MlflowException as exc:
            if exc.error_code != "RESOURCE_ALREADY_EXISTS":
                raise
            # Другой worker мог зарегистрировать эксперимент после нашего запроса.
            experiment = mlflow.get_experiment_by_name(name)
            if experiment is None:
                raise
        else:
            mlflow.set_experiment(experiment_id=experiment_id)
            return

    location = experiment.artifact_location
    uri = urlparse(location)
    if uri.scheme == "file":
        unc = f"//{uri.netloc}" if uri.netloc not in {"", "localhost"} else ""
        location = url2pathname(unc + uri.path)
    path = Path(location)
    if uri.scheme in {"", "file"} or path.is_absolute():
        if not path.is_absolute() or not path.resolve().is_relative_to(root):
            raise ValueError(
                f"MLflow-эксперимент {name!r} указывает за пределы каталога SQLite БД. "
                "После переноса проекта обновите пути к его артефактам."
            )
    mlflow.set_experiment(experiment_id=experiment.experiment_id)
