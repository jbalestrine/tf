from pathlib import Path

from flask import Flask

from blueprints.feature_routes import feature_routes_bp


ROOT = Path(__file__).resolve().parents[1]


def test_features_page_keeps_management_and_adds_capability_catalog():
    app = Flask(__name__, root_path=str(ROOT))
    app.register_blueprint(feature_routes_bp)

    response = app.test_client().get("/features")

    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert 'id="capability-catalog"' in page
    assert 'id="platform-catalog-grid"' in page
    assert 'id="features-grid"' in page
    assert "loadPlatformCatalog()" in page
    assert "Configured features" in page
