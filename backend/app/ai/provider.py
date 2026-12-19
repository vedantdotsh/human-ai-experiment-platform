import logging
import os

import httpx

log = logging.getLogger("ai.provider")

# Every provider here speaks the same chat-completions format.
# name: (label, endpoint, environment variable that may hold its key)
PROVIDERS = {
    "mistral": ("Mistral", "https://api.mistral.ai/v1/chat/completions", "MISTRAL_API_KEY"),
    "openai": ("OpenAI", "https://api.openai.com/v1/chat/completions", "OPENAI_API_KEY"),
    "anthropic": ("Anthropic (Claude)", "https://api.anthropic.com/v1/chat/completions",
                  "ANTHROPIC_API_KEY"),
    "gemini": ("Google Gemini",
               "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
               "GEMINI_API_KEY"),
    "openrouter": ("OpenRouter", "https://openrouter.ai/api/v1/chat/completions",
                   "OPENROUTER_API_KEY"),
}
MAX_CUSTOM_MODELS = 30


class ProviderError(Exception):
    """A call that failed for any reason. Never carries the key or the response body."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class ChatProvider:
    """One model at one provider. The key and model stay on the backend."""

    def __init__(self, api_key: str, model: str, url: str = PROVIDERS["mistral"][1]) -> None:
        self._key = api_key
        self._url = url
        self.model = model
        self._client = httpx.AsyncClient()

    async def complete(
        self, system: str, user: str, *, max_tokens: int, temperature: float, timeout: float
    ) -> str:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if self._url == PROVIDERS["openrouter"][1]:
            # Some models there always think first, and thinking counts against the token
            # limit. Keep it minimal and leave room, or a short limit returns no text at all.
            body["reasoning"] = {"effort": "minimal"}
            body["max_tokens"] = max(max_tokens, 1024)
        try:
            response = await self._client.post(
                self._url,
                headers={"Authorization": f"Bearer {self._key}"},
                json=body,
                timeout=timeout,
            )
        except httpx.TimeoutException:
            raise ProviderError("timeout") from None
        except httpx.HTTPError as exc:
            raise ProviderError(f"network:{type(exc).__name__}") from None
        if response.status_code != 200:
            raise ProviderError(f"http_{response.status_code}")
        try:
            text = response.json()["choices"][0]["message"]["content"]
            if not isinstance(text, str):
                raise TypeError
            return text
        except (KeyError, IndexError, TypeError, ValueError):
            raise ProviderError("bad_response") from None

    async def close(self) -> None:
        await self._client.aclose()


MistralProvider = ChatProvider


def check_key(key) -> str:
    """A key as pasted into the admin settings, or "" to remove the saved one."""
    if not isinstance(key, str):
        raise ValueError("The key must be text.")
    key = key.strip()
    if key and (len(key) < 8 or len(key) > 400 or not key.isascii() or not key.isprintable()
                or " " in key):
        raise ValueError("That does not look like an API key.")
    return key


def check_model(entry) -> dict:
    if not isinstance(entry, dict):
        raise ValueError("A model needs a name and a provider.")
    model, provider = entry.get("id"), entry.get("provider")
    label = entry.get("label") or model
    if provider not in PROVIDERS:
        raise ValueError(f"The provider must be one of {', '.join(PROVIDERS)}.")
    for value in (model, label):
        if (not isinstance(value, str) or not value.strip() or len(value) > 100
                or not value.isprintable()):
            raise ValueError("A model name is 1 to 100 printable characters.")
    if model.strip() == "scripted" or " " in model.strip():
        raise ValueError("That model name cannot be used.")
    return {"id": model.strip(), "label": label.strip(), "provider": provider}


class ModelCatalog:
    """The models an admin may pick, and the keys that make them usable.

    Models come from config.yml plus any added in the admin settings. A key comes from the
    admin settings, else from the provider's environment variable. Keys never leave here.
    """

    def __init__(self, models, default: str = "") -> None:
        self._base = {m["id"]: m for m in models}
        self._extra: dict[str, dict] = {}
        self._base_default = default
        self._default = ""
        self._saved_keys: dict[str, str] = {}
        self._open: dict[str, ChatProvider] = {}
        self._stale: list[ChatProvider] = []

    # ---- what the admin saved -------------------------------------------------------

    def load(self, state) -> None:
        """Take the saved admin settings. Anything malformed is skipped, never fatal."""
        state = state if isinstance(state, dict) else {}
        keys = state.get("keys") if isinstance(state.get("keys"), dict) else {}
        self._saved_keys = {p: k for p, k in keys.items()
                            if p in PROVIDERS and isinstance(k, str) and k}
        self._extra = {}
        for entry in state.get("models") if isinstance(state.get("models"), list) else []:
            try:
                model = check_model(entry)
            except ValueError:
                continue
            if model["id"] not in self._base:
                self._extra[model["id"]] = model
        default = state.get("default_model")
        self._default = default if isinstance(default, str) and self.known(default) else ""

    def state(self) -> dict:
        return {"keys": dict(self._saved_keys), "models": list(self._extra.values()),
                "default_model": self._default}

    def set_key(self, provider: str, key: str) -> None:
        if provider not in PROVIDERS:
            raise ValueError("Unknown provider.")
        key = check_key(key)
        if key:
            self._saved_keys[provider] = key
        else:
            self._saved_keys.pop(provider, None)
        for model in [m for m, entry in self._models.items() if entry["provider"] == provider]:
            if model in self._open:
                self._stale.append(self._open.pop(model))  # closed at shutdown; may be in use

    def add_model(self, entry) -> None:
        model = check_model(entry)
        if model["id"] in self._base or model["id"] in self._extra:
            raise ValueError("That model is already in the list.")
        if len(self._extra) >= MAX_CUSTOM_MODELS:
            raise ValueError("Remove a model before adding another.")
        self._extra[model["id"]] = model

    def remove_model(self, model: str) -> None:
        if model not in self._extra:
            raise ValueError("Only models added here can be removed.")
        del self._extra[model]
        if model in self._open:
            self._stale.append(self._open.pop(model))
        if self._default == model:
            self._default = ""

    def set_default(self, model: str) -> None:
        if model and not self.known(model):
            raise ValueError("That model is not in the list.")
        self._default = model

    # ---- reading --------------------------------------------------------------------

    @property
    def _models(self) -> dict[str, dict]:
        return self._base | self._extra

    @property
    def default(self) -> str:
        return self._default or self._base_default

    def known(self, model: str) -> bool:
        return model in self._models

    def _key_for(self, provider: str) -> str:
        return self._saved_keys.get(provider) or os.environ.get(PROVIDERS[provider][2], "").strip()

    def get(self, model: str) -> ChatProvider | None:
        entry = self._models.get(model)
        if entry is None:
            return None
        if model not in self._open:
            key = self._key_for(entry["provider"])
            if not key:
                return None
            self._open[model] = ChatProvider(key, model, PROVIDERS[entry["provider"]][1])
        return self._open[model]

    def listing(self) -> list[dict]:
        return [{"id": m["id"], "label": m["label"], "provider": m["provider"],
                 "available": bool(self._key_for(m["provider"])), "custom": m["id"] in self._extra}
                for m in self._models.values()]

    def providers(self) -> list[dict]:
        rows = []
        for name, (label, _, _) in PROVIDERS.items():
            saved, key = name in self._saved_keys, self._key_for(name)
            rows.append({"id": name, "label": label, "key_set": bool(key),
                         "source": "saved" if saved else "server" if key else None,
                         # Enough to recognise which key it is, never enough to use it.
                         "hint": "…" + key[-4:] if len(key) >= 20 else ""})
        return rows

    async def close(self) -> None:
        for provider in [*self._open.values(), *self._stale]:
            await provider.close()
