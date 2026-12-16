"""Lateral-only steering of the Torque Interceptor + radar emulation car (safety param 265; CC.latActive without
CC.enabled) from the first motion (carcontroller.py, LatOnlyCrawlYield):

- at a standstill both steering channels send 0 at once, as without latActive (its panda permits lateral-only only
  while moving: a host that lags the stop by a frame or two would have its TI frames blocked);
- below STEER_LAT_ONLY_YIELD_MAX_SPEED the command yields to the driver's opposing hands: the request is 0 (the normal
  25-count ramp down), held while the hands are on it, released 0.5 s after they relax or at 4.5 m/s, then the normal
  10-count ramp up. The one real crawl turn of the December drives (45--12 06:38:16.5-17.5, 2.8-3.3 m/s) pushed
  +26..+240 counts against the driver's -16..-30 units.

Engaged steering, every frame at 4.5 m/s or more, a TI car without radar emulation and the stock GEN1 are unchanged."""
import random

import numpy as np
import pytest

from opendbc.car.lateral import apply_driver_steer_torque_limits
from opendbc.car.structs import car
from opendbc.car.mazda.interface import CarInterface
from opendbc.car.mazda.tests.emulation_bus import ti_re_cp
from opendbc.car.mazda.tests.test_lat_only_yield import LANEINFO, STOCK_LKAS, TI_LKAS, lkas_request
from opendbc.car.mazda.values import CAR, CarControllerParams, MazdaSafetyFlags

DT_NS = 10_000_000


def ti_only_cp():
  CP = CarInterface.get_non_essential_params(CAR.MAZDA_CX9_2021)
  CP.flags = int(MazdaSafetyFlags.GEN1 | MazdaSafetyFlags.TORQUE_INTERCEPTOR)
  return CP


def stock_cp():
  CP = CarInterface.get_non_essential_params(CAR.MAZDA_CX9_2021)
  CP.flags = int(MazdaSafetyFlags.GEN1)
  return CP


class Steering:
  """The car controller's steering path at a chosen speed (radar emulation off: the steering path alone)."""
  def __init__(self, CP=None):
    self.CP = CP if CP is not None else ti_re_cp()
    self.CI = CarInterface(self.CP)
    CS = self.CI.CS
    CS.cam_lkas = {"BIT_1": 0, "ERR_BIT_1": 0, "ERR_BIT_2": 0}
    CS.cam_laneinfo = dict.fromkeys(LANEINFO, 0)
    CS.lkas_allowed_speed = True
    CS.accel_button = 0
    CS.ti_lkas_allowed = True
    CS.crz_btns_counter = 0
    CS.fsc_settled_frames = 10**6
    self.CI.CC.radar_suppress_failed = True
    self.ccp = CarControllerParams(self.CP)
    self.f = 0
    self.safety = None

  def with_panda(self):
    """Every steering frame through libsafety in the param-265 mode (lateral allowed), with the driver's torque on the
    TI feedback the panda reads."""
    from opendbc.car.structs import CarParams
    from opendbc.safety.tests.common import CANPackerSafety
    from opendbc.safety.tests.libsafety import libsafety_py
    self.safety = libsafety_py.libsafety
    self.safety.set_safety_hooks(CarParams.SafetyModel.mazda, 1 | 8 | 256)
    self.safety.init_tests()
    self.safety.set_controls_allowed(True)
    self.packer = CANPackerSafety("mazda_2017")
    return self

  def step(self, torque, driver, *, v, enabled=False, standstill=None, frames=1):
    """`frames` frames of the same input; [(stock, ti)] per frame (ti None without a TI)."""
    from opendbc.safety.tests.common import make_msg
    out = []
    for _ in range(frames):
      if self.safety is not None:
        self.safety.set_timer(self.f * 10_000)
        assert self.safety.safety_rx_hook(self.packer.make_can_msg_safety("TI_FEEDBACK", 1, {"TI_TORQUE_SENSOR": driver}))
      cs = car.CarState.new_message(vEgo=v, standstill=v == 0. if standstill is None else standstill, canValid=True,
                                    steeringTorque=driver, steeringPressed=abs(driver) > 6)
      cs.cruiseState.available = True
      cs.cruiseState.enabled = enabled
      self.CI.CS.out = cs
      cc = car.CarControl.new_message(enabled=enabled, latActive=True)
      cc.actuators.torque = torque
      _, sends = self.CI.apply(cc.as_reader(), self.f * DT_NS)
      self.f += 1
      stock = next(lkas_request(d) for a, d, b in sends if a == STOCK_LKAS and b == 0)
      ti = next((lkas_request(d) for a, d, b in sends if a == TI_LKAS and b == 1), None)
      if self.safety is not None:
        for addr, dat, bus in sends:
          if addr in (STOCK_LKAS, TI_LKAS):
            assert self.safety.safety_tx_hook(make_msg(bus, addr, dat=dat)), (hex(addr), lkas_request(dat), v, driver)
      out.append((stock, ti))
    return out


