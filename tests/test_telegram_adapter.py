from mrhub.config import Settings
from mrhub.content.providers import configured_publish_adapters


def test_kheradvar_never_registers_a_direct_telegram_publisher(monkeypatch) -> None:
    monkeypatch.setenv("MRH_TELEGRAM_BOT_TOKEN", "must-not-be-consumed")
    monkeypatch.setenv("MRH_TELEGRAM_CHAT_ID", "@must-not-be-used")

    settings = Settings(_env_file=None)

    assert not hasattr(settings, "telegram_bot_token")
    assert not hasattr(settings, "telegram_chat_id")
    assert "telegram" not in configured_publish_adapters(settings)


def test_missing_danik_handoff_fails_closed_without_a_telegram_adapter() -> None:
    assert "telegram" not in configured_publish_adapters(Settings(_env_file=None))
