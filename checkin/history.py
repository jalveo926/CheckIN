import json
import re
from dataclasses import asdict
from datetime import datetime
from os import utime
from os.path import samestat
from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISDIR, S_ISREG
from tempfile import NamedTemporaryFile
from threading import Lock
from uuid import uuid4

from .evaluation import Evaluation, QuestionResult
from .legacy import read_legacy_report

IMAGE_ID = re.compile(r"(?:\d+|[a-f0-9]{32})")
REPORT_FILE = re.compile(rf"historial_({IMAGE_ID.pattern})\.(?:txt|json)")
IMAGE_FILE = re.compile(rf"imageresult{IMAGE_ID.pattern}\.(?:jpg|jpeg)")


class AlreadyEvaluated(ValueError):
    pass


def _report_text(evaluation, timestamp, grade):
    prefix = f"{timestamp.replace('T', ' ')}\n" if timestamp else ""
    return f"{prefix}{evaluation.format_report(grade)}\n"


def _evaluation_fields(evaluation, timestamp):
    grade = {"value": evaluation.grade, "maximum": 5}
    return {
        "grade": grade,
        "text": _report_text(evaluation, timestamp, grade),
    }


def _saved_evaluation(report):
    return Evaluation(
        tuple(QuestionResult(**question) for question in report["questions"]),
        intro=report.get("intro", ""),
    )


def _refresh_evaluation(report):
    report.update(_evaluation_fields(_saved_evaluation(report), report.get("timestamp")))


def _read_report(path):
    text = path.read_text(encoding="utf-8-sig")
    return json.loads(text) if path.suffix == ".json" else read_legacy_report(text)


def _is_reparse_point(metadata):
    return bool(getattr(metadata, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)


def _file_metadata(path):
    metadata = path.lstat()
    return metadata if S_ISREG(metadata.st_mode) and not _is_reparse_point(metadata) else None


def _deletion_directory(path):
    metadata = path.lstat()
    if not S_ISDIR(metadata.st_mode) or _is_reparse_point(metadata):
        raise OSError("El directorio del historial debe ser una carpeta real.")
    directory = path.resolve(strict=True)
    if not samestat(metadata, directory.stat()):
        raise OSError("Cambió la ubicación del directorio del historial.")
    return directory


def _remove_history_file(path):
    try:
        if _file_metadata(path) is None:
            return False
        path.unlink()
    except FileNotFoundError:
        return False
    return True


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
        self._lock = Lock()

    def save(self, image, evaluation, *, demo, processing_seconds):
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
        with self._lock:
            self.directory.mkdir(parents=True, exist_ok=True)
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
        with self._lock:
            try:
                metadata = _file_metadata(path)
                if metadata is None:
                    return None
                report = _read_report(path)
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

    def _stored_question(self, identifier, number):
        if not IMAGE_ID.fullmatch(identifier):
            return None
        # Prefer the JSON report, including any overlay created for a legacy text report.
        for extension in ("json", "txt"):
            path = self.directory / f"historial_{identifier}.{extension}"
            try:
                metadata = _file_metadata(path)
                if metadata is None:
                    return None
                report = _read_report(path)
            except FileNotFoundError:
                continue
            question = next((item for item in report["questions"] if item["number"] == number), None)
            if question is not None:
                return path, metadata, report, question
            return None
        return None

    def question_for_reference(self, identifier, number):
        with self._lock:
            stored = self._stored_question(identifier, number)
            if stored is None:
                return None
            _, _, report, question = stored
            return {"question": question["question"], "timestamp": report["timestamp"], "demo": report["demo"]}

    def update_reference(self, identifier, number, reference, sources):
        with self._lock:
            # Reload after generation so an intervening manual review stays in the record.
            stored = self._stored_question(identifier, number)
            if stored is None:
                return None
            path, metadata, report, question = stored
            question.update(reference=reference, sources=list(sources), reference_regenerated=True)
            if path.suffix == ".txt":
                report["legacy"] = True
            report["text"] = _report_text(_saved_evaluation(report), report.get("timestamp"), report["grade"])
            _write_report(
                path.with_suffix(".json"), report, original_times=(metadata.st_atime_ns, metadata.st_mtime_ns),
            )
            return {"id": identifier, "question": question}

    def _listed_reports(self):
        reports = {}
        for extension in ("txt", "json"):
            for path in self.directory.glob(f"historial_*.{extension}"):
                match = REPORT_FILE.fullmatch(path.name)
                if match is None:
                    continue
                try:
                    metadata = _file_metadata(path)
                except FileNotFoundError:
                    continue
                if metadata is not None:
                    reports[match[1]] = (path, metadata.st_mtime_ns)
        snapshot = []
        for identifier, (path, modified) in reports.items():
            try:
                report = _read_report(path)
            except FileNotFoundError:
                continue
            if (
                path.suffix == ".json" and not report.get("legacy")
                and report["grade"] is None and report["questions"]
            ):
                _refresh_evaluation(report)
            snapshot.append((modified, identifier, {**report, "id": identifier}))
        return [report for _, _, report in sorted(snapshot, reverse=True)]

    def entries(self):
        with self._lock:
            snapshot = self._listed_reports()
        yield from snapshot

    def delete(self, identifier):
        if not IMAGE_ID.fullmatch(identifier):
            return None
        with self._lock:
            try:
                directory = _deletion_directory(self.directory)
            except FileNotFoundError:
                return None

            reports = []
            for extension in ("txt", "json"):
                path = directory / f"historial_{identifier}.{extension}"
                try:
                    if _file_metadata(path) is not None:
                        reports.append(path)
                except FileNotFoundError:
                    continue
            if not reports:
                return None

            # Keep the report available for retry if an image cannot be removed.
            images = [directory / f"imageresult{identifier}.{extension}" for extension in ("jpg", "jpeg")]
            deleted = 0
            for path in (*images, *reports):
                deleted += _remove_history_file(path)
            return deleted

    def clear(self):
        deleted = failed = 0
        with self._lock:
            try:
                paths = list(_deletion_directory(self.directory).iterdir())
            except FileNotFoundError:
                return deleted, failed
            for path in paths:
                if not (REPORT_FILE.fullmatch(path.name) or IMAGE_FILE.fullmatch(path.name)):
                    continue
                try:
                    deleted += _remove_history_file(path)
                except OSError:
                    failed += 1
        return deleted, failed

    def image(self, identifier):
        if not IMAGE_ID.fullmatch(identifier):
            return None
        for extension in ("jpg", "jpeg"):
            path = self.directory / f"imageresult{identifier}.{extension}"
            try:
                if _file_metadata(path) is not None:
                    return path.absolute()
            except FileNotFoundError:
                continue
        return None
