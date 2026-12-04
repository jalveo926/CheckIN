import json
from io import BytesIO
from pathlib import Path
from shutil import rmtree
from unittest import TestCase, main
from unittest.mock import Mock, patch
from uuid import uuid4
from zipfile import ZipFile

from PIL import Image
from requests import Response, Timeout

from checkin import create_app


def upload():
    stream = BytesIO()
    Image.new("RGB", (32, 32), "white").save(stream, "PNG")
    stream.seek(0)
    return {"image": (stream, "cuestionario.png")}


def openai_response(data, *, status=200):
    response = Response()
    response.status_code = status
    response._content = json.dumps(data, ensure_ascii=False).encode("utf-8")
    response.encoding = "utf-8"
    return response


def model_output(content, *, annotations=()):
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False)
    return openai_response({"status": "completed", "output": [
        {"type": "message", "content": [
            {"type": "output_text", "text": content, "annotations": annotations},
        ]},
    ]})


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
        self.assertEqual(result.json["id"], entries[0]["id"])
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
            {"questions": [
                {"question": "¿Pregunta A?", "submitted": "Primera frase.\nSegunda frase.", "lookup": ""},
                {"question": "¿Pregunta B?", "submitted": "", "lookup": ""},
            ]},
            {"questions": [
                {"number": 2, "reference": "Referencia B", "correct": True, "explanation": "La respuesta es suficiente.",
                 "source_urls": []},
                {"number": 1, "reference": "Primera frase. Segunda frase.", "correct": False,
                 "explanation": "La respuesta no coincide con la referencia.", "source_urls": []},
            ]},
        ])
        client = app.test_client()
        with patch("checkin.routes.perf_counter", side_effect=[10.0, 25.5]):
            result = client.post("/api/send-img", data=upload())
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["grade"], 3)
        self.assertIn("Primera frase.\nSegunda frase.", result.json["message"])
        self.assertIn("Sin respuesta", result.json["message"])
        report = client.get("/api/get-historial-files").json["files"][0]
        self.assertEqual(report["processing_seconds"], 15.5)
        self.assertEqual([question["correct"] for question in report["questions"]], [True, False])
        self.assertEqual(report["questions"][0]["explanation"], "La respuesta coincide con la referencia.")
        self.assertEqual(app.extensions["generator"].call_count, 2)
        app.extensions["generator"].search.assert_not_called()

    def test_current_question_uses_cited_evidence_and_keeps_student_answer_out_of_search(self):
        app = self.app()
        app.extensions["ocr"] = Mock()
        app.extensions["ocr"].extract.return_value = "Cuestionario"
        app.extensions["generator"].key = "clave-de-prueba"
        source = "https://www.un.org/development/desa/pd/content/policy-brief153"
        extraction = model_output({"questions": [
            {"question": "¿Cuál es el país más poblado a agosto de 2023?",
             "submitted": "China tiene la mayor densidad poblacional", "lookup": "país más poblado agosto 2023 ONU"},
        ]})
        grading = model_output({"questions": [
            {"number": 1, "reference": "India, según estimaciones de la ONU.", "correct": False,
             "explanation": "La pregunta pide la población total.", "source_urls": [source]},
        ]})
        research = model_output("1. India superó a China en abril de 2023.", annotations=[
            {"type": "url_citation", "url": source},
        ])
        client = app.test_client()
        with patch("checkin.providers.requests.post", side_effect=[extraction, research, grading]) as post:
            result = client.post("/api/send-img", data=upload())
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["grade"], 1)
        extraction_request, search_request, grading_request = [call.kwargs["json"] for call in post.call_args_list]
        self.assertTrue(extraction_request["text"]["format"]["strict"])
        self.assertEqual(search_request["tools"], [{"type": "web_search"}])
        self.assertNotIn("densidad", search_request["input"])
        self.assertIn("agosto 2023", search_request["input"])
        self.assertIn(source, grading_request["input"])
        report = client.get("/api/get-historial-files").json["files"][0]
        self.assertEqual(report["questions"][0]["sources"], [source])
        self.assertIn("India", report["questions"][0]["reference"])

    def test_unverified_answer_is_saved_for_review_without_a_grade(self):
        app = self.app()
        app.extensions["ocr"] = Mock()
        app.extensions["ocr"].extract.return_value = "Cuestionario"
        app.extensions["generator"] = Mock(side_effect=[
            {"questions": [
                {"question": "¿Cuál es el metal más caro por onza?", "submitted": "Oro", "lookup": "precio metales"},
            ]},
            {"questions": [
                {"number": 1, "reference": "Rodio", "correct": False, "explanation": "Es otro metal.",
                 "source_urls": ["https://example.com/fuente-sin-verificar"]},
            ]},
        ])
        app.extensions["generator"].search.return_value = "Sin datos del mercado", ()
        client = app.test_client()
        result = client.post("/api/send-img", data=upload())
        self.assertEqual(result.status_code, 200)
        self.assertIsNone(result.json["grade"])
        report = client.get("/api/get-historial-files").json["files"][0]
        self.assertIsNone(report["questions"][0]["correct"])
        self.assertNotIn("Rodio", report["text"])
        with ZipFile(BytesIO(client.get("/api/history/export.xlsx").data)) as export:
            self.assertIn("Por revisar", export.read("xl/sharedStrings.xml").decode("utf-8"))

    def test_missing_verdict_does_not_save_an_incomplete_grade(self):
        app = self.app()
        app.extensions["ocr"] = Mock()
        app.extensions["ocr"].extract.return_value = "Cuestionario"
        app.extensions["generator"] = Mock(side_effect=[
            {"questions": [{"question": "¿Cuál es el océano más pequeño?", "submitted": "Ártico", "lookup": ""}]},
            {"questions": []},
        ])
        result = app.test_client().post("/api/send-img", data=upload())
        self.assertEqual(result.status_code, 502)
        self.assertIn("incompleta", result.json["error"])
        self.assertFalse(list(self.history.iterdir()))

    def test_openai_failure_message_describes_the_new_upload(self):
        app = self.app()
        app.extensions["ocr"] = Mock()
        app.extensions["ocr"].extract.return_value = "Cuestionario"
        app.extensions["generator"].key = "clave-de-prueba"
        (self.history / "historial_17.txt").write_text("Informe anterior", encoding="utf-8")
        client = app.test_client()

        response = openai_response({"error": {"code": "insufficient_quota"}}, status=429)
        with patch("checkin.providers.requests.post", return_value=response) as post:
            result = client.post("/api/send-img", data=upload())
        self.assertEqual(result.status_code, 503)
        self.assertIn("cuota", result.json["error"])
        post.assert_called_once()

        with patch("checkin.providers.requests.post", side_effect=Timeout):
            result = client.post("/api/send-img", data=upload())
        self.assertEqual(result.status_code, 502)
        self.assertIn("tardó demasiado", result.json["error"])
        entries = client.get("/api/get-historial-files").json["files"]
        self.assertEqual([item["id"] for item in entries], ["17"])

    def test_transient_openai_error_retries_and_saves_one_evaluation(self):
        app = self.app()
        app.extensions["ocr"] = Mock()
        app.extensions["ocr"].extract.return_value = "Cuestionario"
        app.extensions["generator"].key = "clave-de-prueba"
        replies = [
            openai_response({}, status=503),
            model_output({"questions": [
                {"question": "¿Cuál es el océano más pequeño?", "submitted": "Océano Ártico.", "lookup": ""},
            ]}),
            model_output({"questions": [
                {"number": 1, "reference": "Océano Ártico", "correct": False,
                 "explanation": "El océano más pequeño es el Ártico.", "source_urls": []},
            ]}),
        ]
        client = app.test_client()
        with patch("checkin.providers.requests.post", side_effect=replies) as post, patch("checkin.providers.sleep"):
            result = client.post("/api/send-img", data=upload())
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["grade"], 5)
        self.assertEqual(post.call_count, 3)
        entries = client.get("/api/get-historial-files").json["files"]
        self.assertEqual([entry["id"] for entry in entries], [result.json["id"]])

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
