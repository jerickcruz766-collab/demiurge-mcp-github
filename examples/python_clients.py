"""Run with the local proxy up and DEMIURGE_PROXY_KEY set."""

import os

from anthropic import Anthropic
from openai import OpenAI

KEY = os.environ["DEMIURGE_PROXY_KEY"]
URL = "http://127.0.0.1:8787"
MODEL = "demiurge/auto"
PROMPT = "En una frase, explica para qué sirve una clave de API."


def main():
    with OpenAI(base_url=URL + "/v1", api_key=KEY) as client:
        completion = client.chat.completions.create(
            model=MODEL, messages=[{"role": "user", "content": PROMPT}], max_completion_tokens=256,
        )
        print(completion.choices[0].message.content)
        with client.responses.stream(model=MODEL, input=PROMPT, max_output_tokens=256) as stream:
            for event in stream:
                if event.type == "response.output_text.delta":
                    print(event.delta, end="", flush=True)
        print()
    with Anthropic(base_url=URL, api_key=KEY) as client:
        message = client.messages.create(
            model=MODEL, messages=[{"role": "user", "content": PROMPT}], max_tokens=256,
        )
        print(message.content[0].text)


if __name__ == "__main__":
    main()
