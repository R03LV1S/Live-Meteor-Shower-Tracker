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
        missing = en_keys - set(tr)
        assert not missing, f"{code} is missing keys: {sorted(missing)}"
        for key, val in tr.items():
            assert set(PLACEHOLDER.findall(val)) == set(PLACEHOLDER.findall(en[key])), (code, key)


def test_index_html_only_references_known_keys() -> None:
    html = (I18N_PATH.parent / "index.html").read_text(encoding="utf-8")
    js = (I18N_PATH.parent / "app.js").read_text(encoding="utf-8")
    combined = html + "\n" + js
    keys = set(re.findall(r'data-i18n(?:-title|-placeholder|-tip)?="([^"]+)"', html))
    # JS-side t('key'...) literals are invisible to the attribute scan. Match
    # the key as the FIRST argument so var-args calls like
    # t('toast.exportFail', { error }) are also caught (adversarial review #2).
    keys |= set(re.findall(r"\bt\(\s*'([^']+)'", combined))
    # Keys passed indirectly (e.g. stored in variables/ternaries) never appear
    # as t('literal'); scan every quoted literal in a namespace that exists in
    # the en dictionary so variable-passed keys are still gated. Namespaces
    # not used by i18n (e.g. localStorage 'meteortrack.*' keys) are skipped.
    en = _I18N["translations"]["en"]
    namespaces = {k.split(".")[0] for k in en if "." in k}
    keys |= {
        lit
        for lit in re.findall(r"'([a-z][A-Za-z0-9_]*\.[A-Za-z][A-Za-z0-9_.]*)'", combined)
        if lit.split(".")[0] in namespaces
    }
    unknown = keys - set(en)
    assert not unknown, f"index.html/app.js references missing keys: {sorted(unknown)}"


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
    assert client.get("/styles.css").status_code == 200
    assert client.get("/app.js").status_code == 200
    r2 = client.get("/api/initial-source")
    assert r2.json() == {"source": "C:\\videos\\meteor.mp4", "source_type": "file"}
