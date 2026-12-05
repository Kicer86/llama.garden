import asyncio
import importlib.util
from pathlib import Path

import pytest


PROJECT_DIR = Path(__file__).parents[1]
SCRIPT_NAMES = (
    "post-torr-nostr-j.py",
    "cache-to-torr-nostr.py",
    "publish-waifu-magnet.py",
)


def load_script(script_name):
    module_name = script_name.removesuffix(".py").replace("-", "_")
    spec = importlib.util.spec_from_file_location(module_name, PROJECT_DIR / script_name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("script_name", SCRIPT_NAMES)
def test_event_signing_uses_current_nostr_sdk_api(script_name):
    module = load_script(script_name)
    keys = object()
    expected_event = object()

    class CurrentEventBuilder:
        def finalize(self, received_keys):
            assert received_keys is keys
            return expected_event

    assert module._finalize_event(CurrentEventBuilder(), keys) is expected_event

    source = (PROJECT_DIR / script_name).read_text(encoding="utf-8")
    assert source.count("return _finalize_event(builder, keys)") == 2
    assert "NostrSigner.keys" not in source
    assert "builder.sign(" not in source


@pytest.mark.parametrize("script_name", SCRIPT_NAMES)
def test_event_signing_remains_compatible_with_nostr_sdk_044(script_name):
    module = load_script(script_name)
    keys = object()
    expected_event = object()

    class LegacyEventBuilder:
        def sign_with_keys(self, received_keys):
            assert received_keys is keys
            return expected_event

    assert module._finalize_event(LegacyEventBuilder(), keys) is expected_event


@pytest.mark.parametrize("script_name", SCRIPT_NAMES)
def test_blossom_auth_event_is_signed_with_installed_sdk(script_name):
    module = load_script(script_name)
    if not module._NOSTR_SDK_AVAILABLE:
        pytest.skip("nostr-sdk is not installed")

    keys = module.nostr_sdk.Keys.generate()
    nsec = keys.secret_key().to_bech32()
    event = asyncio.run(module.make_blossom_auth(nsec, "0" * 64, 1))

    assert event.verify()
