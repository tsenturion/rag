"""Адресные проверки лёгкого backend подготовки документов."""

from __future__ import annotations

from pathlib import Path

import pytest
from pypdf import PdfWriter

from rag_prep.config import LoaderConfig, ParserConfig, load_config
from rag_prep.stages.loading import LlamaIndexLoadingStage
from rag_prep.stages.parsing import UnstructuredParsingStage


def _parse(path: Path):
    """Проводит файл через обычную загрузку и лёгкий парсер без внешних моделей."""
    source = LlamaIndexLoadingStage(LoaderConfig())._to_source_file(
        path, input_dir=path.parent
    )
    return (
        UnstructuredParsingStage(
            ParserConfig(backend="lightweight", fail_on_error=True),
            default_section="Полный документ",
        )
        .run([source])
        .elements
    )


def test_html_preserves_blocks_and_ignores_navigation(tmp_path: Path) -> None:
    """Проверяет порядок полезных блоков и отбрасывание навигации и скриптов."""
    path = tmp_path / "guide.html"
    path.write_text(
        "<html><body><nav>Меню</nav><header>Шапка</header>"
        "<h1>Инструкция</h1><p>Проверить доступ</p>"
        "<h2>Шаги</h2><ul><li>Открыть профиль</li></ul>"
        "<table><tr><th>Поле</th><th>Значение</th></tr>"
        "<tr><td>Роль</td><td>Читатель</td></tr></table>"
        "<pre>SELECT *\nFROM users</pre><script>Секрет</script>"
        "<footer>Подвал</footer></body></html>",
        encoding="utf-8",
    )

    elements = _parse(path)

    assert [item.element_type for item in elements] == [
        "Title",
        "NarrativeText",
        "Header",
        "ListItem",
        "Table",
        "CodeSnippet",
    ]
    assert [item.element_index for item in elements] == list(range(6))
    assert elements[4].text == "Поле | Значение\nРоль | Читатель"
    assert elements[5].text == "SELECT *\nFROM users"
    assert elements[4].section == "Шаги"
    assert all(item.element_id for item in elements)
    assert not any("Меню" in item.text or "Секрет" in item.text for item in elements)


def test_txt_keeps_paragraph_boundaries(tmp_path: Path) -> None:
    """Сохраняет перенос внутри абзаца и разделяет абзацы пустой строкой."""
    path = tmp_path / "notes.txt"
    path.write_text("Первый абзац.\nПродолжение.\n\nВторой абзац.\n", encoding="utf-8")

    elements = _parse(path)

    assert [item.text for item in elements] == [
        "Первый абзац.\nПродолжение.",
        "Второй абзац.",
    ]
    assert all(item.element_type == "NarrativeText" for item in elements)


def test_pdf_without_text_fails_clearly(tmp_path: Path) -> None:
    """Проверяет, что PDF без текстового слоя требует OCR, а не даёт пустой результат."""
    path = tmp_path / "scan.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with path.open("wb") as output:
        writer.write(output)

    with pytest.raises(ValueError, match="требуется OCR"):
        _parse(path)


def test_pdf_text_keeps_page_number(tmp_path: Path) -> None:
    """Сверяет текст каждой страницы и номер страницы в её метаданных."""
    reportlab = pytest.importorskip("reportlab.pdfgen.canvas")
    path = tmp_path / "text.pdf"
    canvas = reportlab.Canvas(str(path))
    canvas.drawString(30, 100, "First page text")
    canvas.showPage()
    canvas.drawString(30, 100, "Second page text")
    canvas.save()

    elements = _parse(path)

    assert [item.metadata["page_number"] for item in elements] == [1, 2]
    assert [item.text for item in elements] == ["First page text", "Second page text"]


def test_web_config_selects_lightweight_backend() -> None:
    """Сверяет лёгкий парсер веб-профиля и сохранение обычного выбора в CLI."""
    config = load_config("config/web_preparation.yaml")

    assert config.parser.backend == "lightweight"
    assert config.parser.fail_on_error is True
    assert ParserConfig().backend == "unstructured"