def test_constants():
  ccp = CarControllerParams(ti_re_cp())
  assert (ccp.STEER_LAT_ONLY_YIELD_MAX_SPEED, ccp.STEER_LAT_ONLY_YIELD_DRIVER_TORQUE, ccp.STEER_LAT_ONLY_YIELD_MIN_COMMAND,
          ccp.STEER_LAT_ONLY_YIELD_RELEASE_FRAMES) == (4.5, 8, 50, 50)
  assert ccp.STEER_LAT_ONLY_YIELD_DRIVER_TORQUE == ccp.STEER_DRIVER_ALLOWANCE_LAT_ONLY


def test_only_the_ti_re_car_has_it():
  assert Steering().CI.CC.lat_only_crawl is not None
  for CP in (ti_only_cp(), stock_cp(), ti_re_cp(safety_param=1 | 8)):
    assert Steering(CP).CI.CC.lat_only_crawl is None


@pytest.mark.parametrize("sign", (1, -1))
def test_lateral_only_sends_nothing_at_a_standstill_and_ramps_from_zero_after(sign):
  s = Steering().with_panda()
  assert s.step(sign * 0.75, 0., v=2.0, frames=70)[-1] == (sign * 600, sign * 600)
  assert s.step(sign * 0.75, 0., v=0., frames=3) == [(0, 0)] * 3   # the first standstill frame already
  assert s.step(sign * 0.75, 0., v=0.3, frames=3) == [(sign * 10, sign * 10), (sign * 20, sign * 20), (sign * 30, sign * 30)]


def test_engaged_steering_at_a_standstill_is_unchanged():
  s = Steering().with_panda()
  s.step(0.75, 0., v=2.0, enabled=True, frames=70)
  assert s.step(0.75, 0., v=0., enabled=True, frames=3) == [(600, 600)] * 3


@pytest.mark.parametrize("sign", (1, -1))
def test_the_crawl_yield_ramps_down_holds_and_releases(sign):
  s = Steering().with_panda()
  assert s.step(sign * 0.75, 0., v=2.0, frames=70)[-1] == (sign * 600, sign * 600)
  # the driver turns against it: the request is 0, the command goes down 25 a frame and stays at 0 while the hands push
  down = s.step(sign * 0.75, -sign * 10., v=2.0, frames=40)
  assert [stock for stock, _ in down[:24]] == [sign * (600 - 25 * k) for k in range(1, 25)]
  assert down[24:] == [(0, 0)] * 16
  # hands in either direction keep it: the driver steering the same way as the request does not bring it back
  assert s.step(sign * 0.75, sign * 12., v=2.0, frames=20) == [(0, 0)] * 20
  # relaxed hands: 0 for 50 frames, then the normal ramp up, 10 a frame
  up = s.step(sign * 0.75, -sign * 3., v=2.0, frames=60)
  assert up[:50] == [(0, 0)] * 50
  assert up[50:] == [(sign * 10 * k, sign * 10 * k) for k in range(1, 11)]


def test_a_push_during_the_release_restarts_it():
  s = Steering()
  s.step(0.75, 0., v=2.0, frames=70)
  s.step(0.75, -10., v=2.0, frames=30)
  s.step(0.75, -3., v=2.0, frames=40)
  assert s.step(0.75, -9., v=2.0) == [(0, 0)]       # more than 8 again: the 0.5 s starts over
  assert s.step(0.75, -3., v=2.0, frames=51)[-2:] == [(0, 0), (10, 10)]


def test_no_yield_at_5_mps():
  s = Steering().with_panda()
  s.step(0.75, 0., v=5.0, frames=70)
  # the lateral-only allowance permits 800 + (8 - 10) * 40 = 720: the request of 600 stands
  assert s.step(0.75, -10., v=5.0, frames=40) == [(600, 600)] * 40


def test_a_yield_ends_at_4_5_mps_with_the_hands_still_on():
  s = Steering().with_panda()
  s.step(0.75, 0., v=4.4, frames=70)
  assert s.step(0.75, -12., v=4.4, frames=30)[-1] == (0, 0)
  # at 4.5 m/s the request comes back with the hands still at -12: up 10 a frame to the request (the allowance permits
  # 800 + (8 - 12) * 40 = 640)
  up = s.step(0.75, -12., v=4.5, frames=62)
  assert up[:60] == [(10 * k, 10 * k) for k in range(1, 61)]
  assert up[60:] == [(600, 600)] * 2


@pytest.mark.parametrize("case", ("same_sign", "small_command", "engaged", "hands_at_8"))
def test_what_does_not_yield(case):
  s = Steering()
  torque, driver, enabled = 0.75, -10., False
  if case == "same_sign":
    driver = 10.
  elif case == "small_command":
    torque = 0.05   # 40 counts
  elif case == "engaged":
    enabled = True
  else:
    driver = -8.
  steady = s.step(torque, 0., v=2.0, enabled=enabled, frames=70)[-1]
  assert s.step(torque, driver, v=2.0, enabled=enabled, frames=40) == [steady] * 40, case


