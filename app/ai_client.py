"""Azure OpenAI client using Microsoft Entra ID (managed identity) instead of an API key.

Settings (App Service > Environment variables):
  AI_MODE=azure                      turn the AI step on (anything else = formula only)
  AZURE_OPENAI_ENDPOINT              https://<resource>.openai.azure.com
  AZURE_OPENAI_DEPLOYMENT            the deployment name you chose, e.g. restock-mini
  AZURE_OPENAI_API_VERSION           optional, defaults below. If your model returns
                                     "unsupported api-version", set a newer one from the
                                     Azure OpenAI REST API reference.
"""
import json
import os
import urllib.request
from pathlib import Path

from forecast import ai_items_from_text

PROMPT = Path(__file__).with_name("prompt.txt").read_text()
DEFAULT_API_VERSION = "2024-10-21"
TOKEN_SCOPE = "https://cognitiveservices.azure.com/.default"


def enabled() -> bool:
    return os.environ.get("AI_MODE", "off").lower() == "azure"


def _token() -> str:
    from azure.identity import DefaultAzureCredential

    return DefaultAzureCredential().get_token(TOKEN_SCOPE).token


def recommend(payload: dict) -> list:
    endpoint = os.environ["AZURE_OPENAI_ENDPOINT"].rstrip("/")
    deployment = os.environ["AZURE_OPENAI_DEPLOYMENT"]
    api_version = os.environ.get("AZURE_OPENAI_API_VERSION", DEFAULT_API_VERSION)
    url = f"{endpoint}/openai/deployments/{deployment}/chat/completions?api-version={api_version}"
    body = {
        "messages": [
            {"role": "system", "content": PROMPT.replace("{date}", payload["today"])},
            {"role": "user", "content": json.dumps(payload, separators=(",", ":"))},
        ],
        "response_format": {"type": "json_object"},
        # No temperature setting: some newer models only accept the default.
        "max_completion_tokens": 8000,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {_token()}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        reply = json.loads(resp.read())
    return ai_items_from_text(reply["choices"][0]["message"]["content"])
