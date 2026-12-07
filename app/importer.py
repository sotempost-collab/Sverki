import io
import re
import shutil
import subprocess
import tempfile
import zipfile
from collections import Counter
from contextlib import closing
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import median
from xml.etree import ElementTree as XML


DATE = re.compile(r"(?<!\d)(\d{4}-\d{2}-\d{2}|\d{1,2}[./-]\d{1,2}[./-]\d{2,4})(?!\d)")
AMOUNT = r"[+-]?(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[,.]\d{1,2})?"
AMOUNT_CELL = re.compile(rf"^(?:\(({AMOUNT})\)|({AMOUNT}))\s*(?:₽|руб\.?)?$", re.I)
DOC_NUMBER = re.compile(r"(?:№|номер\s*[:№]?|(?<!\w)N[оo]?(?:\s+|[:.]))\s*([0-9A-Za-zА-Яа-яЁё][\w./–-]*)", re.I)
PAREN_NUMBER = re.compile(r"\(\s*(?:№\s*)?([0-9A-Za-zА-Яа-яЁё][\w./–-]*)\s+от\s+(?=\d{1,4}[./-]\d{1,2})", re.I)
OPERATION = re.compile(r"реализац|приход|продаж|поступлен|накладн|плат[её]ж|сч[её]т|упд|оплата|операци|документ|акт\b|возврат|корректировк|отгрузк|списан", re.I)
TOTAL = re.compile(r"\b(?:итого|всего|оборот[ы]?|сальдо|задолженность)\b", re.I)
MAX_ROWS = 10000
MAX_PAGES = 100
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def cell_text(value):
    if isinstance(value, (date, datetime)):
        return value.strftime("%d.%m.%Y")
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def parse_amount(value):
    match = AMOUNT_CELL.fullmatch(value.strip())
    if not match:
        return ""
    try:
        amount = Decimal(re.sub(r"\s", "", match[1] or match[2]).replace(",", "."))
        if match[1]:
            amount = -abs(amount)
        if abs(amount) > Decimal("9999999999999.99"):
            return ""
        return f"{amount:.2f}"
    except InvalidOperation:
        return ""


def parse_date(value):
    match = DATE.search(value)
    if not match:
        return ""
    for form in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y"):
        try:
            return datetime.strptime(match[1] if form.startswith("%Y") else re.sub(r"[/\-]", ".", match[1]), form).strftime("%d.%m.%Y")
        except ValueError:
            continue
    return ""


def field_name(value):
    value = value.lower().strip(" .:")
    if re.fullmatch(r"(?:№|номер(?: (?:первичного |расчетного )?(?:документа|операции))?|№ (?:документа|операции)|док\.? №)", value):
        return "number"
    if value.startswith("дата") and len(value) < 40:
        return "date"
    if re.match(r"сумма\b|стоимость\b|сумма документа", value) and len(value) < 45:
        return "amount"
    if value in ("дебет", "долг организации"):
        return "дебет"
    if value in ("кредит", "долг контрагента"):
        return "кредит"
    if re.match(r"комментар|примечан", value) and len(value) < 35:
        return "comment"
    if re.match(r"(?:первичный |расчетный )?документ|наименование документа|содержание операции|операция", value) and len(value) < 35:
        return "document"
    return ""


def number_from(value):
    match = DOC_NUMBER.search(value) or PAREN_NUMBER.search(value)
    if match:
        return match[1].rstrip(".,")
    if re.fullmatch(r"[A-Za-zА-Яа-яЁё0-9._/\-–]+", value) and any(char.isdigit() for char in value):
        return value
    match = re.search(r"(?<![\w./-])([A-Za-zА-Яа-яЁё0-9][\w/-]*\d[\w/-]*|\d)\s+от\b", value, re.I)
    return match[1] if match and not DATE.fullmatch(match[1]) else ""


