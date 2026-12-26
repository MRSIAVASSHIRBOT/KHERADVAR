from pydantic import SecretStr

from mrhub.config import Settings
from mrhub.content.providers import (
    InstagramGraphImageAdapter,
    configured_publish_adapters,
)


def test_instagram_adapter_is_not_registered_without_complete_credentials():
    adapters = configured_publish_adapters(Settings())
    assert adapters == {}


def test_instagram_adapter_registers_only_when_all_instagram_settings_exist():
    config = Settings(
        instagram_access_token=SecretStr("test-token"),
        instagram_user_id="17841400000000000",
        instagram_graph_api_version="v24.0",
    )
    adapters = configured_publish_adapters(config)

    assert isinstance(adapters["instagram"], InstagramGraphImageAdapter)
    assert "telegram" not in adapters


def test_instagram_configuration_never_enables_telegram_publishing(monkeypatch):
    monkeypatch.setenv("MRH_TELEGRAM_BOT_TOKEN", "must-not-be-consumed")
    monkeypatch.setenv("MRH_TELEGRAM_CHAT_ID", "@must-not-be-used")
    instagram_only = configured_publish_adapters(
        Settings(
            _env_file=None,
            instagram_access_token=SecretStr("instagram-test-token"),
            instagram_user_id="17841400000000000",
            instagram_graph_api_version="v24.0",
        )
    )

    assert isinstance(instagram_only["instagram"], InstagramGraphImageAdapter)
    assert "telegram" not in instagram_only


def test_partial_instagram_configuration_fails_closed():
    config = Settings(
        instagram_access_token=SecretStr("test-token"),
        instagram_user_id="17841400000000000",
    )

    assert "instagram" not in configured_publish_adapters(config)


def test_danik_adapter_is_disabled_by_default():
    assert "telegram" not in configured_publish_adapters(Settings(_env_file=None))


def test_danik_adapter_requires_explicit_enablement_and_secret():
    from mrhub.content.danik import DanikPublishQueueAdapter

    config = Settings(
        _env_file=None,
        danik_publish_enabled=True,
        danik_publish_base_url=(
            "https://mr-siavash-el-ir-bot.mrsiavashirbot.workers.dev"
        ),
        danik_publish_secret=SecretStr("dedicated-test-secret-that-is-long-enough"),
    )
    adapters = configured_publish_adapters(config)

    assert isinstance(adapters["telegram"], DanikPublishQueueAdapter)


def test_danik_adapter_does_not_register_without_secret():
    config = Settings(
        _env_file=None,
        danik_publish_enabled=True,
        danik_publish_base_url=(
            "https://mr-siavash-el-ir-bot.mrsiavashirbot.workers.dev"
        ),
    )

    assert "telegram" not in configured_publish_adapters(config)
