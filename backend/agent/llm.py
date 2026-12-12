"""Astrazione sul provider LLM: Anthropic, OpenAI oppure Ollama (locale).

- `complete(system, messages, provider=None)`              → testo
- `complete_json(system, messages, schema, provider=None)` → dict conforme allo schema JSON

Il provider attivo è quello scelto nell'app (tabella app_settings), altrimenti LLM_PROVIDER dal .env.
"""
from __future__ import annotations

import json
import logging
import os

import httpx

from backend.config import get_settings

log = logging.getLogger(__name__)

PROVIDERS = ("anthropic", "openai", "ollama")
LABELS = {"anthropic": "Anthropic", "openai": "OpenAI", "ollama": "Ollama", "none": "Disattivato"}


class LLMError(Exception):
    """Errore mostrabile all'utente."""


_anthropic_client = None
_openai_client = None


# ---------------- Selezione provider ----------------
def active_provider() -> str:
    from backend.services.settings import ACTIVE_PROVIDER, get_setting

    chosen = get_setting(ACTIVE_PROVIDER)
    p = (chosen or get_settings().llm_provider).lower().strip()
    return p if p in (*PROVIDERS, "none") else "none"


# compatibilità con il codice esistente
provider = active_provider


def is_enabled(p: str | None = None) -> bool:
    return (p or active_provider()) in PROVIDERS


def model_for(p: str) -> str | None:
    s = get_settings()
    return {"anthropic": s.llm_model, "openai": s.openai_model, "ollama": s.ollama_model}.get(p)


def is_configured(p: str) -> bool:
    """Credenziali presenti? (Anthropic può usare anche il profilo di `ant auth login`, non verificabile qui.)"""
    s = get_settings()
    if p == "anthropic":
        return True
    if p == "openai":
        return bool(s.openai_api_key or os.environ.get("OPENAI_API_KEY"))
    if p == "ollama":
        return True
    return False


def describe() -> dict:
    p = active_provider()
    return {
        "provider": p,
        "label": LABELS.get(p, p),
        "model": model_for(p),
        "enabled": is_enabled(p),
        "available": [
            {"key": k, "label": LABELS[k], "model": model_for(k), "configured": is_configured(k)} for k in PROVIDERS
        ],
    }


def _normalize(messages: list[dict]) -> list[dict]:
    """Garantisce alternanza user/assistant iniziando da user (unisce messaggi consecutivi)."""
    out: list[dict] = []
    for m in messages:
        if not m.get("content"):
            continue
        if out and out[-1]["role"] == m["role"]:
            out[-1] = {"role": m["role"], "content": out[-1]["content"] + "\n\n" + m["content"]}
        else:
            out.append({"role": m["role"], "content": m["content"]})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


async def complete(system: str, messages: list[dict], max_tokens: int = 16000, provider: str | None = None) -> str:
    return await _call(provider or active_provider(), system, _normalize(messages), None, max_tokens)


async def complete_json(
    system: str, messages: list[dict], schema: dict, max_tokens: int = 16000, provider: str | None = None
) -> dict:
    text = await _call(provider or active_provider(), system, _normalize(messages), schema, max_tokens)
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        log.error("Risposta JSON non valida: %s", text[:500])
        raise LLMError("Il modello ha restituito un JSON non valido, riprova.") from e


async def _call(p: str, system: str, messages: list[dict], schema: dict | None, max_tokens: int) -> str:
    if p == "anthropic":
        return await _anthropic(system, messages, schema, max_tokens)
    if p == "openai":
        return await _openai(system, messages, schema, max_tokens)
    if p == "ollama":
        return await _ollama(system, messages, schema)
    raise LLMError("AI Coach disattivato: scegli un provider (Anthropic, OpenAI o Ollama) nelle impostazioni.")