def parse_groups(groups):
    records, warnings = [], []
    for group, source_rows in groups:
        columns = {}
        for line, raw_cells in source_rows:
            cells = [cell_text(value) for value in raw_cells]
            merged = " ".join(cell for cell in cells if cell)
            if not merged:
                continue
            labels = [(index, field_name(cell)) for index, cell in enumerate(cells)]
            labels = [(index, kind) for index, kind in labels if kind]
            kinds = {kind for _, kind in labels}
            if (kinds & {"date", "number", "document"}) and (kinds & {"amount", "дебет", "кредит"}):
                columns = {}
                for index, kind in labels:
                    if kind in columns:
                        if kind != "comment":
                            warning = f"{group} — обнаружены повторяющиеся колонки. Использован первый блок таблицы."
                            if warning not in warnings:
                                warnings.append(warning)
                        break
                    columns[kind] = index
                continue
            if TOTAL.search(merged) and not DOC_NUMBER.search(merged):
                continue
            if columns:
                def value(kind):
                    index = columns.get(kind, len(cells))
                    return cells[index] if index < len(cells) else ""

                document = value("document")
                explicit_number = value("number")
                number = number_from(explicit_number) or explicit_number or number_from(document)
                day = parse_date(value("date") or document)
                debit, credit = parse_amount(value("дебет")), parse_amount(value("кредит"))
                active = [amount for amount in (debit, credit) if amount and Decimal(amount)]
                amount = parse_amount(value("amount")) or (active[0] if len(active) == 1 else "")
                if not amount and any(amt == "0.00" for amt in (debit, credit)) and not active:
                    amount = "0.00"
                comment = value("comment")
                if len(active) == 2 and not value("amount"):
                    comment = "Заполнены дебет и кредит. Уточните сумму. " + comment
                if not ((number or day) and (value("amount") or debit or credit or day or OPERATION.search(document))):
                    continue
            else:
                number, day, comment = number_from(merged), parse_date(merged), ""
                if not number and (day or OPERATION.search(merged)):
                    after_date = [cell for cell in cells if not DATE.search(cell)]
                    number = next((found for cell in after_date if (found := number_from(cell))), "")
                if not (number and (day or OPERATION.search(merged))):
                    continue
                amounts = [parsed for cell in cells if cell != number and (parsed := parse_amount(cell))]
                if not amounts:
                    tail = DATE.sub(" ", DOC_NUMBER.sub(" ", PAREN_NUMBER.sub(" ", merged)))
                    amounts = [parse_amount(match[0]) for match in re.finditer(rf"(?<![\w./-]){AMOUNT}(?![\w./-])", tail)
                               if match[0] != number and ("," in match[0] or "." in match[0])]
                amounts = [value for value in amounts if value]
                nonzero = [value for value in amounts if Decimal(value)]
                if amounts and len(nonzero) <= 1:
                    amounts = [nonzero[0]] if nonzero else ["0.00"]
                amount = amounts[0] if len(amounts) == 1 else ""
                if len(amounts) > 1:
                    comment = "Найдено несколько сумм. Уточните сумму."
            records.append({
                "number": number[:150], "date": day, "amount": amount,
                "comment": comment.strip()[:500], "source": f"{group}, строка {line}",
            })
            if len(records) > MAX_ROWS:
                raise ValueError(f"В одном акте поддерживается до {MAX_ROWS} операций.")
    if not records:
        warnings.append("Операции не распознаны. Добавьте строки вручную или загрузите акт с заголовками колонок.")
    elif any(not row["number"] or not row["amount"] for row in records):
        warnings.append("У некоторых строк отсутствует номер или сумма. Проверьте поля перед сверкой.")
    return records, warnings


def check_zip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sum(item.file_size for item in archive.infolist()) > 120 * 1024 * 1024:
            raise ValueError("Распакованный документ слишком большой.")


def xlsx_groups(data):
    from openpyxl import load_workbook

    check_zip(data)
    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    try:
        for sheet in workbook:
            if sheet.sheet_state == "visible":
                if (sheet.max_row or 0) > 50000 or (sheet.max_column or 0) > 200:
                    raise ValueError(f"Таблица «{sheet.title}» слишком велика для импорта.")
                yield sheet.title, enumerate(sheet.iter_rows(values_only=True), 1)
    finally:
        workbook.close()


def docx_groups(data):
    check_zip(data)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        raw_xml = archive.read("word/document.xml")
    if b"<!DOCTYPE" in raw_xml.upper():
        raise ValueError("Документ Word содержит неподдерживаемые XML-объявления.")
    body = XML.fromstring(raw_xml).find(WORD + "body")

    def content(node):
        return " ".join("".join(text.text or "" for text in para.iter(WORD + "t")) for para in node.iter(WORD + "p"))

    paragraphs = []
    for index, node in enumerate(body, 1):
        if node.tag == WORD + "tbl":
            yield f"Таблица {index}", enumerate(
                ([content(cell) for cell in row.findall(WORD + "tc")] for row in node.findall(WORD + "tr")), 1
            )
        elif node.tag == WORD + "p":
            paragraphs.append((index, [content(node)]))
    if paragraphs:
        yield "Текст Word", paragraphs


def group_pdf_lines(items):
    if not items:
        return [], 0
    height = median(item[3] for item in items)
    lines = []
    for item in sorted(items, key=lambda item: (item[0], item[1])):
        if not lines or item[0] - lines[-1][0][0] > max(2, height * .47):
            lines.append([item])
        else:
            lines[-1].append(item)
    return lines, height


