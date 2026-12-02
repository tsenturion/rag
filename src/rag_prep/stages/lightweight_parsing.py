"""Лёгкий разбор текстовых PDF, HTML и TXT без OCR и моделей."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from bs4 import BeautifulSoup
from pypdf import PdfReader

from rag_prep.models import SourceFile

_PARAGRAPHS = re.compile(r"\n\s*\n+")
_HTML_BLOCKS = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "table", "pre"}
_IGNORED_HTML = {"script", "style", "nav", "header", "footer", "noscript", "template"}


@dataclass(frozen=True)
class LightweightElement:
    """Совместимый с общей стадией текстовый элемент и его метаданные."""

    text: str
    category: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        """Позволяет общей стадии получить текст без привязки к библиотеке parser."""
        return self.text


def parse_lightweight(source: SourceFile, *, encoding: str) -> list[LightweightElement]:
    """Выбирает библиотечный разбор по типу файла и явно отклоняет сканы PDF."""
    if source.file_type == "pdf":
        return _parse_pdf(source)
    if source.file_type in {"html", "htm"}:
        return _parse_html(source, encoding=encoding)
    if source.file_type == "txt":
        return _parse_text(source, encoding=encoding)
    raise ValueError(f"Лёгкий парсер не поддерживает формат: {source.file_type}")


def _parse_pdf(source: SourceFile) -> list[LightweightElement]:
    """Извлекает встроенный текст по страницам, не подменяя OCR пустым успехом."""
    reader = PdfReader(source.path)
    elements: list[LightweightElement] = []
    for page_number, page in enumerate(reader.pages, start=1):
        page_text = page.extract_text() or ""
        for paragraph in _PARAGRAPHS.split(page_text):
            text = paragraph.strip()
            if text:
                elements.append(
                    LightweightElement(
                        text=text,
                        category="NarrativeText",
                        metadata={"page_number": page_number},
                    )
                )
    if not elements:
        raise ValueError("PDF не содержит извлекаемого текста; для скана требуется OCR")
    return elements


def _parse_html(source: SourceFile, *, encoding: str) -> list[LightweightElement]:
    """Сохраняет порядок смысловых блоков, исключая служебную разметку страницы."""
    soup = BeautifulSoup(source.path.read_text(encoding=encoding), "lxml")
    for tag in soup.find_all(_IGNORED_HTML):
        tag.decompose()

    root = soup.body or soup
    elements: list[LightweightElement] = []
    for tag in root.find_all(_HTML_BLOCKS):
        if tag.find_parent(_HTML_BLOCKS):
            continue
        if tag.name == "table":
            rows = []
            for row in tag.find_all("tr"):
                cells = [
                    cell.get_text(" ", strip=True)
                    for cell in row.find_all(["th", "td"], recursive=False)
                ]
                if cells:
                    rows.append(" | ".join(cells))
            text = "\n".join(rows).strip()
            category = "Table"
        elif tag.name == "pre":
            text = tag.get_text().strip()
            category = "CodeSnippet"
        else:
            text = tag.get_text(" ", strip=True)
            category = (
                "Title"
                if tag.name == "h1"
                else "Header"
                if tag.name.startswith("h")
                else "ListItem"
                if tag.name == "li"
                else "NarrativeText"
            )
        if text:
            elements.append(LightweightElement(text=text, category=category))
    if not elements and (text := root.get_text(" ", strip=True)):
        elements.append(LightweightElement(text=text, category="NarrativeText"))
    return elements


def _parse_text(source: SourceFile, *, encoding: str) -> list[LightweightElement]:
    """Преобразует непустые абзацы текстового файла в самостоятельные элементы."""
    contents = source.path.read_text(encoding=encoding)
    return [
        LightweightElement(text=text, category="NarrativeText")
        for paragraph in _PARAGRAPHS.split(contents)
        if (text := paragraph.strip())
    ]
