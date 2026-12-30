"""Canonical exact-GM geometry projection and explicit learner intent."""
from dataclasses import dataclass
import time

from openpilot.starpilot.lateral.torque_settings import DOCUMENT_KEY, MAX_DOCUMENT_BYTES, GeometryProfile, parse_document
from openpilot.starpilot.saved_source import read_saved


def geometry_supported_cp(CP) -> bool:
  """Exact Mazda CX-8 TI_RE admission; retain the existing exact GM policies."""
  from opendbc.car import structs
  from opendbc.car.mazda.values import MazdaSafetyFlags
  from openpilot.starpilot.lateral.torque_runtime import gm_manual_supported_cp, supported_cp
  if gm_manual_supported_cp(CP):
    return True
  try:
    required_flags = int(MazdaSafetyFlags.TORQUE_INTERCEPTOR | MazdaSafetyFlags.RADAR_EMULATION)
    required_safety = int(MazdaSafetyFlags.GEN1 | MazdaSafetyFlags.TORQUE_INTERCEPTOR | MazdaSafetyFlags.RADAR_EMULATION)
    return bool(str(CP.carFingerprint) == 'MAZDA_CX8' and str(CP.brand) == 'mazda' and
      supported_cp(CP) and not CP.passive and not CP.dashcamOnly and not CP.notCar and
      (int(CP.flags) & required_flags) == required_flags and len(CP.safetyConfigs) == 1 and
      CP.safetyConfigs[0].safetyModel == structs.CarParams.SafetyModel.mazda and
      int(CP.safetyConfigs[0].safetyParam) == required_safety)
  except (AttributeError, IndexError, TypeError, ValueError, OverflowError):
    return False


@dataclass(frozen=True)
class GeometrySelection:
  profile: GeometryProfile | None = None
  force_off: bool = False

  @property
  def force_auto(self):
    return self.profile is not None and self.profile.learning == 'force_auto' and not self.force_off


def geometry_basis(CP):
  return float(CP.steerRatio), float(CP.steerActuatorDelay) + .2


def read_geometry(params, CP):
  if not geometry_supported_cp(CP):
    return GeometrySelection()
  is_mazda = str(CP.carFingerprint) == 'MAZDA_CX8'
  try:
    raw, readable = read_saved(params, DOCUMENT_KEY, MAX_DOCUMENT_BYTES)
    if not readable or raw is None:
      return GeometrySelection()
    profile = parse_document(raw).get(str(CP.carFingerprint))
    tune = CP.lateralTuning.torque
    if (profile is None or profile.geometry is None or
        profile.basis != (tune.latAccelFactor, tune.latAccelOffset, tune.friction) or
        profile.geometry.basis != geometry_basis(CP)):
      return GeometrySelection()
    if is_mazda:
      # CX-8 exposes only the manual ratio. Do not force the GM stiffness/learning policy.
      return GeometrySelection(profile.geometry, False)
    from openpilot.starpilot.lateral.learning_preferences import read_preference
    preference = read_preference(params, CP)
    if not preference.valid:
      return GeometrySelection()
    return GeometrySelection(profile.geometry, not preference.enabled or profile.geometry.learning == 'force_off')
  except (OSError, ValueError, TypeError, UnicodeError, OverflowError):
    return GeometrySelection()


class GeometryPublicationOwner:
  """Project a copy only; estimator messages/state/cache remain upstream-owned."""
  def __init__(self, params, CP):
    self.params, self.CP = params, CP
    self.last_read_ns = None
    self.selected = GeometrySelection()
    self.delay_read_ns = None
    self.delay_selected = None

  def selection(self):
    now = time.monotonic_ns()
    if self.last_read_ns is None or not 0 <= now - self.last_read_ns < 1_000_000_000:
      self.selected = read_geometry(self.params, self.CP)
      self.last_read_ns = now
    return self.selected

  def parameters(self, original):
    selection = self.selection()
    profile = selection.profile
    if profile is None:
      return original
    ratio = profile.ratio.custom_value if profile.ratio.mode == 'custom' and not selection.force_auto else None
    if selection.force_off and ratio is None:
      ratio = profile.basis[0]
    if ratio is None and not selection.force_off:
      return original
    message = original.as_reader().as_builder()
    if ratio is not None:
      message.vehicleParameters.steerRatio = ratio
    if selection.force_off:
      message.vehicleParameters.stiffnessFactor = 1.
    return message

  def delay(self, original):
    from openpilot.starpilot.lateral.delay_preferences import read_delay
    now = time.monotonic_ns()
    if self.delay_read_ns is None or not 0 <= now - self.delay_read_ns < 1_000_000_000:
      self.delay_selected = read_delay(self.params, self.CP)
      self.delay_read_ns = now
    if self.delay_selected.value is not None:
      message = original.as_reader().as_builder()
      message.lateralDelay.lateralDelay = self.delay_selected.value
      return message
    return original
