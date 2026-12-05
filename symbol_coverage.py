"""Conservative local symbol-universe discovery for read-only audits."""


def collect_local_symbols(*sources):
    """Return sorted valid symbols and invalid source values without guessing.

    Each source is an iterable of symbol-like values from a distinct local
    record set (positions, trades, intents, or persisted fills). No exchange
    universe is inferred from this local subset.
    """
    symbols = set()
    invalid = []
    for source in sources:
        if source is None:
            continue
        for raw in source:
            value = str(raw or "").strip().upper()
            if not value or not value.isascii() or not value.isalnum() or not 5 <= len(value) <= 20:
                invalid.append(str(raw))
                continue
            symbols.add(value)
    return {"symbols": sorted(symbols), "invalid_values": invalid}
