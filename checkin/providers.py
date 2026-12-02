from time import monotonic, sleep
from urllib.parse import urlsplit

import requests


class ConfigurationError(RuntimeError):
    pass


class ProviderError(RuntimeError):
    pass


class AzureRead:
    def __init__(self, endpoint, key):
        self.endpoint = endpoint
        self.key = key

    def extract(self, image):
        if not self.endpoint or not self.key:
            raise ConfigurationError("Configura las credenciales de Azure Vision.")
        if urlsplit(self.endpoint).scheme != "https":
            raise ConfigurationError("El endpoint de Azure Vision debe usar HTTPS.")

        base = self.endpoint.rstrip("/") + "/vision/v3.2/read"
        headers = {"Ocp-Apim-Subscription-Key": self.key}
        try:
            operation = requests.post(
                base + "/analyze", params={"language": "es"}, data=image,
                headers={**headers, "Content-Type": "application/octet-stream"},
                timeout=15, allow_redirects=False,
            )
            operation.raise_for_status()
            operation_id = urlsplit(operation.headers["Operation-Location"]).path.split("/")[-1]
            if not operation_id or not operation_id.replace("-", "").isalnum():
                raise ValueError("Identificador de operación inválido")
            deadline = monotonic() + 45
            while monotonic() < deadline:
                response = requests.get(
                    f"{base}/analyzeResults/{operation_id}", headers=headers,
                    timeout=10, allow_redirects=False,
                )
                response.raise_for_status()
                result = response.json()
                if result["status"] == "succeeded":
                    return " ".join(
                        line["text"]
                        for page in result["analyzeResult"]["readResults"]
                        for line in page["lines"]
                    )
                if result["status"] not in {"notStarted", "running"}:
                    break
                sleep(1)
        except (requests.RequestException, KeyError, ValueError, TypeError):
            raise ProviderError("No se pudo extraer el texto con Azure Vision.") from None
        raise ProviderError("Azure Vision no completó la lectura de la imagen.")


class OpenAIResponses:
    def __init__(self, key, model):
        self.key = key
        self.model = model

    def __call__(self, instructions, content):
        if not self.key:
            raise ConfigurationError("Configura la clave de OpenAI.")
        try:
            response = requests.post(
                "https://api.openai.com/v1/responses",
                headers={"Authorization": f"Bearer {self.key}"},
                json={
                    "model": self.model, "instructions": instructions,
                    "input": content, "store": False,
                },
                timeout=45,
            )
            response.raise_for_status()
            result = response.json()
            output = "\n".join(
                part["text"]
                for item in result.get("output", [])
                if item.get("type") == "message"
                for part in item["content"]
                if part.get("type") == "output_text"
            ).strip()
            if result["status"] == "completed" and output:
                return output
        except (requests.RequestException, KeyError, ValueError, TypeError):
            pass
        raise ProviderError("No se pudo completar la evaluación con OpenAI.")
