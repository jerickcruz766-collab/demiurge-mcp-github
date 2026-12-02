"""Verify learning, transfer and revision using real parsers on synthetic data."""

import asyncio
import json
import tempfile
from itertools import product
from xml.etree import ElementTree

from nested_learning_replay import call, connect


PROJECT = "datos-demo"
CONTEXT = "compatibilidad"
TARGET = "lectura-correcta"
COMBINATIONS = list(product(("json", "xml"), repeat=2))


def cues(reader, codec):
    return [f"lector-{reader}", f"formato-{codec}"]


def measure(reader, codec, value, upgraded=False):
    payload = json.dumps({"value": value}) if codec == "json" else f"<value>{value}</value>"
    try:
        if reader == "xml" or (upgraded and payload.startswith("<")):
            restored = int(ElementTree.fromstring(payload).text)
        else:
            restored = json.loads(payload)["value"]
        return restored == value
    except (ValueError, ElementTree.ParseError):
        return False


async def run(connector=connect):
    with tempfile.TemporaryDirectory() as directory:
        async with connector(directory) as session:
            async def recall(reader, codec, *, context=CONTEXT):
                return await call(session, "brain_memory", project=PROJECT, context=context, cues=cues(reader, codec))

            async def observe(index, reader, codec, *, upgraded=False):
                result = measure(reader, codec, index, upgraded)
                return await call(session, "brain_memory", project=PROJECT, context=CONTEXT, observed={
                    "name": f"caso-{index}", "cues": cues(reader, codec),
                    "results": [{"name": TARGET, "present": result}],
                })

            for index, (reader, codec) in enumerate(COMBINATIONS * 5):
                await observe(index, reader, codec)

        async with connector(directory) as session:
            model_error = base_error = 0.0
            # Forecasts are read before evaluating or registering these four inputs.
            for index, (reader, codec) in enumerate(COMBINATIONS, 20):
                stored = await recall(reader, codec)
                prediction = stored["predictions"][0]
                result = measure(reader, codec, index)
                model_error += (prediction["probability"] - result) ** 2
                base_error += (prediction["estimates"]["base"] - result) ** 2
            assert model_error < base_error

            before = (await recall("json", "xml"))["predictions"][0]["probability"]
            untouched = (await recall("xml", "xml"))["predictions"][0]["probability"]
            analogy = await recall("json", "xml", context="otro-modulo")
            assert not analogy["predictions"] and analogy["analogies"][0]["needs_local_test"]
            for index in range(24, 28):
                after = await observe(index, "json", "xml", upgraded=True)
            revised = after["predictions"][0]["probability"]
            preserved = (await recall("xml", "xml"))["predictions"][0]["probability"]
            assert before < 0.5 < revised and preserved > 0.75 and after["replayed"]
            usage = await call(session, "usage_status")
            assert not usage["today"] and not usage["enabled_for_mcp"]

    print(f"Error en cuatro casos nuevos · sin señales: {base_error / 4:.3f} · memoria: {model_error / 4:.3f}")
    print(f"Compatibilidad tras actualizar el lector · antes: {before:.3f} · después: {revised:.3f}")
    print(f"Compatibilidad de referencia · antes: {untouched:.3f} · después: {preserved:.3f}")
    print(f"Episodios anteriores reactivados en la última consolidación: {len(after['replayed'])}. Consultas externas: 0.")


if __name__ == "__main__":
    asyncio.run(run())