def test_a_switch_to_engaged_during_a_yield_ramps_by_normal_steps():
  s = Steering()
  s.step(0.75, 0., v=2.0, frames=70)
  s.step(0.75, -10., v=2.0, frames=40)
  engaged = s.step(0.75, -10., v=2.0, enabled=True, frames=70)   # engaged: no yield, the engaged allowance
  assert engaged[:3] == [(10, 10), (20, 20), (30, 30)] and engaged[-1] == (600, 600)
  back = s.step(0.75, -10., v=2.0, frames=30)                    # lateral-only again with the hands on: yields again
  assert back[0] == (575, 575) and back[-1] == (0, 0)


def reference(CP, ccp, torque, last, driver, enabled):
  """caa35bfac's steering command (carcontroller.py, without the TiCeilingGuard dip of a command held above 680)."""
  new = int(round(torque * ccp.STEER_MAX))
  limits = ccp
  if CP.flags & MazdaSafetyFlags.TORQUE_INTERCEPTOR:
    new = max(-ccp.TI_CEILING, min(ccp.TI_CEILING, new))
    if not enabled:
      limits = CarControllerParams(CP)
      limits.STEER_DRIVER_ALLOWANCE = ccp.STEER_DRIVER_ALLOWANCE_LAT_ONLY
  return apply_driver_steer_torque_limits(new, last, driver, limits)


def drive(rng, frames, *, crawl=True, engaged=None):
  """Random inputs: requests within +-0.8 (below the 680-count dip), driver torque, speed (with stops), engagement."""
  v, torque, driver, enabled = 2., 0., 0., False
  for _ in range(frames):
    v = max(0., min(8., v + rng.uniform(-0.4, 0.4))) if crawl else rng.uniform(4.5, 20.)
    if crawl and rng.random() < 0.05:
      v = 0.
    torque = max(-0.8, min(0.8, torque + rng.uniform(-0.1, 0.1)))
    driver = max(-30., min(30., driver + rng.uniform(-3., 3.)))
    enabled = (rng.random() < 0.3) if engaged is None else engaged
    yield torque, driver, v, enabled


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("car_type", ("ti_only", "stock", "ti_re_engaged", "ti_re_above_4_5"))
def test_unchanged_frames(car_type, seed):
  """A TI car without radar emulation and the stock GEN1 (stops and crawling included), and the TI_RE car while engaged
  or at 4.5 m/s and more: every frame as caa35bfac computed it."""
  CP = {"ti_only": ti_only_cp(), "stock": stock_cp()}.get(car_type, ti_re_cp())
  s = Steering(CP)
  rng = random.Random(seed)
  inputs = drive(rng, 600, crawl=car_type != "ti_re_above_4_5", engaged=True if car_type == "ti_re_engaged" else None)
  last = 0
  for torque, driver, v, enabled in inputs:
    if car_type == "ti_re_above_4_5":
      enabled = False
    expected = reference(CP, s.ccp, torque, last, driver, enabled)
    stock, ti = s.step(torque, driver, v=v, enabled=enabled)[0]
    assert stock == expected and ti in (None, expected), (car_type, v, driver, enabled)
    last = stock


@pytest.mark.parametrize("seed", range(4))
def test_the_ti_re_car_at_crawl_passes_the_panda_and_keeps_both_channels_equal(seed):
  s = Steering().with_panda()
  rng = random.Random(seed)
  for torque, driver, v, enabled in drive(rng, 1500):
    stock, ti = s.step(torque, driver, v=v, enabled=enabled)[0]
    assert stock == ti
    if v == 0. and not enabled:
      assert stock == 0


def test_the_yield_only_ever_takes_the_command_toward_zero():
  """From the same last command, the yield's request of 0 gives a command between 0 and what the request would have
  given (the driver limit and the ramps are the same): output reduction only."""
  ccp = CarControllerParams(ti_re_cp())
  ccp.STEER_DRIVER_ALLOWANCE = ccp.STEER_DRIVER_ALLOWANCE_LAT_ONLY
  rng = np.random.default_rng(0)
  for _ in range(20000):
    last, request = int(rng.integers(-700, 701)), int(rng.integers(-700, 701))
    driver = float(rng.uniform(-40., 40.))
    yielded = apply_driver_steer_torque_limits(0, last, driver, ccp)
    normal = apply_driver_steer_torque_limits(request, last, driver, ccp)
    assert abs(yielded) <= abs(last) and (yielded == 0 or abs(yielded) == abs(last) - ccp.STEER_DELTA_DOWN)
    assert yielded == 0 or (np.sign(yielded) == np.sign(normal) and abs(yielded) <= abs(normal)), (last, request, driver)
