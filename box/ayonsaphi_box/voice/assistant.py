"""Voice assistant brain (French).

Truth rule: every answer about the connection is built from the box's measured
state, never invented. Simple questions and home-automation commands are
handled by local rules (works offline). Open questions can go to an
OpenAI-compatible LLM endpoint (Huawei Cloud MaaS, DeepSeek...), which only
receives the current state and is told to answer from it alone. If the LLM
is not configured or not reachable, the local answer is used.

Speech-to-text (Vosk / Whisper) and text-to-speech (Piper) run on the box and
are wired in `voice/audio.py`; only text reaches this module.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
import urllib.request
from datetime import datetime, timezone
from typing import Callable

log = logging.getLogger(__name__)

LINK_FR = {"fiber": "la fibre", "cellular": "la 4G", "offline": "aucune connexion"}

SYSTEM_PROMPT = (
    "Tu es l'assistant vocal de la box Internet AyonsaPhi. Tu réponds en français, "
    "en une ou deux phrases courtes, à voix haute. Règle de vérité : tu utilises "
    "UNIQUEMENT les faits de l'état JSON fourni. Si une information n'y est pas, "
    "tu dis que tu ne la connais pas. Tu n'inventes jamais de délai de réparation."
)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9 ]+", " ", text).strip()


def human_duration(seconds: float) -> str:
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds} secondes"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes > 1 else ''}"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} heure{'s' if hours > 1 else ''}" + (f" {minutes}" if minutes else "")


def since(iso: str | None, now: datetime | None = None) -> str | None:
    if not iso:
        return None
    now = now or datetime.now(timezone.utc)
    try:
        return human_duration((now - datetime.fromisoformat(iso)).total_seconds())
    except ValueError:
        return None


class Assistant:
    def __init__(
        self,
        get_state: Callable[[], dict],
        domotics=None,
        llm_base_url: str = "",
        llm_api_key: str = "",
        llm_model: str = "deepseek-v3",
        llm_timeout_s: float = 8,
    ):
        self.get_state = get_state
        self.domotics = domotics
        self.llm_base_url = llm_base_url.rstrip("/")
        self.llm_api_key = llm_api_key
        self.llm_model = llm_model
        self.llm_timeout_s = llm_timeout_s

    # -- public ----------------------------------------------------------
    def answer(self, question: str) -> dict:
        state = self.get_state()
        q = normalize(question)
        local = self._domotics(q) or self._rules(q, state)
        if local is not None:
            return {"answer": local, "source": "local"}
        if self.llm_base_url:
            try:
                return {"answer": self._ask_llm(question, state), "source": "llm"}
            except Exception as exc:  # offline or quota: fall back, never fail
                log.warning("LLM unavailable, local fallback: %s", exc)
        return {"answer": self._summary(state), "source": "local-fallback"}

    # -- local rules -----------------------------------------------------
    def _domotics(self, q: str) -> str | None:
        if not self.domotics:
            return None
        on = re.search(r"\b(allume|active|ouvre|mets)\b", q)
        off = re.search(r"\b(eteins|eteint|desactive|coupe|ferme)\b", q)
        if not (on or off) or "internet" in q or "connexion" in q:
            return None
        for name in self.domotics.relays:
            if normalize(name) in q:
                self.domotics.set(name, bool(on))
                return f"C'est fait, la lumière {name} est {'allumée' if on else 'éteinte'}."
        return "Je n'ai pas compris quel appareil commander. Dites par exemple : allume le salon."

    def _rules(self, q: str, s: dict) -> str | None:
        link = s.get("link", {})
        active = link.get("active", "fiber")
        if any(k in q for k in ("pourquoi", "panne", "coupure", "probleme", "ca marche pas", "lent")) or \
                ("internet" in q and any(k in q for k in ("marche", "fonctionne", "etat", "va"))) or \
                "connexion" in q:
            return self._summary(s)
        if any(k in q for k in ("depuis quand", "combien de temps")):
            d = since(link.get("outage_started_at"))
            if active == "fiber" or not d:
                return "Il n'y a pas de coupure de la fibre en ce moment."
            return f"La fibre est coupée depuis {d}."
        if "quand" in q and any(k in q for k in ("revient", "retour", "reparation", "repare")):
            return ("Je ne connais pas l'heure de réparation, je ne veux pas vous donner une fausse date. "
                    "La box reviendra automatiquement sur la fibre dès qu'elle sera stable.")
        if any(k in q for k in ("signal", "reseau 4g", "reseau mobile", "debit")):
            m = s.get("modem", {})
            if not m.get("rssi_dbm"):
                return "Je n'ai pas de mesure du signal mobile pour le moment."
            return f"Le signal mobile {m.get('operator') or ''} est {m.get('signal_quality')}, {m['rssi_dbm']} dBm.".replace("  ", " ")
        if any(k in q for k in ("bascule", "basculement")):
            ev = [e for e in link.get("events", []) if e.get("type") == "failover"]
            if not ev:
                return "Aucune bascule vers la 4G n'a eu lieu récemment."
            last = ev[-1]
            return f"La dernière bascule vers la 4G a pris {last['switch_duration_s']} secondes."
        return None

    def _summary(self, s: dict) -> str:
        link = s.get("link", {})
        active = link.get("active", "fiber")
        if active == "fiber":
            return "Tout va bien : vous êtes connecté par la fibre."
        if active == "cellular":
            d = since(link.get("outage_started_at"))
            extra = f" depuis {d}" if d else ""
            return (f"La fibre est coupée{extra}. Vous êtes connecté par la 4G, Internet continue de fonctionner. "
                    "Je repasserai sur la fibre automatiquement.")
        return "La fibre et la 4G sont indisponibles. Je réessaie en continu et je vous préviens dès le retour."

    # -- LLM -------------------------------------------------------------
    def _ask_llm(self, question: str, state: dict) -> str:
        facts = {k: state.get(k) for k in ("link", "modem", "home", "updated_at")}
        body = json.dumps({
            "model": self.llm_model,
            "temperature": 0.2,
            "max_tokens": 120,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"État de la box : {json.dumps(facts, ensure_ascii=False)}\n\nQuestion : {question}"},
            ],
        }).encode()
        req = urllib.request.Request(
            f"{self.llm_base_url}/chat/completions",
            data=body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.llm_api_key}"},
        )
        with urllib.request.urlopen(req, timeout=self.llm_timeout_s) as resp:
            data = json.load(resp)
        return data["choices"][0]["message"]["content"].strip()
