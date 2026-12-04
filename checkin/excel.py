from datetime import datetime
from io import BytesIO
from textwrap import wrap

from xlsxwriter import Workbook

from .evaluation import question_points, verdict_label


ANSWER_COLUMNS = (
    ("N.º", 8, "0"),
    ("Pregunta", 32, None),
    ("Respuesta del estudiante", 34, None),
    ("Respuesta de referencia (IA)", 35, None),
    ("Resultado", 21, None),
    ("Explicación", 43, None),
    ("Fecha local", 20, "dd/mm/yyyy hh:mm"),
    ("ID de evaluación", 35, None),
    ("Modo", 12, None),
    ("Calificación", 15, "0.00"),
    ("Nota máxima", 16, "0"),
    ("Puntos", 10, "0.0"),
)
REPORT_COLUMNS = (
    ("ID de evaluación", 35, None),
    ("Fecha local", 20, "dd/mm/yyyy hh:mm"),
    ("Modo", 12, None),
    ("Parte", 10, "0"),
    ("Informe original", 88, None),
)
EXCEL_CELL_LIMIT = 32_767


def _date(timestamp):
    if not timestamp:
        return None
    try:
        return datetime.fromisoformat(timestamp).replace(tzinfo=None)
    except ValueError:
        return timestamp


def _write_sheet(workbook, name, title, columns, rows):
    sheet = workbook.add_worksheet(name)
    sheet.hide_gridlines(2)
    sheet.set_landscape()
    sheet.set_paper(1)
    sheet.set_margins(0.25, 0.25, 0.25, 0.25)
    sheet.fit_to_pages(1, 0)
    sheet.set_column(0, 0, 2)
    sheet.freeze_panes(5, 0)
    sheet.repeat_rows(0, 4)

    font = {"font_name": "Helvetica Neue", "font_size": 10, "valign": "vcenter"}
    heading = workbook.add_format({
        **font, "bold": True, "font_size": 14, "font_color": "#173A32",
        "bottom": 1, "bottom_color": "#BDD7CD",
    })
    header = workbook.add_format({
        **font, "bold": True, "align": "center", "text_wrap": True,
        "bg_color": "#235146", "font_color": "#FFFFFF",
    })
    body = workbook.add_format({**font, "align": "left", "text_wrap": True, "font_color": "#172A24"})

    sheet.set_row(1, 22)
    sheet.write_string(1, 1, title, heading)
    for column in range(2, len(columns) + 1):
        sheet.write_blank(1, column, None, heading)
    sheet.write_string(2, 1, name, body)
    sheet.set_row(4, 30)

    for column, (_, width, number_format) in enumerate(columns, 1):
        cell_format = workbook.add_format({**font, "num_format": number_format}) if number_format else body
        sheet.set_column(column, column, width, cell_format)

    for row_number, values in enumerate(rows, 5):
        lines = 1
        for column, (value, (_, width, _)) in enumerate(zip(values, columns), 1):
            if isinstance(value, str):
                # Keep OCR and AI text literal, including formula- and URL-like content.
                sheet.write_string(row_number, column, value, body)
                lines = max(lines, sum(
                    max(1, len(wrap(line, width - 3))) for line in value.split("\n")
                ))
            else:
                sheet.write(row_number, column, value)
        sheet.set_row(row_number, min(lines * 14, 400))

    if rows:
        sheet.add_table(4, 1, 4 + len(rows), len(columns), {
            "style": "Table Style Light 9",
            "columns": [{"header": label, "header_format": header} for label, _, _ in columns],
        })
    else:
        sheet.write_row(4, 1, [label for label, _, _ in columns], header)
        sheet.write_string(5, 1, "No hay respuestas disponibles.", body)


def build_workbook(entries):
    answers = []
    raw_reports = []
    for entry in entries:
        timestamp = _date(entry["timestamp"])
        mode = "Demo" if entry["demo"] else "Real"
        grade = entry["grade"] or {}
        questions = entry["questions"]
        preserve_original = not questions
        for question in questions:
            correct, manual_points = question["correct"], question.get("manual_points")
            result = verdict_label(correct, manual_points)
            if manual_points is not None:
                result = f"{result} (manual)"
            question_text, submitted, reference, explanation = (
                question["question"],
                question["submitted"],
                question["reference"],
                question["explanation"],
            )
            if question.get("sources"):
                reference = "\n".join([reference, *question["sources"]])
            preserve_original = preserve_original or any(
                len(value) > EXCEL_CELL_LIMIT
                for value in (question_text, submitted, reference, explanation)
            )
            answers.append((
                int(question["number"]),
                question_text,
                submitted,
                reference,
                result,
                explanation,
                timestamp,
                str(entry["id"]),
                mode,
                grade.get("value"),
                grade.get("maximum"),
                question_points(correct, manual_points),
            ))
        if preserve_original:
            text = entry["text"]
            # Keep even long reports recoverable within Excel's per-cell limit.
            for part, offset in enumerate(range(0, max(1, len(text)), 1600), 1):
                raw_reports.append((str(entry["id"]), timestamp, mode, part, text[offset:offset + 1600]))

    output = BytesIO()
    with Workbook(output, {"in_memory": True}) as workbook:
        _write_sheet(workbook, "Respuestas", "Respuestas de CheckIN", ANSWER_COLUMNS, answers)
        if raw_reports:
            _write_sheet(workbook, "Informes originales", "Informes de CheckIN", REPORT_COLUMNS, raw_reports)
    output.seek(0)
    return output
