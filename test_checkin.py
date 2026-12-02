from io import BytesIO
from pathlib import Path
from shutil import rmtree
from unittest import TestCase, main
from unittest.mock import Mock, patch
from uuid import uuid4
from zipfile import ZipFile

from PIL import Image

from checkin import create_app


def upload():
    stream = BytesIO()
    Image.new("RGB", (32, 32), "white").save(stream, "PNG")
    stream.seek(0)
    return {"image": (stream, "cuestionario.png")}


class CheckINTest(TestCase):
    def setUp(self):
        self.history = Path(__file__).resolve().parent / "instance" / ("test-" + uuid4().hex)
        self.history.mkdir(parents=True)
        self.addCleanup(rmtree, self.history)

    def app(self, demo=False):
        return create_app({
            "TESTING": True, "HISTORY_DIR": self.history, "DEMO_MODE": demo,
            "AZURE_VISION_KEY": None, "OPENAI_API_KEY": None,
        })

    def test_demo_upload_and_history(self):
        client = self.app(demo=True).test_client()
        self.assertIn("Modo demostración", client.get("/").get_data(as_text=True))
        result = client.post("/api/send-img", data=upload())
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["grade"], 5)
        entries = client.get("/api/get-historial-and-image-files").json["files"]
        self.assertEqual(len(entries), 1)
        self.assertTrue(entries[0]["demo"])
        self.assertIsNone(entries[0]["processing_seconds"])
        self.assertEqual(entries[0]["questions"][0]["submitted"], "Un día tiene 24 horas.")
        with client.get(entries[0]["image_url"]) as image:
            self.assertEqual(image.mimetype, "image/jpeg")

    def test_real_pipeline_preserves_full_answers_and_grade(self):
        app = self.app()
        app.extensions["ocr"] = Mock()
        app.extensions["ocr"].extract.return_value = "Texto del cuestionario"
        app.extensions["generator"] = Mock(side_effect=[
            "Texto corregido", "¿Pregunta A? Primera frase. Segunda frase. ¿Pregunta B?",
            "Referencia A", "Correcta. La respuesta es suficiente.", "Referencia B",
        ])
        client = app.test_client()
        with patch("checkin.routes.perf_counter", side_effect=[10.0, 25.5]):
            result = client.post("/api/send-img", data=upload())
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["grade"], 3)
        self.assertIn("Primera frase. Segunda frase.", result.json["message"])
        self.assertIn("Sin respuesta", result.json["message"])
        report = client.get("/api/get-historial-files").json["files"][0]
        self.assertEqual(report["processing_seconds"], 15.5)
        self.assertEqual([question["correct"] for question in report["questions"]], [True, False])

    def test_legacy_reports_match_images_by_identifier(self):
        (self.history / "imageresult20.jpg").write_bytes(b"image-20")
        (self.history / "imageresult17.jpg").write_bytes(b"image-17")
        (self.history / "historial_17.txt").write_text("informe-17", encoding="utf-8")
        (self.history / "historial_19.txt").write_text("informe-19", encoding="utf-8")
        client = self.app().test_client()
        entries = {
            entry["text"]: entry["image_url"]
            for entry in client.get("/api/get-historial-files").json["files"]
        }
        self.assertIsNone(entries["informe-19"])
        with client.get(entries["informe-17"]) as image:
            self.assertEqual(image.data, b"image-17")
        self.assertEqual(client.get("/api/history/images/inexistente").status_code, 404)

    def test_download_excel_with_demo_answers_and_unstructured_report(self):
        (self.history / "historial_17.txt").write_text("Informe original", encoding="utf-8")
        client = self.app(demo=True).test_client()
        client.post("/api/send-img", data=upload())
        with client.get("/api/history/export.xlsx") as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn("checkin-respuestas.xlsx", response.headers["Content-Disposition"])
            with ZipFile(BytesIO(response.data)) as export:
                workbook = export.read("xl/workbook.xml").decode("utf-8")
                strings = export.read("xl/sharedStrings.xml").decode("utf-8")
                self.assertIn('name="Respuestas"', workbook)
                self.assertIn('name="Informes originales"', workbook)
                self.assertIn("Un día tiene 24 horas.", strings)
                self.assertIn("Informe original", strings)

    def test_invalid_image_and_missing_credentials_leave_history_empty(self):
        client = self.app().test_client()
        self.assertEqual(client.post("/api/send-img").status_code, 400)
        self.assertEqual(
            client.post("/api/send-img", data={"image": (BytesIO(b"texto"), "a.jpg")}).status_code,
            400,
        )
        self.assertEqual(client.post("/api/send-img", data=upload()).status_code, 503)
        self.assertFalse(list(self.history.iterdir()))


if __name__ == "__main__":
    main()