# ---------------- Anthropic ----------------
async def _anthropic(system: str, messages: list[dict], schema: dict | None, max_tokens: int) -> str:
    import anthropic

    global _anthropic_client
    s = get_settings()
    try:
        if _anthropic_client is None:
            # Credenziali: ANTHROPIC_API_KEY dal .env, oppure il profilo di `ant auth login`.
            _anthropic_client = anthropic.AsyncAnthropic(timeout=300)
        output_config: dict = {"effort": s.llm_effort}
        if schema:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        resp = await _anthropic_client.beta.messages.create(
            model=s.llm_model,
            max_tokens=max_tokens,
            system=system,
            messages=messages,
            output_config=output_config,
            # Se il modello declina per i classificatori di sicurezza, il server riprova su un modello di fallback.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError as e:
        raise LLMError("Credenziali Anthropic non valide o mancanti (ANTHROPIC_API_KEY o `ant auth login`).") from e
    except anthropic.PermissionDeniedError as e:
        raise LLMError(f"Permesso negato dall'API Anthropic: {e.message}") from e
    except anthropic.NotFoundError as e:
        raise LLMError(f"Modello '{s.llm_model}' non trovato.") from e
    except anthropic.RateLimitError as e:
        raise LLMError("Limite di richieste Anthropic raggiunto, riprova tra poco.") from e
    except anthropic.BadRequestError as e:
        raise LLMError(f"Richiesta non valida (Anthropic): {e.message}") from e
    except anthropic.APIStatusError as e:
        raise LLMError(f"Errore API Anthropic ({e.status_code}): {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise LLMError("Impossibile contattare l'API Anthropic: controlla la connessione.") from e
    except TypeError as e:  # nessuna credenziale configurata
        raise LLMError("Credenziali Anthropic mancanti: imposta ANTHROPIC_API_KEY nel file .env "
                       "oppure esegui `ant auth login`.") from e

    if resp.stop_reason == "refusal":
        raise LLMError("Il modello ha declinato la richiesta. Prova a riformularla.")
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    if resp.stop_reason == "max_tokens" and schema:
        raise LLMError("Risposta troppo lunga e troncata: prova a chiedere un periodo più breve.")
    if not text:
        raise LLMError("Risposta vuota dal modello.")
    return text


# ---------------- OpenAI (Responses API) ----------------
async def _openai(system: str, messages: list[dict], schema: dict | None, max_tokens: int) -> str:
    import openai

    global _openai_client
    s = get_settings()
    key = s.openai_api_key or os.environ.get("OPENAI_API_KEY")
    if not key:
        raise LLMError("OPENAI_API_KEY mancante nel file .env.")
    try:
        if _openai_client is None:
            _openai_client = openai.AsyncOpenAI(api_key=key, timeout=300)
        kwargs: dict = {
            "model": s.openai_model,
            "instructions": system,
            "input": messages,
            "max_output_tokens": max_tokens,
            "store": False,
        }
        if s.openai_reasoning_effort:
            kwargs["reasoning"] = {"effort": s.openai_reasoning_effort}
        if schema:
            kwargs["text"] = {"format": {"type": "json_schema", "name": "risposta", "schema": schema, "strict": True}}
        resp = await _openai_client.responses.create(**kwargs)
    except openai.AuthenticationError as e:
        raise LLMError("Chiave OpenAI non valida (OPENAI_API_KEY).") from e
    except openai.PermissionDeniedError as e:
        raise LLMError(f"Permesso negato dall'API OpenAI: {e.message}") from e
    except openai.NotFoundError as e:
        raise LLMError(f"Modello OpenAI '{s.openai_model}' non trovato.") from e
    except openai.RateLimitError as e:
        raise LLMError("Limite di richieste o credito OpenAI esaurito, riprova più tardi.") from e
    except openai.BadRequestError as e:
        raise LLMError(f"Richiesta non valida (OpenAI): {e.message}") from e
    except openai.APIStatusError as e:
        raise LLMError(f"Errore API OpenAI ({e.status_code}): {e.message}") from e
    except openai.APIConnectionError as e:
        raise LLMError("Impossibile contattare l'API OpenAI: controlla la connessione.") from e

    if resp.status == "incomplete":
        reason = getattr(resp.incomplete_details, "reason", None)
        if reason == "max_output_tokens" and schema:
            raise LLMError("Risposta OpenAI troncata: prova a chiedere un periodo più breve.")
        if reason == "content_filter":
            raise LLMError("OpenAI ha bloccato la risposta (filtro contenuti). Prova a riformulare.")
    for item in resp.output or []:
        for part in getattr(item, "content", None) or []:
            if getattr(part, "type", "") == "refusal":
                raise LLMError("Il modello OpenAI ha declinato la richiesta. Prova a riformularla.")
    text = (resp.output_text or "").strip()
    if not text:
        raise LLMError("Risposta vuota da OpenAI.")
    return text


# ---------------- Ollama ----------------
async def _ollama(system: str, messages: list[dict], schema: dict | None) -> str:
    s = get_settings()
    payload: dict = {
        "model": s.ollama_model,
        "messages": [{"role": "system", "content": system}, *messages],
        "stream": False,
    }
    if schema:
        payload["format"] = schema
    try:
        async with httpx.AsyncClient(timeout=600) as client:
            r = await client.post(f"{s.ollama_base_url.rstrip('/')}/api/chat", json=payload)
            r.raise_for_status()
            return r.json()["message"]["content"].strip()
    except httpx.ConnectError as e:
        raise LLMError(f"Ollama non raggiungibile su {s.ollama_base_url}. È avviato (`ollama serve`)?") from e
    except httpx.HTTPStatusError as e:
        raise LLMError(f"Errore Ollama ({e.response.status_code}): {e.response.text[:200]}") from e
