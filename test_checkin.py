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
from checkin.evaluation import Evaluation, QuestionResult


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

    def test_missing_sources_do_not_override_verdicts_or_concrete_references(self):
        app = self.app()
        app.extensions["ocr"] = Mock()
        app.extensions["ocr"].extract.return_value = "Cuestionario"
        app.extensions["generator"] = Mock(side_effect=[
            {"questions": [
                {"question": "¿Cuál es el océano más pequeño?", "submitted": "Es el Océano Ártico.", "lookup": "océano más pequeño"},
                {"question": "¿Quién escribió El principito?", "submitted": "Un autor francés", "lookup": ""},
                {"question": "¿Cuál es el metal más caro por onza?", "submitted": "Oro", "lookup": "precio metales"},
            ]},
            {"questions": [
                {"number": 1, "reference": "Océano Ártico", "correct": True,
                 "explanation": "La respuesta identifica el océano Ártico.", "source_urls": []},
                {"number": 2, "reference": "Antoine de Saint-Exupéry", "correct": False,
                 "explanation": "La respuesta no identifica al autor por nombre.", "source_urls": []},
                {"number": 3, "reference": "Rodio (entre metales preciosos comercializados)", "correct": None,
                 "explanation": "El resultado depende del mercado y la fecha de cotización.",
                 "source_urls": ["https://example.com/fuente-sin-verificar"]},
            ]},
        ])
        app.extensions["generator"].search.return_value = "Sin datos del mercado", ()
        client = app.test_client()
        result = client.post("/api/send-img", data=upload())
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["grade"], 3)
        self.assertEqual(result.json["pending_count"], 1)
        self.assertIn("0.5 puntos provisionales", result.json["message"])
        report = client.get("/api/get-historial-files").json["files"][0]
        self.assertEqual([item["correct"] for item in report["questions"]], [True, False, None])
        self.assertEqual(report["questions"][2]["reference"], "Rodio (entre metales preciosos comercializados)")
        self.assertEqual(report["questions"][2]["sources"], [])
        with ZipFile(BytesIO(client.get("/api/history/export.xlsx").data)) as export:
            self.assertIn("Por revisar", export.read("xl/sharedStrings.xml").decode("utf-8"))

        endpoint = f"/api/history/{report['id']}/questions"
        self.assertEqual(client.patch(f"{endpoint}/1", json={"points": 1}).status_code, 409)
        self.assertEqual(client.patch(f"{endpoint}/4", json={"points": 0}).status_code, 404)
        for invalid in (True, "0.5", -1, 0.75, None):
            with self.subTest(invalid=invalid):
                self.assertEqual(client.patch(f"{endpoint}/3", json={"points": invalid}).status_code, 400)
        partial = client.patch(f"{endpoint}/3", json={"points": 0.5})
        self.assertEqual(partial.status_code, 200)
        self.assertEqual(partial.json["question"]["manual_points"], 0.5)
        self.assertEqual(partial.json["grade"], {"value": 3, "maximum": 5})
        graded = client.patch(f"{endpoint}/3", json={"points": 1})
        self.assertEqual(graded.status_code, 200)
        self.assertEqual(graded.json["grade"]["value"], 3.67)
        reloaded = self.app().test_client().get("/api/get-historial-files").json["files"][0]
        self.assertEqual(reloaded["questions"][2]["manual_points"], 1)
        self.assertIsNone(reloaded["questions"][2]["correct"])
        self.assertEqual(reloaded["grade"], graded.json["grade"])
        self.assertIn("revisión manual", reloaded["text"])
        self.assertNotIn("provisional", reloaded["text"])

    def test_placeholder_reference_is_retried_only_for_the_affected_question(self):
        app = self.app()
        app.extensions["ocr"] = Mock()
        app.extensions["ocr"].extract.return_value = "Cuestionario"
        generator = Mock(side_effect=[
            {"questions": [
                {"question": "¿Quién pintó la Mona Lisa?", "submitted": "Leonardo", "lookup": ""},
                {"question": "¿Quién escribió El principito?", "submitted": "Un autor francés", "lookup": ""},
            ]},
            {"questions": [
                {"number": 1, "reference": "Leonardo da Vinci", "correct": True,
                 "explanation": "Identifica al pintor.", "source_urls": []},
                {"number": 2, "reference": "Pendiente de verificación.", "correct": None,
                 "explanation": "No se encontró una fuente.", "source_urls": []},
            ]},
            {"questions": [
                {"number": 2, "reference": "Antoine de Saint-Exupéry", "correct": False,
                 "explanation": "La respuesta no identifica al autor por nombre.", "source_urls": []},
            ]},
        ])
        app.extensions["generator"] = generator
        client = app.test_client()
        result = client.post("/api/send-img", data=upload())
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["pending_count"], 0)
        self.assertEqual(result.json["grade"], 3)
        retry = json.loads(generator.call_args.args[1])["preguntas"]
        self.assertEqual([item["number"] for item in retry], [2])
        self.assertIn("Antoine de Saint-Exupéry", result.json["message"])
        self.assertNotIn("Pendiente de verificación", result.json["message"])

    def test_earlier_pending_report_gets_half_credit_and_is_editable(self):
        path = self.history / "historial_22.json"
        earlier = {
            "timestamp": "2026-12-03T08:00:00", "text": "Informe pendiente", "intro": "",
            "grade": None, "demo": False, "processing_seconds": 15,
            "questions": [{"number": 1, "question": "¿Cuál es el criterio?", "submitted": "A",
                           "reference": "Pendiente de verificación.", "correct": None,
                           "explanation": "Faltan datos.", "sources": []}],
        }
        path.write_text(json.dumps(earlier), encoding="utf-8")
        before = path.stat().st_mtime_ns
        client = self.app().test_client()
        report = client.get("/api/get-historial-files").json["files"][0]
        self.assertEqual(report["grade"]["value"], 3)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), earlier)
        result = client.patch("/api/history/22/questions/1", json={"points": 0})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["grade"]["value"], 1)
        self.assertEqual(path.stat().st_mtime_ns, before)

    def test_regenerating_one_saved_reference_preserves_the_manual_grade(self):
        app = self.app()
        history = app.extensions["history"]
        identifier = history.save(b"imagen guardada", Evaluation((
            QuestionResult(1, "¿Cuál es el país más poblado?", "Respuesta privada", "Pendiente de verificación.",
                           None, "La referencia original quedó por revisar."),
            QuestionResult(2, "¿Quién pintó la Mona Lisa?", "Leonardo", "Leonardo da Vinci", True, "Correcta."),
        )), demo=False, processing_seconds=12)
        client = app.test_client()
        endpoint = f"/api/history/{identifier}/questions/1"
        manual = client.patch(endpoint, json={"points": 0.5})
        self.assertEqual(manual.status_code, 200)
        before = next(history.entries())

        source = "https://www.un.org/development/desa/pd/content/policy-brief153"
        generator = Mock(side_effect=[
            {"reference": "India", "lookup": "país más poblado según la ONU", "source_urls": []},
            {"reference": "India", "lookup": "", "source_urls": [source, "https://example.com/otra"]},
        ])
        generator.search.return_value = "1. India encabeza la estimación de población total.", (source,)
        app.extensions["generator"] = generator
        app.extensions["ocr"] = Mock()

        result = client.post(f"{endpoint}/reference", json={})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["question"], {
            **before["questions"][0], "reference": "India", "sources": [source], "reference_regenerated": True,
        })
        app.extensions["ocr"].extract.assert_not_called()
        self.assertEqual(generator.call_count, 2)
        request_data = json.loads(generator.call_args_list[0].args[1])
        self.assertEqual(request_data, {
            "pregunta": "¿Cuál es el país más poblado?", "fecha_de_evaluación": before["timestamp"][:10],
        })
        self.assertNotIn("Respuesta privada", generator.search.call_args.args[0])

        after = next(history.entries())
        for key in ("grade", "timestamp", "processing_seconds"):
            self.assertEqual(after[key], before[key])
        self.assertEqual(after["questions"][1], before["questions"][1])
        self.assertIn("Parcial (0.5 puntos, revisión manual)", after["text"])
        self.assertEqual(history.image(identifier).read_bytes(), b"imagen guardada")

    def test_regenerating_a_legacy_reference_preserves_original_report_and_scale(self):
        original = (
            "2023-08-08 08:00:00\nPregunta 1: ¿Quién escribió El principito?\n"
            "Respuesta extraída 1: Un autor francés.\n"
            "Respuesta generada por la IA: Pendiente de verificación.\n\n"
            "Incorrecta. Faltó el nombre.\n\nCalificación: 7.5 / 10\n"
        )
        path = self.history / "historial_22.txt"
        path.write_text(original, encoding="utf-8")
        app = self.app()
        app.extensions["generator"] = Mock(return_value={
            "reference": "Antoine de Saint-Exupéry", "lookup": "", "source_urls": [],
        })
        client = app.test_client()
        endpoint = "/api/history/22/questions/1/reference"
        self.assertEqual(client.post(endpoint, json={}).status_code, 200)
        self.assertEqual(path.read_text(encoding="utf-8"), original)
        entries = client.get("/api/get-historial-files").json["files"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["grade"], {"value": 7.5, "maximum": 10})
        self.assertEqual(entries[0]["questions"][0]["reference"], "Antoine de Saint-Exupéry")
        self.assertIn("Calificación: 7.50 / 10", entries[0]["text"])
        self.assertFalse(entries[0]["questions"][0]["correct"])
        app.extensions["generator"].search.assert_not_called()

        app.extensions["generator"].return_value = {"reference": "Pendiente de verificación.", "lookup": "", "source_urls": []}
        self.assertEqual(client.post(endpoint, json={}).status_code, 502)
        self.assertEqual(client.get("/api/get-historial-files").json["files"], entries)

    def test_clearing_local_history_removes_app_reports_and_images_only(self):
        for filename in ("historial_17.txt", "historial_17.json", "imageresult17.jpeg", "imageresult20.jpg"):
            (self.history / filename).write_bytes(b"archivo de prueba")
        unrelated = self.history / "historial_notas.txt"
        unrelated.write_text("Notas locales", encoding="utf-8")
        folder = self.history / "historial_23.json"
        folder.mkdir()
        (folder / "nota.txt").write_text("Contenido ajeno al historial", encoding="utf-8")

        client = self.app().test_client()
        result = client.delete("/api/history")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["deleted"], 4)
        self.assertEqual(set(self.history.iterdir()), {unrelated, folder})
        self.assertEqual((folder / "nota.txt").read_text(encoding="utf-8"), "Contenido ajeno al historial")
        self.assertEqual(client.get("/api/get-historial-files").json["files"], [])
        self.assertEqual(client.get("/api/history/images/17").status_code, 404)
        self.assertEqual(client.delete("/api/history").json["deleted"], 0)

    def test_delete_one_report_removes_its_versions_and_images_only(self):
        target = {
            "timestamp": "2026-12-03T08:00:00", "text": "Informe actualizado", "intro": "",
            "grade": {"value": 3, "maximum": 5}, "questions": [], "demo": False, "processing_seconds": None,
        }
        (self.history / "historial_17.json").write_text(json.dumps(target), encoding="utf-8")
        (self.history / "historial_17.txt").write_text("Informe original", encoding="utf-8")
        for extension in ("jpg", "jpeg"):
            (self.history / f"imageresult17.{extension}").write_bytes(b"imagen elegida")
        (self.history / "historial_170.txt").write_text("Otro informe", encoding="utf-8")
        (self.history / "imageresult170.jpg").write_bytes(b"imagen de otro informe")
        (self.history / "imageresult24.jpg").write_bytes(b"imagen sin informe")
        (self.history / "foto-original.jpg").write_bytes(b"imagen ajena al historial")

        client = self.app().test_client()
        self.assertEqual(client.delete("/api/history/17.json").status_code, 404)
        self.assertEqual(client.delete("/api/history/24").status_code, 404)
        result = client.delete("/api/history/17")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["deleted"], 4)
        self.assertEqual({path.name for path in self.history.iterdir()}, {
            "historial_170.txt", "imageresult170.jpg", "imageresult24.jpg", "foto-original.jpg",
        })
        reports = client.get("/api/get-historial-files").json["files"]
        self.assertEqual([report["id"] for report in reports], ["170"])
        self.assertEqual(client.get("/api/history/images/17").status_code, 404)
        self.assertEqual(client.delete("/api/history/17").status_code, 404)
        with client.get(reports[0]["image_url"]) as image:
            self.assertEqual(image.data, b"imagen de otro informe")

    def test_delete_preserves_report_for_retry_if_its_image_is_locked(self):
        report = self.history / "historial_17.txt"
        report.write_text("Informe de prueba", encoding="utf-8")
        image = self.history / "imageresult17.jpg"
        image.write_bytes(b"imagen guardada")
        app = self.app()
        client = app.test_client()

        with patch.object(Path, "unlink", side_effect=PermissionError), self.assertLogs(app.logger, level="ERROR"):
            result = client.delete("/api/history/17")
        self.assertEqual(result.status_code, 500)
        self.assertTrue(report.is_file())
        self.assertTrue(image.is_file())
        self.assertEqual(client.delete("/api/history/17").json["deleted"], 2)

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
