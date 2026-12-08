"""Conteo de tokens y límites de uso."""
from __future__ import annotations

from ark_ai.memory.db import Database, utcnow


class LimitExceeded(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.user_message = message


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class UsageTracker:
    def __init__(self, db: Database, get_settings):
        self.db = db
        self._settings = get_settings
        self.session_in = 0
        self.session_out = 0

    def record(self, provider: str, model: str, input_tokens: int, output_tokens: int,
               estimated: bool = False) -> None:
        self.session_in += input_tokens
        self.session_out += output_tokens
        self.db.execute(
            "INSERT INTO usage(ts, provider, model, input_tokens, output_tokens, estimated) VALUES (?,?,?,?,?,?)",
            (utcnow(), provider, model, input_tokens, output_tokens, 1 if estimated else 0),
        )

    def today_total(self) -> int:
        today = utcnow()[:10]
        row = self.db.query_one(
            "SELECT COALESCE(SUM(input_tokens + output_tokens), 0) AS t FROM usage WHERE ts >= ?", (today,))
        return int(row["t"])

    def reset_session(self) -> None:
        self.session_in = self.session_out = 0

    def check_limits(self) -> None:
        s = self._settings()
        ls, ld = s["limit_tokens_session"], s["limit_tokens_day"]
        if ls and self.session_in + self.session_out >= ls:
            raise LimitExceeded(f"Llegaste al límite de tokens de esta sesión ({ls}). Puedes subirlo en Ajustes > Uso.")
        if ld and self.today_total() >= ld:
            raise LimitExceeded(f"Llegaste al límite de tokens de hoy ({ld}). Puedes subirlo en Ajustes > Uso.")

    def summary(self) -> dict:
        s = self._settings()
        return {
            "session_input": self.session_in, "session_output": self.session_out,
            "session_total": self.session_in + self.session_out,
            "today_total": self.today_total(),
            "limit_session": s["limit_tokens_session"], "limit_day": s["limit_tokens_day"],
        }
