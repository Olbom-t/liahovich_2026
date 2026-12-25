"""Small bounded readers. Source locations survive empty records and header selection."""

import csv
import re
from dataclasses import dataclass
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.utils import range_boundaries
from openpyxl.xml.functions import iterparse

ENCODINGS = ("utf-8-sig", "cp1251", "utf-16")
SEPARATORS = {";": "Точка с запятой", ",": "Запятая", "tab": "Табуляция", "|": "Вертикальная черта"}


class TableError(ValueError):
    """A safe message for the user."""


@dataclass(frozen=True)
class Table:
    headers: tuple[str, ...]
    rows: tuple[tuple[int, tuple[str, ...]], ...]
    header_line: int
    sheets: tuple[str, ...] = ()
    sheet: str = ""
    encoding: str = ""
    separator: str = ""

    levels: tuple[tuple[str, ...], ...] = ()
    merged: tuple[str, ...] = ()


def _merged(archive, path, first, last):
    # Streaming worksheets expose cells, but not the merge ranges after sheetData.
    ranges = []
    with archive.open(path) as src:
        for _, element in iterparse(src, events=("end",)):
            if element.tag.endswith("}mergeCell"):
                ref = element.attrib["ref"]
                left, top, right, bottom = range_boundaries(ref)
                if top <= last and bottom >= first:
                    if top < first or bottom > last:
                        raise TableError(
                            f"Объединение {ref} пересекает границу заголовка. Уточните начало и число строк."
                        )
                    if right > 160 or len(ranges) >= 1600:
                        raise TableError("Слишком большая область заголовка.")
                    ranges.append(ref)
            element.clear()
    return tuple(ranges)


def _make(records, header, height, merged=(), **options):
    levels = []
    rows = []
    cells = width = 0
    for line, values in records:
        if line > 10000 or len(values) > 160:
            raise TableError("Превышен предел чтения. Оставьте до 10 000 строк и до 160 столбцов.")
        if line < header:
            continue
        if not levels and line != header:
            raise TableError("Укажите строку начала записи заголовка.")
        width = max(width, len(values))
        cells += len(values)
        if max(cells, width * (len(rows) + len(levels) + 1)) > 500000 or any(len(v) > 4096 for v in values):
            raise TableError("Слишком большая таблица или длинное поле. Оставьте только столбцы для анализа.")
        if len(levels) < height:
            levels.append(list(values))
        else:
            rows.append((line, tuple(values)))
    if len(levels) != height:
        raise TableError("Строки заголовка не найдены. Проверьте начало и высоту заголовка.")
    for ref in merged:
        width = max(width, range_boundaries(ref)[2])
    if width * (len(rows) + height) > 500000:
        raise TableError("Слишком большая таблица.")
    for level in levels:
        level.extend([""] * (width - len(level)))
    for ref in merged:
        left, top, right, bottom = range_boundaries(ref)
        label = levels[top - header][left - 1]
        for j in range(top - header, bottom - header + 1):
            for i in range(left - 1, right):
                if levels[j][i] and levels[j][i] != label:
                    raise TableError("В объединении заголовка несколько значений.")
                levels[j][i] = label
    headers = tuple(" / ".join(dict.fromkeys(v.strip() for v in col if v.strip())) for col in zip(*levels))
    if any(len(v) > 4096 for v in headers):
        raise TableError("Слишком длинная подпись заголовка.")
    return Table(
        headers,
        tuple((n, row + ("",) * (width - len(row))) for n, row in rows),
        header,
        levels=tuple(map(tuple, levels)),
        merged=merged,
        **options,
    )


def _records(text, sep):
    reader = csv.reader(StringIO(text, newline=""), delimiter="\t" if sep == "tab" else sep, strict=True)
    while True:
        line = reader.line_num + 1
        try:
            yield line, next(reader)
        except StopIteration:
            break
        except csv.Error as exc:
            raise TableError(f"CSV, строка {line}. Проверьте разделитель, кавычки и длину поля.") from exc


def _value(cell):
    value = cell.value
    if cell.data_type == "f":
        return str(value) if isinstance(value, str) else "=формула"
    if value is None:
        return ""
    if isinstance(value, (int, float)) and "%" in (cell.number_format or ""):
        # Keep percent units visible even for Excel 0% and 100% (stored as integers).
        fmt = re.fullmatch(r"0(?:[.]([0]+))?%", cell.number_format)
        if not fmt or len(fmt[1] or "") > 10:
            return f"{value} (формат %)"
        from decimal import ROUND_HALF_UP, Decimal

        places = len(fmt[1] or "")
        if not 0 <= value <= 1:
            return f"{value} (формат %)"
        shown = (Decimal(str(value)) * 100).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        return f"{shown:f}%"
    if isinstance(value, int) and re.fullmatch(r"0{2,32}", cell.number_format or ""):
        return str(value).zfill(len(cell.number_format))
    return str(value)


def read_table(name, raw, *, header=1, height=1, sheet="", encoding="", separator=""):
    suffix = Path(name).suffix.lower()
    if not 1 <= header <= 10000 or not raw:
        raise TableError("Нужны непустой файл и номер строки заголовков от 1 до 10 000.")
    if not 1 <= height <= 10:
        raise TableError("Заголовок может занимать от 1 до 10 строк.")
    if suffix == ".csv":
        if encoding and encoding not in ENCODINGS or separator and separator not in SEPARATORS:
            raise TableError("Выберите кодировку и разделитель из списка.")
        bom = raw.startswith((b"\xff\xfe", b"\xfe\xff"))
        codecs = [encoding] if encoding else (["utf-16"] if bom else ENCODINGS[:2])
        for codec in codecs:
            if (codec == "utf-16") != bom:
                continue
            try:
                text = raw.decode(codec)
            except UnicodeError:
                continue
            if "\x00" not in text:
                break
        else:
            raise TableError("Проверьте кодировку CSV. Для UTF-16 требуется метка BOM.")
        if not separator:
            lines = text.splitlines()[header - 1 : header + 8]
            try:
                char = csv.Sniffer().sniff("\n".join(lines), delimiters=";,\t|").delimiter
            except csv.Error:
                char = max(";,\t|", key=lambda ch: sum(line.count(ch) for line in lines))
            separator = "tab" if char == "\t" else char
        return _make(_records(text, separator), header, height, encoding=codec, separator=separator)
    if suffix != ".xlsx":
        raise TableError("Поддерживаются только файлы .csv и .xlsx.")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            if len(archive.infolist()) > 1000 or sum(f.file_size for f in archive.infolist()) > 64 * 1024**2:
                raise TableError("Слишком большая книга. Сохраните нужный лист отдельно.")
        book = load_workbook(BytesIO(raw), read_only=True, data_only=False, keep_links=False)
        try:
            sheets = tuple(s.title for s in book.worksheets)
            if not sheets or sheet and sheet not in sheets:
                raise TableError("Выберите существующий лист с данными.")
            ws = book[sheet or sheets[0]]
            ws.reset_dimensions()
            records = ((n, [_value(c) for c in row]) for n, row in enumerate(ws.iter_rows(), 1))
            merged = _merged(book._archive, ws._worksheet_path, header, header + height - 1)
            return _make(records, header, height, merged, sheets=sheets, sheet=ws.title)
        except TableError as exc:
            exc.sheets = sheets
            raise
        finally:
            book.close()
    except TableError:
        raise
    except Exception as exc:
        # Damaged XLSX files can fail in the zip, XML or spreadsheet decoder.
        raise TableError("Не удалось прочитать Excel. Сохраните файл как .xlsx без пароля.") from exc
