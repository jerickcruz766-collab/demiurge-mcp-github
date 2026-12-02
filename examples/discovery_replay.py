"""Run adaptive discovery against controlled interface snapshots through MCP."""

import asyncio
import tempfile
from html.parser import HTMLParser

from nested_learning_replay import call, connect


CHECKS = {
    "visual": ("titulo", "etiqueta", "aviso", "confirmacion"),
    "teclado": ("enfocable", "enviable"),
    "recarga": ("estado", "nombre", "correo", "version", "restaurado"),
}
PROJECT = "formularios-demo"
CONTEXT = "diagnostico"


class Snapshot(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.markers = set()
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "span" and "id" in attrs:
            self.markers.add(attrs["id"])


def measure(number, failed_group, signals):
    removed_marker = CHECKS[failed_group][-1] if failed_group else None
    html = "".join(f'<span id="{marker}"></span>' for group in CHECKS.values()
                   for marker in group if marker != removed_marker)
    visible = Snapshot(html).markers
    checks = []
    for name, markers in CHECKS.items():
        for probes, marker in enumerate(markers, 1):
            if marker not in visible:
                break
        checks.append({"name": name, "passed": marker in visible, "cost": probes})
    return {"name": f"caso-{number}", "signals": signals, "checks": checks,
            "expected_passed": failed_group is None}


async def run(connector=connect):
    # The first six cases suggest a rule. The next three independently evaluate it.
    episodes = [("teclado", ["solo-teclado"]) if index % 2 == 0 else ("recarga", []) for index in range(9)]
    changed = [("visual", ["solo-teclado", "sin-vista"])] * 3
    changed.extend([("teclado", ["solo-teclado"]), ("recarga", [])])
    with tempfile.TemporaryDirectory() as directory:
        async with connector(directory) as session:
            async def observe(index, failed, signals):
                return await call(session, "discover_checks", project=PROJECT, context=CONTEXT,
                                  observed=measure(index, failed, signals))

            for index, (failed, signals) in enumerate(episodes):
                initial = await observe(index, failed, signals)
            first = initial["active"]
            assert first["holdout_cost"]["candidate"] < first["holdout_cost"]["baseline"]

        async with connector(directory) as session:
            current = await call(session, "discover_checks", project=PROJECT, context=CONTEXT, signals=["solo-teclado"])
            assert current["active"]["generation"] == first["generation"] and current["order"][0] == "teclado"
            for index, (failed, signals) in enumerate(changed, 9):
                final = await observe(index, failed, signals)
                if index == 10:
                    assert final["active"] is None and final["history"][-1]["status"] == "retired"
            next_rule = final["active"]
            assert next_rule["generation"] > first["generation"] and next_rule["policy"] != first["policy"]
            usage = await call(session, "usage_status")
            assert not usage["today"] and not usage["enabled_for_mcp"]

    for label, rule in (("Primera regla", first), ("Regla nueva después del cambio", next_rule)):
        units = rule["holdout_cost"]
        print(f"{label} · {rule['policy']} · {units['baseline']} comprobaciones base y {units['candidate']} con la regla.")
    print("Generación, evaluación futura, retirada y renovación verificadas en dos procesos. Consultas externas: 0.")


if __name__ == "__main__":
    asyncio.run(run())
