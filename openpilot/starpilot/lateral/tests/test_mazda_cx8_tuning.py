"""CX-8 TI_RE admission for the existing lateral tuning UI and runtime owners."""

from tempfile import TemporaryDirectory

from opendbc.car.car_helpers import interfaces
from opendbc.car.mazda.values import CAR, MazdaSafetyFlags
from opendbc.car.structs import CarParams
from openpilot.common.params import Params
from openpilot.starpilot.lateral.gain_runtime import gain_supported_cp
from openpilot.starpilot.lateral.gm_geometry_runtime import geometry_basis, geometry_supported_cp, read_geometry
from openpilot.starpilot.lateral.torque_settings import DOCUMENT_KEY, parse_document
from openpilot.starpilot.ui.feature_settings_owner import FeatureSettingsOwner
from openpilot.starpilot.ui.feature_settings_state import row_change


def cx8_ti_re():
  cp = interfaces[CAR.MAZDA_CX8].get_non_essential_params(CAR.MAZDA_CX8)
  cp.brand = "mazda"
  cp.passive = False
  cp.dashcamOnly = False
  cp.notCar = False
  cp.flags = int(cp.flags) | int(MazdaSafetyFlags.TORQUE_INTERCEPTOR | MazdaSafetyFlags.RADAR_EMULATION)
  cp.safetyConfigs[0].safetyModel = CarParams.SafetyModel.mazda
  cp.safetyConfigs[0].safetyParam = int(MazdaSafetyFlags.GEN1 | MazdaSafetyFlags.TORQUE_INTERCEPTOR |
                                        MazdaSafetyFlags.RADAR_EMULATION)
  return cp


def test_cx8_ti_re_admitted_for_ratio_and_kp_but_stock_ti_is_not():
  cp = cx8_ti_re()
  assert geometry_supported_cp(cp)
  assert gain_supported_cp(cp)

  stock_ti = cx8_ti_re()
  stock_ti.flags = int(stock_ti.flags) & ~int(MazdaSafetyFlags.RADAR_EMULATION)
  stock_ti.safetyConfigs[0].safetyParam = int(MazdaSafetyFlags.GEN1 | MazdaSafetyFlags.TORQUE_INTERCEPTOR)
  assert not geometry_supported_cp(stock_ti)


def test_cx8_developer_lateral_page_exposes_all_requested_controls():
  with TemporaryDirectory() as directory:
    params = Params(directory)
    params.put_bool("ForceAutoTuneOff", False, block=True)
    cp = cx8_ti_re()
    owner = FeatureSettingsOwner(params, lambda _group: True,
      vehicle_fingerprint=lambda: str(cp.carFingerprint), vehicle_params=lambda: cp)

    page = owner.snapshot("torque/developer", parked=True, system_long=False, lateral_context=True, metric=False)
    rows = {row.key: row for row in page.rows}
    for key in ("torque:factor:value", "torque:friction:value", "steering_delay",
                "torque:ratio:value", "torque:gain:mode"):
      assert key in rows, key
      assert rows[key].available, (key, rows[key].reason)

    ratio_request = row_change(rows["torque:ratio:value"])
    assert ratio_request is not None
    assert owner.apply(ratio_request)

    raw = params.get(DOCUMENT_KEY)
    assert raw is not None
    profile = parse_document(raw)[str(cp.carFingerprint)]
    assert profile.geometry is not None
    assert profile.geometry.ratio.mode == "custom"
    selected = read_geometry(params, cp)
    assert selected.profile is not None
    assert selected.profile.ratio.custom_value == profile.geometry.ratio.custom_value
    assert geometry_basis(cp) == profile.geometry.basis
