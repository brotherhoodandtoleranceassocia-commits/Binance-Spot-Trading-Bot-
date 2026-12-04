from statistics import mean

def ema(values: list[float], period: int) -> float:
    if len(values) < period:
        raise ValueError('Not enough candles for EMA')
    k = 2 / (period + 1)
    result = mean(values[:period])
    for value in values[period:]:
        result = value * k + result * (1 - k)
    return result

def rsi(values: list[float], period: int = 14) -> float:
    if len(values) <= period:
        raise ValueError('Not enough candles for RSI')
    changes = [values[i] - values[i-1] for i in range(1, len(values))]
    gains = [max(x, 0) for x in changes[-period:]]
    losses = [max(-x, 0) for x in changes[-period:]]
    avg_gain, avg_loss = sum(gains)/period, sum(losses)/period
    if avg_gain == 0 and avg_loss == 0:
        return 50.0
    if avg_loss == 0:
        return 100.0
    return 100 - (100 / (1 + avg_gain / avg_loss))

def signal(closes: list[float]) -> str:
    if len(closes) < 60:
        return 'hold'
    fast, slow = ema(closes, 9), ema(closes, 21)
    momentum = rsi(closes, 14)
    if fast > slow and 45 <= momentum <= 68:
        return 'buy'
    if fast < slow or momentum >= 75:
        return 'sell'
    return 'hold'
