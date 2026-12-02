import re

DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})[ \t]*\n")
GRADE = re.compile(r"^Calificaci[oó]n[ \t]*:[ \t]*(\d+(?:[.,]\d+)?)[ \t]*/[ \t]*(\d+)\s*\Z", re.I | re.M)
QUESTION = re.compile(r"^Pregunta[ \t]+(\d+)[ \t]*:[ \t]*", re.I | re.M)
ANSWERS = re.compile(
    r"^Respuesta extra[ií]da[ \t]+(\d+)[ \t]*:[ \t]*(.*?)"
    r"^Respuesta generada por la IA[ \t]*:[ \t]*(.*)",
    re.I | re.M | re.S,
)
VERDICT = re.compile(r"^\s*\n(Incorrecta|Correcta)\b[ \t]*[.!:;,]?[ \t]*", re.I | re.M)
SEPARATOR = re.compile(r"(?:^|\n)={5,}[ \t]*\s*\Z")
DEMO_INTRO = "Demostración con una respuesta de ejemplo"


def read_legacy_report(text):
    body = text.strip()
    date = DATE.match(body)
    timestamp = None
    if date:
        timestamp = f"{date[1]}T{date[2]}"
        body = body[date.end():]

    grade = None
    score = GRADE.search(body)
    if score:
        value, maximum = float(score[1].replace(",", ".")), int(score[2])
        if 0 <= value <= maximum and maximum > 0:
            grade = {"value": value, "maximum": maximum}
            body = body[:score.start()].rstrip()

    markers = list(QUESTION.finditer(body))
    chapters = []
    for index, marker in enumerate(markers):
        end = markers[index + 1].start() if index + 1 < len(markers) else len(body)
        block = SEPARATOR.sub("", body[marker.end():end])
        answers = ANSWERS.search(block)
        if not answers or answers[1] != marker[1]:
            chapters = []
            break
        question = block[:answers.start()].strip()
        verdict = VERDICT.search(answers[3])
        if not question or not verdict:
            chapters = []
            break
        chapters.append({
            "number": int(marker[1]),
            "question": question,
            "submitted": answers[2].strip(),
            "reference": answers[3][:verdict.start()].strip(),
            "correct": verdict[1].lower() == "correcta",
            "explanation": answers[3][verdict.end():].strip(),
        })

    return {
        "text": text,
        "timestamp": timestamp,
        "intro": body[:markers[0].start()].strip() if markers else "",
        "grade": grade,
        "questions": chapters,
        "demo": body.startswith(DEMO_INTRO),
        "processing_seconds": None,
    }
