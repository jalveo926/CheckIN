import os
from pathlib import Path

from flask import Flask, jsonify

from .history import History
from .providers import AzureRead, OpenAIResponses
from .routes import bp

ROOT = Path(__file__).resolve().parent.parent


def create_app(config=None):
    app = Flask(
        __name__, template_folder=ROOT / "templates", static_folder=ROOT / "static"
    )
    app.config.from_mapping(
        MAX_CONTENT_LENGTH=10 * 1024 * 1024,
        HISTORY_DIR=ROOT / "historial",
        DEMO_MODE=os.getenv("CHECKIN_DEMO") == "1",
        AZURE_VISION_ENDPOINT=os.getenv("AZURE_VISION_ENDPOINT"),
        AZURE_VISION_KEY=os.getenv("AZURE_VISION_KEY"),
        OPENAI_API_KEY=os.getenv("OPENAI_API_KEY"),
        OPENAI_MODEL=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
    )
    if config:
        app.config.update(config)
    if app.config["DEMO_MODE"] and (not config or "HISTORY_DIR" not in config):
        app.config["HISTORY_DIR"] = ROOT / "instance" / "demo"
    app.extensions["history"] = History(app.config["HISTORY_DIR"])
    app.extensions["ocr"] = AzureRead(
        app.config["AZURE_VISION_ENDPOINT"], app.config["AZURE_VISION_KEY"]
    )
    app.extensions["generator"] = OpenAIResponses(
        app.config["OPENAI_API_KEY"], app.config["OPENAI_MODEL"]
    )
    app.register_blueprint(bp)
    app.register_error_handler(
        413, lambda _: (jsonify(error="El archivo supera el límite de 10 MB."), 413)
    )
    return app
