from rzp99.config import load_settings


def test_defaults_do_not_require_credentials(monkeypatch):
    for key in (
        "APP_ENV", "LOG_LEVEL", "EXCHANGE_API_KEY", "EXCHANGE_API_SECRET",
        "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID",
    ):
        monkeypatch.delenv(key, raising=False)

    settings = load_settings()

    assert settings.app_env == "development"
    assert settings.log_level == "INFO"
    assert settings.exchange_api_key is None
    assert settings.exchange_api_secret is None
    assert settings.telegram_bot_token is None
    assert settings.telegram_chat_id is None
