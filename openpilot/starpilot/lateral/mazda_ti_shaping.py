"""Speed shaping for a Mazda GEN1 with a Torque Interceptor (CarParams flag MazdaSafetyFlags.TORQUE_INTERCEPTOR).

The TI adds its request to the EPS torque-sensor signal, so the full power-steering assist answers it, and the plant
is not the EPS-limited one the torque controller was written for. Two things follow, both fitted on the CX-9 2023
routes of the StarPilot 6 fork (tools/mazda/HANDOFF.md):

1. The plant itself changes with speed. Lateral accel per unit of torque is about 2.6 at 5-10 m/s, 2.05 at
   10-13.5, 1.5 at 13.5-16.5 and 1.75-1.9 from 16.5 to 32 m/s, where torqued learns its one global value; friction
   is about 0.30 of full torque below 13.5 m/s against 0.18 on the highway. zoompilot's learned per-speed table for
   the 2022 CX-5 EPS has the same shape (a peak near 9 m/s, a dip near 16 m/s). So the live or tune values are taken
   as the highway base and shaped by speed, which converts the P and I corrections and the feedforward alike. The
   shapes sit about a third of the way back from the fit toward 1.0: the fit is noise-limited below 10 m/s.

2. The proportional response at low speed. StarPilot 6's controller (StarPilot 7 keeps it as the "StarPilot" torque
   controller, starpilot/lateral/hkg_torque_policy.py) runs a flat KP of 0.6 and multiplies the error by its
   low-speed factor (1 + LSF(v)^2 / (v^2 KP), LSF from SP6_LOW_SPEED_*), 9.4x at 5 m/s and 4.5x at 7.5 m/s, and a
   small error near the apex of a low-speed turn swung the request from full into the turn toward full out of it.
   The fork took most of that back out below 30 mph (SP6_MAZDA_TI_ERROR_SCALE_*); a week of drives settled on an
   effective gain of about 1.1 per m/s^2 of error from 5 to 13.5 m/s, 0.76 at 20 m/s and the highway 0.6 from 30 m/s.
   - On the StarPilot controller (the default for this car) the error scale applies as it did on StarPilot 6, so
     the car drives the tested tune (get_sp6_mazda_ti_error_scale).
   - Upstream openpilot 0.11's controller (the "standard" choice) raises the proportional gain itself instead
     (latcontrol_torque KP_INTERP: 14x at 5 m/s, 7x at 7.5, 4x at 10, 2x at 20). mazda_ti_error_scale() converts
     one schedule into the other, so the TI gets the tested low-speed shape relative to that controller's own
     highway gain (0.8 there).
"""
import numpy as np

# the plant (1.)
MAZDA_TI_LAT_ACCEL_FACTOR_SCALE_BP = [8.75, 11.75, 15.0, 18.75]  # m/s
MAZDA_TI_LAT_ACCEL_FACTOR_SCALE_V = [1.3, 1.1, 0.9, 1.0]
MAZDA_TI_FRICTION_SCALE_BP = [5.0, 13.5, 21.0]  # m/s
MAZDA_TI_FRICTION_SCALE_V = [1.6, 1.5, 1.0]

# the tested effective proportional gain (2.), expressed against StarPilot 6's controller
SP6_LOW_SPEED_X = [0.0, 10.0, 20.0, 30.0]
SP6_LOW_SPEED_Y = [12.0, 10.5, 8.0, 5.0]
SP6_MAZDA_TI_ERROR_SCALE_BP = [5.0, 7.5, 10.0, 13.5]  # m/s
SP6_MAZDA_TI_ERROR_SCALE_V = [0.2, 0.4, 0.65, 1.0]
SP6_KP = 0.6  # StarPilot 6's torque KP (its SteerKP default), flat over speed; the StarPilot controller's KP too
SP6_MIN_SPEED = 1.0  # the low-speed factor is on the curvature; below this the conversion is not defined


def get_mazda_ti_lat_accel_factor_scale(v_ego: float) -> float:
  return float(np.interp(v_ego, MAZDA_TI_LAT_ACCEL_FACTOR_SCALE_BP, MAZDA_TI_LAT_ACCEL_FACTOR_SCALE_V))


def get_mazda_ti_friction_scale(v_ego: float) -> float:
  return float(np.interp(v_ego, MAZDA_TI_FRICTION_SCALE_BP, MAZDA_TI_FRICTION_SCALE_V))


