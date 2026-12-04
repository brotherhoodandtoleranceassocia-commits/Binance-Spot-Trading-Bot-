from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    binance_api_key: str = ''
    binance_api_secret: str = ''
    trading_mode: str = 'paper'
    symbol: str = 'BTC/USDT'
    timeframe: str = '5m'
    quote_order_size: float = Field(default=20, gt=0)
    max_open_positions: int = Field(default=1, ge=1, le=5)
    stop_loss_pct: float = Field(default=0.02, gt=0, lt=0.2)
    take_profit_pct: float = Field(default=0.04, gt=0, lt=0.5)
    max_daily_loss_quote: float = Field(default=10, gt=0)
    poll_seconds: int = Field(default=20, ge=5, le=3600)
    state_db_path: str = 'data/bot_state.sqlite3'

    @property
    def live_enabled(self) -> bool:
        return self.trading_mode.lower() == 'live'

settings = Settings()