def pdf_cells(line, height):
    cells, right = [], None
    for _, left, end, size, word in sorted(line, key=lambda item: item[1]):
        gap = left - right if right is not None else None
        if gap is None or gap > max(9, height * 1.15):
            cells.append((left, word))
        else:
            start, value = cells[-1]
            space = " " if gap > max(1.2, size * .29) and not value.endswith(" ") else ""
            cells[-1] = (start, value + space + word)
        right = max(right or end, end)
    return [(left, value.strip()) for left, value in cells if value.strip()]


def put_in_rows(items):
    lines, height = group_pdf_lines(items)
    positioned = [pdf_cells(line, height) for line in lines]
    split = None
    for index, row in enumerate(positioned):
        labels = [field_name(value) for _, value in row]
        dates = [left for (left, _), field in zip(row, labels) if field == "date"]
        if len(dates) < 2 or sum(field in ("document", "number") for field in labels) < 2:
            continue
        starts = [later[0][0] for later in positioned[index + 1:index + 20]
                  if later and DATE.match(later[0][1])]
        first_date_start = median(starts) if starts else dates[0]
        split = dates[1] + first_date_start - dates[0] - max(1, height * .16)
        break
    if split is not None:
        # Split the glyphs before merging cells, so a credit amount next to the
        # other block's date stays in the first block.
        first = [pdf_cells((item for item in line if item[1] < split), height) for line in lines]
        second = [pdf_cells((item for item in line if item[1] >= split), height) for line in lines]
        return tuple([[value for _, value in row] for row in block] for block in (first, second))
    return ([[value for _, value in row] for row in positioned],)


def pdf_text_items(page):
    with closing(page.get_textpage()) as text:
        items = []
        if text.count_chars() > 90000:
            raise ValueError("В PDF слишком много текста на одной странице.")
        for index in range(text.count_chars()):
            char = text.get_text_range(index, 1)
            if not char or char in ("\r", "\n"):
                continue
            left, bottom, right, top = text.get_charbox(index, loose=True)
            if top > bottom and right > left:
                items.append((-bottom, left, right, top - bottom, char))
        return items


def ocr_items(page, executable):
    with tempfile.TemporaryDirectory() as temp:
        image_path = Path(temp) / "page.png"
        size = max(page.get_size())
        with closing(page.render(scale=min(3, 2800 / max(size, 1)))) as image:
            image.to_pil().save(image_path)
        recognized = subprocess.run(
            [executable, str(image_path), "stdout", "-l", "rus+eng", "--psm", "6", "tsv"],
            capture_output=True, check=True, timeout=30,
        )
    items = []
    for line in recognized.stdout.decode("utf-8").splitlines()[1:]:
        fields = line.split("\t", 11)
        if len(fields) == 12 and fields[0] == "5" and fields[11].strip():
            left, top, width, height = (int(value) for value in fields[6:10])
            items.append((top, left, left + width, height, fields[11]))
    return items


def pdf_groups(data, warnings):
    import pypdfium2 as pdf

    executable = shutil.which("tesseract")
    with pdf.PdfDocument(data) as document:
        if len(document) > MAX_PAGES:
            raise ValueError(f"PDF должен содержать максимум {MAX_PAGES} страниц.")
        for index, page in enumerate(document, 1):
            with closing(page):
                items = pdf_text_items(page)
                if len(items) < 20:
                    try:
                        items = ocr_items(page, executable) if executable else []
                    except (OSError, subprocess.SubprocessError):
                        items = []
                    if items:
                        warnings.append(f"Страница {index} обработана OCR. Проверьте номера, даты и суммы.")
                    else:
                        warnings.append(f"Страница {index} не содержит читаемого текста. Загрузите текстовый PDF или внесите строки вручную.")
                source = f"Страница {index}"
                first, *other_blocks = put_in_rows(items)
                if other_blocks:
                    second = other_blocks[0]
                    first_records, _ = parse_groups([(source, enumerate(first, 1))])
                    second_records, _ = parse_groups([(source, enumerate(second, 1))])
                    if second_records and not first_records:
                        first = second
                    elif second_records:
                        first_totals = Counter((row["number"].casefold(), row["amount"]) for row in first_records)
                        second_totals = Counter((row["number"].casefold(), row["amount"]) for row in second_records)
                        if first_totals != second_totals:
                            warnings.append(f"{source} — два блока операций различаются. Импортирован левый блок. "
                                            "Проверьте его по оригиналу.")
                yield source, enumerate(first, 1)


def read_act(name, data):
    extension = Path(name).suffix.lower()
    warnings = []
    if extension == ".xlsx":
        groups = xlsx_groups(data)
    elif extension == ".docx":
        groups = docx_groups(data)
    elif extension == ".pdf":
        groups = pdf_groups(data, warnings)
    else:
        raise ValueError("Поддерживаются PDF, Excel (.xlsx) и Word (.docx). Для .xls и .doc сохраните файл в современном формате.")
    rows, findings = parse_groups(groups)
    return {"rows": rows, "warnings": warnings + findings}