def get_sp6_mazda_ti_error_scale(v_ego: float) -> float:
  """StarPilot 6's multiplier on the low-speed-factored error (the StarPilot controller applies it as it was)."""
  return float(np.interp(v_ego, SP6_MAZDA_TI_ERROR_SCALE_BP, SP6_MAZDA_TI_ERROR_SCALE_V))


def sp6_effective_gain(v_ego: float) -> float:
  """The fork's tested proportional gain per unit of lateral-accel error, relative to the highway gain (SP6_KP)."""
  v = max(float(v_ego), SP6_MIN_SPEED)
  low_speed_factor = float(np.interp(v, SP6_LOW_SPEED_X, SP6_LOW_SPEED_Y)) ** 2 / v ** 2
  return (1.0 + low_speed_factor / SP6_KP) * get_sp6_mazda_ti_error_scale(v)


def mazda_ti_error_scale(v_ego: float, kp_speeds, kp_values) -> float:
  """What to multiply the lateral-accel error by so a controller with the given proportional-gain schedule
  (kp_values over kp_speeds, the last entry the highway gain) applies the fork's tested effective gain."""
  v = max(float(v_ego), SP6_MIN_SPEED)
  controller_gain = float(np.interp(v, kp_speeds, kp_values)) / float(kp_values[-1])
  return min(sp6_effective_gain(v) / controller_gain, 1.0)


def torque_interceptor(CP) -> bool:
  """opendbc's mazda.torque_interceptor.configured, imported only for a Mazda so other cars load no Mazda code."""
  if getattr(CP, 'brand', None) != 'mazda':
    return False
  from opendbc.car.mazda.torque_interceptor import configured
  return configured(CP)


class MazdaTiPlant:
  """The TI's speed-shaped plant for a torque controller (LatControlTorque, and the StarPilot controller through it).

  steer_max     the TI ceiling as a fraction of the car controller's scale (the PID limits and saturation sit there)
  base          (latAccelFactor, friction): the tune or live values, taken as the highway base
  shape()       writes the base shaped for this speed into the controller's torque_params, recomputing its limits only
                when a value changes (torque_params is a capnp Float32 builder, so the compare is in float32)
  rebase()      a new live tune: the new base, shaped at the last speed
  error_scale() the standard controller's error multiplier (mazda_ti_error_scale on its KP schedule)
  sp6_error_scale() the StarPilot controller's (get_sp6_mazda_ti_error_scale)
  """

  def __init__(self, steer_max: float, lat_accel_factor: float, friction: float):
    self.steer_max = steer_max
    self.base = (float(lat_accel_factor), float(friction))
    self.v_ego = 0.0

  def shaped(self, v_ego: float) -> tuple[float, float]:
    base_lat_accel_factor, base_friction = self.base
    return (base_lat_accel_factor * get_mazda_ti_lat_accel_factor_scale(v_ego),
            base_friction * get_mazda_ti_friction_scale(v_ego))

  def rebase(self, lat_accel_factor: float, friction: float) -> tuple[float, float]:
    self.base = (float(lat_accel_factor), float(friction))
    return self.shaped(self.v_ego)

  def shape(self, controller, v_ego: float) -> None:
    self.v_ego = v_ego
    lat_accel_factor, friction = self.shaped(v_ego)
    torque_params = controller.torque_params
    if np.float32(lat_accel_factor) != np.float32(torque_params.latAccelFactor) or \
       np.float32(friction) != np.float32(torque_params.friction):
      torque_params.latAccelFactor = lat_accel_factor
      torque_params.friction = friction
      controller.update_limits()

  @staticmethod
  def error_scale(v_ego: float, kp_schedule) -> float:
    return mazda_ti_error_scale(v_ego, kp_schedule[0], kp_schedule[1])

  @staticmethod
  def sp6_error_scale(v_ego: float) -> float:
    return get_sp6_mazda_ti_error_scale(v_ego)


def make_mazda_ti_plant(CP, torque_params) -> MazdaTiPlant | None:
  """The plant for a Mazda with a Torque Interceptor, None for every other car."""
  if not torque_interceptor(CP):
    return None
  from opendbc.car.mazda.values import CarControllerParams
  ccp = CarControllerParams(CP)
  # The TI's authority ends at TI_CEILING (700 of 800 counts), where the car controller clamps: the PID limits and the
  # saturation test sit there too, so a pinned TI is reported instead of hidden behind the command/output mismatch.
  return MazdaTiPlant(ccp.TI_CEILING / ccp.STEER_MAX, torque_params.latAccelFactor, torque_params.friction)
