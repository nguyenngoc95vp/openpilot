"""The Mazda rows on Dom's Toggles page (starpilot/ui/mazda_toggles.py) and their wiring in toggles.py."""
import re
from pathlib import Path
from types import SimpleNamespace

from openpilot.starpilot.ui import mazda_toggles

ROOT = Path(__file__).resolve().parents[3]
ORDER = ["TorqueInterceptorEnabled", "RadarEmulationEnabled", "MazdaHybridLong", "MazdaSteerLimitClassifier",
         "MazdaTcsOffAlert", "MazdaWiperWeatherMode", "MazdaHornBookmark", "LowerMinSetSpeed"]


def test_rows_order_and_shape():
  defs = mazda_toggles.toggle_defs()
  assert list(defs) == ORDER
  assert set(mazda_toggles.DESCRIPTIONS) == mazda_toggles.TOGGLES == set(ORDER)
  for param, (title, description, icon, needs_restart) in defs.items():
    assert title() == mazda_toggles.TITLES[param] and description == mazda_toggles.DESCRIPTIONS[param]
    assert icon == "chffr_wheel.png" and needs_restart is True


def test_every_row_is_a_declared_bool_param():
  header = (ROOT / 'common' / 'params_keys.h').read_text()
  for param in ORDER:
    assert re.search(r'\{"' + param + r'", \{PERSISTENT[^}]*\bBOOL\b', header), param


def test_rows_show_only_for_a_mazda(monkeypatch):
  for cp, shown in ((SimpleNamespace(brand="mazda"), True), (SimpleNamespace(brand="toyota"), False), (None, False)):
    monkeypatch.setattr(mazda_toggles.ui_state, "CP", cp, raising=False)
    assert mazda_toggles.visible() is shown


def test_toggles_layout_wiring():
  source = (ROOT / 'selfdrive' / 'ui' / 'layouts' / 'settings' / 'toggles.py').read_text()
  for line in ("self._toggle_defs.update(mazda_toggles.toggle_defs())", "self._mazda_lat_smooth = mazda_toggles.lat_smooth_item()",
               "if param in mazda_toggles.TOGGLES:", "toggle.set_visible(mazda_toggles.visible)",
               'self._toggles["MazdaLatSmoothSeconds"] = self._mazda_lat_smooth'):
    assert line in source, line
