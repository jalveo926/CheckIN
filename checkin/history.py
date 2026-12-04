import json
import re
from dataclasses import asdict
from datetime import datetime
from os import utime
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from uuid import uuid4

from .evaluation import Evaluation, QuestionResult
from .legacy import read_legacy_report

IMAGE_ID = re.compile(r"(?:\d+|[a-f0-9]{32})")


class AlreadyEvaluated(ValueError):
    pass


def _evaluation_fields(evaluation, timestamp):
    prefix = f"{timestamp.replace('T', ' ')}\n" if timestamp else ""
    return {
        "grade": {"value": evaluation.grade, "maximum": 5},
        "text": f"{prefix}{evaluation.report}\n",
    }


def _refresh_evaluation(report):
    evaluation = Evaluation(
        tuple(QuestionResult(**question) for question in report["questions"]),
        intro=report.get("intro", ""),
    )
    report.update(_evaluation_fields(evaluation, report.get("timestamp")))


def _write_report(path, report, *, original_times=None):
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(json.dumps(report, ensure_ascii=False).encode("utf-8"))
        if original_times is not None:
            utime(temporary, ns=original_times)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class History:
    def __init__(self, directory):
        self.directory = Path(directory)
        self._review_lock = Lock()

    def save(self, image, evaluation, *, demo, processing_seconds):
        self.directory.mkdir(parents=True, exist_ok=True)
        identifier = uuid4().hex
        image_path = self.directory / f"imageresult{identifier}.jpg"
        report_path = self.directory / f"historial_{identifier}.json"
        timestamp = datetime.now().isoformat(timespec="seconds")
        report = {
            **_evaluation_fields(evaluation, timestamp),
            "timestamp": timestamp,
            "intro": evaluation.intro,
            "questions": [asdict(question) for question in evaluation.questions],
            "demo": demo,
            "processing_seconds": processing_seconds,
        }
        try:
            image_path.write_bytes(image)
            _write_report(report_path, report)
        except OSError:
            image_path.unlink(missing_ok=True)
            raise
        return identifier

    def review_question(self, identifier, number, points):
        if not IMAGE_ID.fullmatch(identifier):
            return None
        path = self.directory / f"historial_{identifier}.json"
        with self._review_lock:
            try:
                metadata = path.stat()
                report = json.loads(path.read_text(encoding="utf-8-sig"))
            except FileNotFoundError:
                return None
            question = next((item for item in report["questions"] if item["number"] == number), None)
            if question is None:
                return None
            if question["correct"] is not None:
                raise AlreadyEvaluated

            question["manual_points"] = points
            _refresh_evaluation(report)
            # The history is ordered by the original report modification time.
            _write_report(path, report, original_times=(metadata.st_atime_ns, metadata.st_mtime_ns))
            return {"id": identifier, "question": question, "grade": report["grade"]}

    def entries(self):
        reports = {
            path.stem.removeprefix("historial_"): path
            for extension in ("txt", "json")
            for path in self.directory.glob(f"historial_*.{extension}")
            if IMAGE_ID.fullmatch(path.stem.removeprefix("historial_"))
        }
        for identifier, path in sorted(
            reports.items(), key=lambda entry: (entry[1].stat().st_mtime_ns, entry[0]), reverse=True
        ):
            with self._review_lock:
                text = path.read_text(encoding="utf-8-sig")
            report = json.loads(text) if path.suffix == ".json" else read_legacy_report(text)
            if path.suffix == ".json" and report["grade"] is None and report["questions"]:
                _refresh_evaluation(report)
            yield {**report, "id": identifier}

    def image(self, identifier):
        if not IMAGE_ID.fullmatch(identifier):
            return None
        for extension in ("jpg", "jpeg"):
            path = self.directory / f"imageresult{identifier}.{extension}"
            if path.is_file():
                return path.resolve()
        return None
