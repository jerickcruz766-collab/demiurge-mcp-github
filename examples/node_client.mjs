const key = process.env.DEMIURGE_PROXY_KEY;
if (!key) throw new Error("Define DEMIURGE_PROXY_KEY antes de ejecutar este ejemplo.");

const result = await fetch("http://127.0.0.1:8787/v1/chat/completions", {
  method: "POST",
  headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
  body: JSON.stringify({
    model: "demiurge/auto",
    messages: [{ role: "user", content: "En una frase, explica qué es un token." }],
    max_completion_tokens: 256,
  }),
});

const body = await result.json();
if (!result.ok) throw new Error(body.error?.message || `HTTP ${result.status}`);
console.log(body.choices[0].message.content);
console.log(body.usage ?? "El proveedor no reportó el uso.");
