from io import BytesIO
from time import perf_counter

from flask import Blueprint, abort, current_app, jsonify, render_template, request, send_file, url_for
from PIL import Image, ImageOps, UnidentifiedImageError

from .evaluation import Evaluation, InvalidVerdict, NoQuestions, QuestionResult, evaluate, regenerate_reference
from .history import AlreadyEvaluated
from .legacy import DEMO_INTRO
from .providers import ConfigurationError, ProviderError

bp = Blueprint("checkin", __name__)
DEMO = Evaluation(
    (QuestionResult(
        1,
        "¿Cuántas horas tiene un día?",
        "Un día tiene 24 horas.",
        "Un día tiene 24 horas.",
        True,
        "La respuesta indica la duración en horas.",
    ),),
    intro=DEMO_INTRO,
)


@bp.get("/")
def index():
    return render_template("index.html", demo_mode=current_app.config["DEMO_MODE"])


@bp.post("/api/send-img")
def submit_image():
    upload = request.files.get("image")
    if not upload:
        return jsonify(error="Selecciona o captura una imagen."), 400

    try:
        with Image.open(upload.stream) as source:
            if source.format not in {"JPEG", "PNG"} or source.width * source.height > 24_000_000:
                return jsonify(error="Usa una imagen JPG o PNG de hasta 24 megapíxeles."), 400
            output = BytesIO()
            ImageOps.exif_transpose(source).convert("RGB").save(output, "JPEG", quality=92)
            image = output.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError):
        return jsonify(error="No se pudo leer la imagen."), 400

    services = current_app.extensions
    demo = current_app.config["DEMO_MODE"]
    processing_seconds = None
    try:
        if demo:
            evaluation = DEMO
        else:
            started = perf_counter()
            evaluation = evaluate(services["ocr"].extract(image), services["generator"])
            processing_seconds = perf_counter() - started
    except NoQuestions as error:
        return jsonify(error=str(error)), 422
    except ConfigurationError as error:
        return jsonify(error=str(error)), 503
    except (InvalidVerdict, ProviderError) as error:
        return jsonify(error=str(error)), 502

    try:
        identifier = services["history"].save(
            image, evaluation, demo=demo, processing_seconds=processing_seconds,
        )
    except OSError:
        current_app.logger.exception("No se pudo escribir la evaluación en el historial")
        return jsonify(error="No se pudo guardar la evaluación en el historial."), 500
    return jsonify(
        id=identifier, message=evaluation.report, grade=evaluation.grade,
        pending_count=evaluation.pending_count,
    )


@bp.patch("/api/history/<identifier>/questions/<int:number>")
def review_question(identifier, number):
    data = request.get_json(silent=True)
    points = data.get("points") if isinstance(data, dict) else None
    if type(points) not in (int, float) or points not in (0, 0.5, 1):
        return jsonify(error="Selecciona un puntaje de 0, 0.5 o 1."), 400

    try:
        result = current_app.extensions["history"].review_question(identifier, number, points)
    except AlreadyEvaluated:
        return jsonify(error="Solo puedes editar preguntas que quedaron por revisar."), 409
    except OSError:
        current_app.logger.exception("No se pudo guardar la calificación manual")
        return jsonify(error="No se pudo guardar la calificación manual."), 500
    if result is None:
        return jsonify(error="No se encontró la pregunta en el historial."), 404
    return jsonify(result)


@bp.post("/api/history/<identifier>/questions/<int:number>/reference")
def refresh_question_reference(identifier, number):
    if not isinstance(request.get_json(silent=True), dict):
        return jsonify(error="La solicitud debe estar en formato JSON."), 400

    services = current_app.extensions
    history = services["history"]
    try:
        saved = history.question_for_reference(identifier, number)
        if saved is None:
            return jsonify(error="No se encontró la pregunta en el historial."), 404
        if current_app.config["DEMO_MODE"] or saved["demo"]:
            return jsonify(error="La regeneración está disponible en evaluaciones reales."), 409
        reference, sources = regenerate_reference(
            saved["question"], services["generator"], timestamp=saved["timestamp"],
        )
        result = history.update_reference(identifier, number, reference, sources)
    except ConfigurationError as error:
        return jsonify(error=str(error)), 503
    except (InvalidVerdict, ProviderError) as error:
        return jsonify(error=str(error)), 502
    except OSError:
        current_app.logger.exception("No se pudo actualizar la referencia guardada")
        return jsonify(error="No se pudo actualizar la referencia en el historial."), 500
    if result is None:
        return jsonify(error="El informe ya no está en el historial."), 404
    return jsonify(result)


@bp.delete("/api/history")
def clear_history():
    try:
        deleted, failed = current_app.extensions["history"].clear()
    except OSError:
        current_app.logger.exception("No se pudo acceder al directorio del historial")
        return jsonify(error="No se pudo limpiar el historial local."), 500
    if failed:
        return jsonify(deleted=deleted, error="Algunos archivos quedaron en el historial local. Vuelve a intentarlo."), 500
    return jsonify(deleted=deleted)


@bp.delete("/api/history/<identifier>")
def delete_report(identifier):
    try:
        deleted = current_app.extensions["history"].delete(identifier)
    except OSError:
        current_app.logger.exception("No se pudo eliminar el informe guardado")
        return jsonify(error="No se pudo eliminar por completo este informe. Vuelve a intentarlo."), 500
    if deleted is None:
        return jsonify(error="No se encontró el informe en el historial."), 404
    return jsonify(deleted=deleted)


@bp.get("/api/get-historial-files")
@bp.get("/api/get-historial-and-image-files")
def list_history():
    history = current_app.extensions["history"]
    return jsonify(files=[
        {
            **report,
            "image_url": url_for(".history_image", identifier=report["id"])
            if history.image(report["id"]) else None,
        }
        for report in history.entries()
    ])


@bp.get("/api/history/export.xlsx")
def export_history():
    from .excel import build_workbook

    response = send_file(
        build_workbook(current_app.extensions["history"].entries()),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name="checkin-respuestas.xlsx",
    )
    response.cache_control.no_store = True
    return response


@bp.get("/api/history/images/<identifier>")
def history_image(identifier):
    image = current_app.extensions["history"].image(identifier)
    if image is None:
        abort(404)
    try:
        return send_file(image, mimetype="image/jpeg")
    except FileNotFoundError:
        abort(404)
