"""Local-only paper accounting. No broker or order APIs."""
import math
from datetime import datetime, timezone

START = 50.0
LIMIT = 10.0

def fresh():
    return {'cash': START, 'positions': {}, 'history': [], 'processed': {}}

def positive(value):
    return isinstance(value, (int, float)) and math.isfinite(value) and value > 0

def execute(account, symbol, quote, side, amount=None, mode='manual'):
    if not quote or not positive(quote.get('price')) or not quote.get('date'):
        return 'Blocked: missing or invalid price.'
    price = quote['price']
    if side == 'BUY':
        if account['positions'] or not positive(amount) or amount > min(LIMIT, account['cash']):
            return 'Blocked: entry or cash limit.'
        quantity = amount / price
        if not positive(quantity):
            return 'Blocked: invalid quantity.'
        account['cash'] -= amount
        account['positions'][symbol] = quantity
    elif side == 'SELL':
        if symbol not in account['positions']:
            return 'Blocked: no position.'
        quantity = account['positions'][symbol]
        amount = quantity * price
        if not positive(amount):
            return 'Blocked: invalid proceeds.'
        del account['positions'][symbol]
        account['cash'] += amount
    else:
        return 'Blocked: invalid side.'
    account['history'].append({'time': datetime.now(timezone.utc).isoformat(), 'bar': quote['date'], 'symbol': symbol, 'side': side, 'shares': quantity, 'price': price, 'amount': amount, 'mode': mode})
    return f'Simulated {side}: {symbol} ${amount:.2f}'

def evaluate(account, symbol, quote):
    if not quote or not all(positive(quote.get(k)) for k in ('price', 'fast', 'slow')) or not quote.get('date'):
        return 'Skipped: no valid daily signal.'
    day = quote['date']
    if account['processed'].get(symbol, '') >= day:
        return 'Skipped: already evaluated this bar or a newer one.'
    account['processed'][symbol] = day
    if symbol in account['positions'] and quote['fast'] <= quote['slow']:
        return execute(account, symbol, quote, 'SELL', mode='auto')
    if not account['positions'] and quote['fast'] > quote['slow'] and account['cash'] > 0:
        return execute(account, symbol, quote, 'BUY', min(LIMIT, account['cash']), 'auto')
    return 'Hold: no trade under current rules.'

def scan(account, quotes, watchlist):
    # Evaluate holdings first; never ignore an exit because the watchlist changed.
    order = list(dict.fromkeys([*account['positions'], *watchlist]))
    return {symbol: evaluate(account, symbol, quotes.get(symbol)) for symbol in order}
