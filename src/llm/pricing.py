"""Precios por token de los modelos en la nube (USD por millón: entrada, salida).

Fuente: páginas oficiales de precios de Anthropic y OpenAI al 2026-12-04. Local
(Ollama) y mock no tienen costo por token. Los modelos de OpenAI se usan solo
como juez de las evals.
"""

PRICES: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
    "gpt-6-luna": (0.10, 0.50),
    "gpt-5-nano": (0.05, 0.40),  # deprecado por OpenAI; se conserva para comparar
    # Snapshot fijo. Con el intercambio de datos de OpenAI activo entra en su cuota
    # gratuita diaria; el tope de gasto igual lo estima a precio de lista.
    "gpt-5.4-2026-03-05": (2.50, 15.0),
    "gpt-5.4-mini": (0.75, 4.50),  # cuota gratuita diaria mayor (mini/nano)
}


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = PRICES.get(model, (0.0, 0.0))
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000
