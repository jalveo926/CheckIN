import json
import re
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from .legacy import read_legacy_report

IMAGE_ID = re.compile(r"(?:\d+|[a-f0-9]{32})")


class History:
    def __init__(self, directory):
        self.directory = Path(directory)

    def save(self, image, evaluation, *, demo, processing_seconds):
        self.directory.mkdir(parents=True, exist_ok=True)
        identifier = uuid4().hex
        image_path = self.directory / f"imageresult{identifier}.jpg"
        report_path = self.directory / f"historial_{identifier}.json"
        timestamp = datetime.now().isoformat(timespec="seconds")
        grade = evaluation.grade
        report = {
            "text": f"{timestamp.replace('T', ' ')}\n{evaluation.report}\n",
            "timestamp": timestamp,
            "intro": evaluation.intro,
            "grade": {"value": grade, "maximum": 5} if grade is not None else None,
            "questions": [asdict(question) for question in evaluation.questions],
            "demo": demo,
            "processing_seconds": processing_seconds,
        }
        temporary = None
        try:
            image_path.write_bytes(image)
            with NamedTemporaryFile(dir=self.directory, delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(json.dumps(report, ensure_ascii=False).encode("utf-8"))
            temporary.replace(report_path)
        except OSError:
            image_path.unlink(missing_ok=True)
            raise
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
        return identifier

    def entries(self):
        reports = {
            path.stem.removeprefix("historial_"): path
            for extension in ("txt", "json")
            for path in self.directory.glob(f"historial_*.{extension}")
            if IMAGE_ID.fullmatch(path.stem.removeprefix("historial_"))
        }
        for identifier, path in sorted(
            reports.items(), key=lambda entry: entry[1].stat().st_mtime, reverse=True
        ):
            text = path.read_text(encoding="utf-8-sig")
            report = json.loads(text) if path.suffix == ".json" else read_legacy_report(text)
            yield {**report, "id": identifier}

    def image(self, identifier):
        if not IMAGE_ID.fullmatch(identifier):
            return None
        for extension in ("jpg", "jpeg"):
            path = self.directory / f"imageresult{identifier}.{extension}"
            if path.is_file():
                return path.resolve()
        return None
