"""Small bounded readers. Source locations survive empty records and header selection."""

import csv
import re
from dataclasses import dataclass
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook

ENCODINGS = ("utf-8-sig", "cp1251")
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


def _make(records, header, **options):
    names = None
    rows = []
    cells = 0
    width = 0
    for line, values in records:
        if line > 10000 or len(values) > 160:
            raise TableError("Превышен предел чтения. Оставьте до 10 000 строк и до 160 столбцов.")
        if line < header:
            continue
        width = max(width, len(values))
        cells += len(values)
        if max(cells, width * (len(rows) + 1)) > 500000 or any(len(v) > 4096 for v in values):
            raise TableError("Слишком большая таблица или длинное поле. Оставьте только столбцы для анализа.")
        if line == header:
            names = tuple(values)
        else:
            rows.append((line, tuple(values)))
    if names is None:
        raise TableError("Строка заголовков не найдена. Укажите её исходный номер.")

    def padded(row):
        return row + ("",) * (width - len(row))

    return Table(padded(names), tuple((n, padded(row)) for n, row in rows), header, **options)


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
    if isinstance(value, int) and re.fullmatch(r"0{2,32}", cell.number_format or ""):
        return str(value).zfill(len(cell.number_format))
    return str(value)


def read_table(name, raw, *, header=1, sheet="", encoding="", separator=""):
    suffix = Path(name).suffix.lower()
    if not 1 <= header <= 10000 or not raw:
        raise TableError("Нужны непустой файл и номер строки заголовков от 1 до 10 000.")
    if suffix == ".csv":
        if encoding and encoding not in ENCODINGS or separator and separator not in SEPARATORS:
            raise TableError("Выберите кодировку и разделитель из списка.")
        if b"\x00" in raw:
            raise TableError("Сохраните CSV в UTF-8 или Windows-1251.")
        for codec in [encoding] if encoding else ENCODINGS:
            try:
                text = raw.decode(codec)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise TableError("Не удалось прочитать CSV. Укажите кодировку или сохраните файл в UTF-8.")
        if not separator:
            lines = text.splitlines()[header - 1 : header + 8]
            try:
                char = csv.Sniffer().sniff("\n".join(lines), delimiters=";,\t|").delimiter
            except csv.Error:
                char = max(";,\t|", key=lambda ch: sum(line.count(ch) for line in lines))
            separator = "tab" if char == "\t" else char
        return _make(_records(text, separator), header, encoding=codec, separator=separator)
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
            return _make(records, header, sheets=sheets, sheet=ws.title)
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
