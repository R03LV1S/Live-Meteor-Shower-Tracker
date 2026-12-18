from __future__ import annotations

import json
import re
from pathlib import Path

I18N_PATH = (
    Path(__file__).resolve().parents[1] / "src" / "meteortrack" / "server" / "static" / "i18n.json"
)
_I18N = json.loads(I18N_PATH.read_text(encoding="utf-8"))
PLACEHOLDER = re.compile(r"\{(\w+)\}")


def test_languages_declare_directions() -> None:
    codes = [entry["code"] for entry in _I18N["languages"]]
    assert codes[0] == "en"
    for lang in _I18N["languages"]:
        assert lang["dir"] in ("ltr", "rtl")
    rtl = {entry["code"] for entry in _I18N["languages"] if entry["dir"] == "rtl"}
    assert {"ar", "fa"} <= rtl


def test_every_language_matches_en_placeholders() -> None:
    en = _I18N["translations"]["en"]
    en_keys = set(en)
    for lang in _I18N["languages"]:
        code = lang["code"]
        assert code in _I18N["translations"], code
        tr = _I18N["translations"][code]
        extra = set(tr) - en_keys
        assert not extra, f"{code} has unknown keys: {sorted(extra)}"
        for key, val in tr.items():
            assert set(PLACEHOLDER.findall(val)) == set(PLACEHOLDER.findall(en[key])), (code, key)


def test_index_html_only_references_known_keys() -> None:
    html = (I18N_PATH.parent / "index.html").read_text(encoding="utf-8")
    keys = set(re.findall(r'data-i18n(?:-title|-placeholder|-tip)?="([^"]+)"', html))
    en = _I18N["translations"]["en"]
    unknown = keys - set(en)
    assert not unknown, f"index.html references missing keys: {sorted(unknown)}"


def test_routes_serve_i18n_and_initial_source(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from meteortrack.server.app import create_app

    app = create_app(
        data_dir=tmp_path / "d",
        snapshots_dir=tmp_path / "s",
        initial_source="C:\\videos\\meteor.mp4",
        initial_source_type="file",
    )
    client = TestClient(app, headers={"Host": "127.0.0.1"})
    r = client.get("/i18n.json")
    assert r.status_code == 200
    assert "en" in r.json()["translations"]
    r2 = client.get("/api/initial-source")
    assert r2.json() == {"source": "C:\\videos\\meteor.mp4", "source_type": "file"}
