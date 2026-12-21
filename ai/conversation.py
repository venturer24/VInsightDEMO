"""Bounded conversation history helpers for VInsight AI."""

def normalize_history(history, limit=8):
    """Keep recent user/assistant text only; business facts remain grounded in VInsight context."""
    if not isinstance(history, list):
        return []
    cleaned = []
    for item in history[-limit:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role", "")).strip().lower()
        text = str(item.get("text", "")).strip()
        if role not in {"user", "assistant"} or not text:
            continue
        cleaned.append({"role": role, "text": text[:2000]})
    return cleaned
