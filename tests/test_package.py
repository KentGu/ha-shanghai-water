import json
from pathlib import Path

ROOT = Path(__file__).parents[1]
COMPONENT = ROOT / "custom_components" / "shanghai_water"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_layout():
    manifest = read(COMPONENT / "manifest.json")
    assert manifest["domain"] == COMPONENT.name
    assert manifest["config_flow"] and manifest["iot_class"] == "cloud_polling"
    assert read(ROOT / "hacs.json")["homeassistant"] == "2026.12.3"
    assert (
        (ROOT / "LICENSE")
        .read_text(encoding="utf-8")
        .strip()
        .startswith("Apache License")
    )
    assert "sgcc_shgas_veolia" in (ROOT / "NOTICE").read_text(encoding="utf-8")


def test_translations():
    from custom_components.shanghai_water.sensor import FIELDS

    def keys(obj):
        return {k: keys(v) for k, v in obj.items()} if isinstance(obj, dict) else None

    strings = read(COMPONENT / "strings.json")
    assert strings["entity"]["sensor"].keys() == FIELDS.keys()
    for lang in ("zh-Hans", "en"):
        assert keys(read(COMPONENT / "translations" / f"{lang}.json")) == keys(strings)
