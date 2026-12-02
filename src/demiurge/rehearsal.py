"""Local exercises that run through the real automatic route selector."""

from pathlib import Path
from tempfile import TemporaryDirectory

from .client import ProviderError, Reply
from .ledger import Ledger, Profile
from .router import route_profiles

EXERCISES = ("available", "limit", "announced", "exhausted")
PRACTICE_PROFILES = [
    Profile("proveedor-a", "modelo-de-practica-a", True),
    Profile("proveedor-b", "modelo-de-practica-b", True),
]


def simulate_route(exercise: str) -> dict:
    if exercise not in EXERCISES:
        raise ProviderError("Elige una situación de la práctica.", 400)
    with TemporaryDirectory(prefix="demiurge-practica-") as folder:
        ledger = Ledger(Path(folder))
        if exercise == "announced":
            ledger.note_quota_window("proveedor-a", 60)

        def simulate(profile: Profile) -> Reply:
            attempt = ledger.reserve(profile.provider, remote=True)
            rejected = exercise == "exhausted" or (exercise == "limit" and profile.provider == "proveedor-a")
            if rejected:
                error = ProviderError("Se agotó la cuota simulada.", 429, "60", upstream=True, reason="provider_http")
                ledger.finish(attempt, None)
                ledger.note_limit(profile.provider, error)
                raise error
            reply = Reply("Una cuota es el número de solicitudes que un servicio admite en un periodo.", 18, 19)
            ledger.finish(attempt, reply)
            return reply

        trace: list[dict] = []
        reply = None
        try:
            _, reply = route_profiles(PRACTICE_PROFILES, simulate, trace)
        except ProviderError:
            pass
        total = sum(row["attempts"] for row in ledger.status()["today"])
    return {
        "simulated": True,
        "route": trace,
        "simulated_requests": total,
        "real_requests": 0,
        "reply": reply.text if reply else None,
    }
