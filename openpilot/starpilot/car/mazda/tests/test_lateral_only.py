"""The TI + radar emulation car's lateral-only output gate (selfdrive_hooks.LateralOnlyGate, selfdrived._decide_aol_axes)
and card's latch retention under it (stock_aol.temporary_restriction, TiReLateralOnlyHold).

The zero-speed build: lateral-only output is withheld only at the panda's own standstill (carState.standstill), outside
D, with a door open or the belt unlatched; from the first motion it is on, whatever the speed, the wheel or the hands
(caa35bfac withheld it after a stop until 3.0 m/s with the wheel within 45 deg and the hands at 8 units or less, and
below 2.0 m/s). After an arm made while disengaged the request goes out at a standstill for 300 ms, so the panda's
pending MAIN grant is acknowledged (TI_RE_STANDSTILL_ARM_REQUEST_NS)."""
import ast
import random
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace as NS
from typing import cast

import pytest
from opendbc.car import gen_empty_fingerprint
from opendbc.car.mazda import stock_aol
from opendbc.car.mazda.interface import CarInterface
from opendbc.car.mazda.stock_aol import TI_RE_LAT_ONLY_RESUME_MPS, TiReLateralOnlyHold, temporary_restriction
from opendbc.car.mazda.values import CAR
from openpilot.cereal import log
from openpilot.selfdrive.selfdrived.events import Events
from openpilot.selfdrive.selfdrived.selfdrived import SelfdriveD
from openpilot.starpilot.aol.intent import AolSettings
from openpilot.starpilot.aol.runtime import AxisDecision
from openpilot.starpilot.aol.wire import IntentState, PandaSlot, SafetyState
from openpilot.starpilot.car.mazda.selfdrive_hooks import TI_RE_STANDSTILL_ARM_REQUEST_NS, LateralOnlyGate, MazdaSelfdrive
from openpilot.starpilot.car.mazda.tests.test_main_startup import Card, driving, ti_re_cp

MS = 1_000_000


def stock_cp():
  stock = CarInterface.get_params(CAR.MAZDA_CX5_2022, gen_empty_fingerprint(), [], False, False, False)
  stock.alternativeExperience = 32
  return stock


def test_constants():
  # 3.0 m/s is now only card's bound for a refused or missing grant after a pull-away (temporary_restriction)
  assert TI_RE_LAT_ONLY_RESUME_MPS == 3.0 and TI_RE_STANDSTILL_ARM_REQUEST_NS == 300 * MS
  for gone in ('TI_RE_LAT_ONLY_PAUSE_MPS', 'TI_RE_LAT_ONLY_RESUME_MAX_ANGLE_DEG', 'TI_RE_LAT_ONLY_RESUME_MAX_DRIVER_TORQUE',
               'ti_re_lateral_only_resumes'):
    assert not hasattr(stock_aol, gone), gone


def test_card_restriction_covers_the_gated_range_for_ti_re_only():
  cp = ti_re_cp()
  invalid = driving(1.)
  invalid.canValid = False
  for cs, restricted in ((driving(2.99), True), (driving(3.0), False), (driving(10., doorOpen=True), True),
                         (driving(10., seatbeltUnlatched=True), True), (driving(10.), False),
                         (invalid, False), (driving(1., steerFaultPermanent=True), False)):
    assert temporary_restriction(cp, cs.as_reader()) is restricted
  stock = stock_cp()
  assert stock.minSteerSpeed == 0
  for cs in (driving(2.99), driving(10., doorOpen=True), driving(10., seatbeltUnlatched=True)):
    assert not temporary_restriction(stock, cs.as_reader())  # param 0 unchanged


def test_card_keeps_the_latch_through_a_stop_and_drops_a_real_refusal_above_the_resume_speed():
  card = Card()
  card.run(driving(), 0.01)  # the quick start: the first frame moving in D arms
  card.run(driving(), 0.2, granted=True)
  assert card.intent.allowed_latch
  stopped = driving(0., standstill=True)
  card.run(stopped, 5.0, requested=True)     # the panda refuses at a standstill (vehicle_moving)
  card.run(stopped, 5.0)                     # selfdrived withholds lateral-only: nothing requested
  creep = driving(0.27)
  card.run(creep, 2.0, requested=True)       # the refusal snapshot from the stop is still the latest wire (43 13:15:45.634)
  card.run(driving(2.9), 2.0)                # below the resume speed: neither a refusal nor a missing grant drops it
  assert card.intent.allowed_latch
  card.run(driving(3.5), 0.3, granted=True)  # resumed by itself
  assert card.intent.allowed_latch
  card.step(driving(5.0), requested=True)    # a refusal while moving is genuine: dropped at once
  assert not card.intent.allowed_latch
  card = Card()
  card.run(driving(), 0.01)  # the quick start: the first frame moving in D arms
  card.run(driving(), 0.2, granted=True)
  card.run(driving(5.0), 0.39)               # no grant (nothing requested) while moving: the 400 ms grace, then dropped
  assert card.intent.allowed_latch
  card.run(driving(5.0), 0.02)
  assert not card.intent.allowed_latch


def gated(gate, v=10., *, active=False, armed=True, now_ns=0, **fields):
  return gate.update(driving(v, standstill=v == 0., **fields).as_reader(), active=active, armed=armed, now_ns=now_ns)


def test_gate_withholds_only_at_a_standstill_outside_d_or_with_a_door_or_the_belt():
  gate = LateralOnlyGate()
  assert gated(gate, 0.)
  # from the first motion after a stop, at any speed: no 2-3 m/s hysteresis any more
  for v in (0.3, 1.0, 1.99, 2.5, 2.99, 3.0, 2.5, 2.0, 1.9, 0.3):
    assert not gated(gate, v), v
  assert gated(gate, 0.)
  assert not gated(gate, 0.3)
  for blocker in ({'doorOpen': True}, {'seatbeltUnlatched': True}):
    assert gated(gate, 10., **blocker) and gated(gate, 0.3, **blocker)
    assert not gated(gate, 0.3)
  for gear, v in (('reverse', 1.0), ('park', 1.0), ('neutral', 1.0), ('neutral', 0.)):
    cs = driving(v, standstill=v == 0.)
    cs.gearShifter = gear
    assert gate.update(cs.as_reader(), active=False, armed=True)
    # after R or a standstill in N, D while still rolling counts as rolling back until a standstill in D; a shift
    # through N made while rolling does not (test_rolling_back.py)
    assert gated(gate, 0.3) is (gear == 'reverse' or gear == 'neutral' and v == 0.)
    assert gated(gate, 0.) and not gated(gate, 0.3)
  # engaged steering is never gated, at a standstill neither; `paused` (AolCues' held) is the disengaged answer
  assert not gated(gate, 0., active=True) and gate.paused
  assert not gated(gate, 0.3, active=True) and not gate.paused


def test_a_disengaged_arm_at_a_standstill_requests_for_300_ms():
  # a MAIN press at a red light: the panda's pending grant needs a request within 300 ms; it refuses the output there
  gate = LateralOnlyGate()
  now = 10_000 * MS
  assert gated(gate, 0., armed=False, now_ns=now)
  assert not gated(gate, 0., armed=True, now_ns=now + 10 * MS)        # the press
  assert not gated(gate, 0., now_ns=now + 10 * MS)                     # the frame's second call agrees
  assert not gated(gate, 0., now_ns=now + 310 * MS)                    # 300 ms of requests
  assert gated(gate, 0., now_ns=now + 311 * MS) and gate.paused        # then withheld until the first motion
  assert gated(gate, 0., now_ns=now + 5_000 * MS)
  assert not gated(gate, 0.3, now_ns=now + 5_010 * MS)
  assert gated(gate, 0., now_ns=now + 5_020 * MS)                      # the window does not come back with the motion
  # an arm while rolling opens one too: a stop right after it still requests until the 300 ms are over
  gate = LateralOnlyGate()
  gated(gate, 1., armed=False, now_ns=now)
  assert not gated(gate, 1., armed=True, now_ns=now + 10 * MS)
  assert not gated(gate, 0., now_ns=now + 200 * MS)
  assert gated(gate, 0., now_ns=now + 320 * MS)


@pytest.mark.parametrize('case', ('restart', 'engaged', 'cruise', 'door', 'belt', 'reverse', 'park', 'no_clock'))
def test_what_opens_no_window(case):
  gate = LateralOnlyGate()
  now = 10_000 * MS
  if case == 'restart':
    # selfdrived starting with the latch already armed (a process restart) is not a driver gesture
    assert gated(gate, 0., armed=True, now_ns=now)
    return
  gated(gate, 0., armed=False, now_ns=now)
  if case == 'engaged':
    assert not gated(gate, 0., active=True, armed=True, now_ns=now + 10 * MS)  # the engagement's own arm
  elif case == 'cruise':
    cs = driving(0., standstill=True)
    cs.cruiseState.enabled = True
    gate.update(cs.as_reader(), active=False, armed=True, now_ns=now + 10 * MS)
  elif case in ('door', 'belt'):
    assert gated(gate, 0., armed=True, now_ns=now + 10 * MS, **{'doorOpen' if case == 'door' else 'seatbeltUnlatched': True})
  elif case in ('reverse', 'park'):
    cs = driving(0., standstill=True)
    cs.gearShifter = case
    assert gate.update(cs.as_reader(), active=False, armed=True, now_ns=now + 10 * MS)
  else:
    assert gated(gate, 0., armed=True, now_ns=0)  # Dom's tests call _decide_aol_axes with no clock
  assert gated(gate, 0., now_ns=now + 20 * MS), case


@pytest.mark.parametrize('ending', ('latch', 'door', 'belt', 'gear'))
def test_the_window_ends_early(ending):
  gate = LateralOnlyGate()
  now = 10_000 * MS
  gated(gate, 0., armed=False, now_ns=now)
  assert not gated(gate, 0., armed=True, now_ns=now + 10 * MS)
  if ending == 'latch':
    assert gated(gate, 0., armed=False, now_ns=now + 50 * MS)
    assert gated(gate, 0., armed=None, now_ns=now + 60 * MS)     # no current intent: nothing changes
    assert not gated(gate, 0., armed=True, now_ns=now + 70 * MS)  # armed again: a new arm, a new window
    return
  if ending == 'gear':
    cs = driving(0., standstill=True)
    cs.gearShifter = 'park'
    assert gate.update(cs.as_reader(), active=False, armed=True, now_ns=now + 50 * MS)
  else:
    assert gated(gate, 0., now_ns=now + 50 * MS, **{'doorOpen' if ending == 'door' else 'seatbeltUnlatched': True})
  assert gated(gate, 0., armed=True, now_ns=now + 60 * MS)  # back in D, shut and latched within the 300 ms: still over


def test_only_ti_re_gets_a_gate():
  ti = ti_re_cp()
  hooks = MazdaSelfdrive(ti, NS(get_bool=lambda _: False))
  stopped = driving(0., standstill=True).as_reader()
  assert hooks.lateral_only_gate is not None and hooks.lateral_only_inhibit(stopped, active=False)
  assert not hooks.lateral_only_inhibit(driving(1.).as_reader(), active=False)
  stock = CarInterface.get_params(CAR.MAZDA_CX9_2021, gen_empty_fingerprint(), [], False, False, False)
  stock.alternativeExperience = 32
  other = MazdaSelfdrive(stock, NS(get_bool=lambda _: False))
  assert other.lateral_only_gate is None and not other.lateral_only_inhibit(stopped, active=False)


class Messages(dict):
  def all_checks(self, services=None):
    return True


def decide(sd, cs, now, armed=True):
  cp = sd.CP
  model, word = int(cp.safetyConfigs[0].safetyModel.raw), int(cp.safetyConfigs[0].safetyParam)
  intent = IntentState('card', 1, now, now, now + 200_000_000, armed, False, False, True, armed)
  native = SafetyState(1, True, now, now + 200_000_000, model, word, True, False, True, False, 'panda', 'axis', now,
                       (PandaSlot(0, 'panda', model, word, cp.alternativeExperience),))
  return SelfdriveD._decide_aol_axes(cast(SelfdriveD, sd), cs.as_reader(), intent, native, now_ns=now)


def selfdrived(cp, hooks):
  sm = Messages(driverMonitoringState=NS(alertLevel=0, lockout=False, alwaysOnLockout=False),
                extrinsicsCalibration=NS(calStatus=log.ExtrinsicsCalibration.Status.calibrated))
  return NS(CP=cp, active=False, enabled=False, initialized=True, sm=sm, aol_settings=AolSettings(True, 0., 0, 0, (0, 0, 0), (0, 0, 0)),
            aol_axis_decision=AxisDecision(lateral_active=True, native_acknowledged=True), aol_car_state_log_ns=0,
            aol_session_id='axis', aol_dm_lateral_inhibit=False, nostalgia_paddle_cancel=False, events=Events(),
            mazda_hooks=hooks)


@pytest.mark.parametrize('ti', (True, False))
def test_selfdrived_withholds_lateral_only_only_at_the_standstill(ti):
  cp = ti_re_cp() if ti else stock_cp()
  sd = selfdrived(cp, MazdaSelfdrive(cp, NS(get_bool=lambda _: False)))
  now = 10_000_000_000
  desired = []
  for v in (10., 1.5, 0., 0.3, 1.0, 2.5, 2.99, 3.0, 2.5, 2.0, 1.9, 0.3, 0.):
    now += 10_000_000
    desired.append(decide(sd, driving(v, standstill=v == 0.), now).desired_lateral)
  assert desired == ([True, True, False, True, True, True, True, True, True, True, True, True, False] if ti else [True] * 13)
  # engaged: unchanged at any speed, a standstill included
  sd.active = sd.enabled = True
  assert decide(sd, driving(0., standstill=True), now + 10_000_000).desired_lateral
  sd.active = sd.enabled = False
  assert decide(sd, driving(10., doorOpen=True), now + 20_000_000).desired_lateral is not ti
  # Dom's own tests run the method on a namespace without the hook
  bare = selfdrived(cp, None)
  del bare.mazda_hooks
  assert decide(bare, driving(0., standstill=True), now + 30_000_000).desired_lateral


def test_selfdrived_gate_sees_every_frame_even_when_another_inhibit_already_holds_lateral():
  # the gate's latch tracking must follow every frame although lateral_inhibit was already True for another reason: a
  # MAIN press while the driver-monitoring inhibit holds still opens the standstill window
  cp = ti_re_cp()
  sd = selfdrived(cp, MazdaSelfdrive(cp, NS(get_bool=lambda _: False)))
  now = 10_000_000_000
  stopped = driving(0., standstill=True)
  assert not decide(sd, stopped, now, armed=False).desired_lateral
  sd.aol_dm_lateral_inhibit = True
  assert not decide(sd, stopped, now + 10 * MS, armed=True).desired_lateral   # the press, under the other inhibit
  sd.aol_dm_lateral_inhibit = False
  assert decide(sd, stopped, now + 100 * MS).desired_lateral                   # still inside the 300 ms
  assert not decide(sd, stopped, now + 320 * MS).desired_lateral


def test_selfdrived_main_press_at_a_standstill_requests_lateral_for_300_ms_then_at_the_first_motion():
  cp = ti_re_cp()
  sd = selfdrived(cp, MazdaSelfdrive(cp, NS(get_bool=lambda _: False)))
  now = 10_000_000_000
  stopped = driving(0., standstill=True)
  assert not decide(sd, stopped, now, armed=False).desired_lateral
  assert decide(sd, stopped, now + 10 * MS, armed=True).desired_lateral
  # card's latch is still the same one: the second call of the frame (after the state machine) agrees
  assert decide(sd, stopped, now + 10 * MS, armed=True).desired_lateral
  assert decide(sd, stopped, now + 310 * MS).desired_lateral
  assert not decide(sd, stopped, now + 320 * MS).desired_lateral
  assert decide(sd, driving(0.3), now + 5_000 * MS).desired_lateral


# ---- no wheel or hand condition: the crawl-speed yield in the car controller handles the hands --------------------------

def test_gate_resumes_at_the_first_motion_whatever_the_wheel_and_the_hands():
  gate = LateralOnlyGate()
  assert gated(gate, 0.)
  # route 40, 12-10 18:49:42.76: 3.00 m/s with the wheel at +408 deg turning out of the stop (caa35bfac waited here)
  assert not gated(gate, 0.3, steeringAngleDeg=408., steeringTorque=1.)
  for angle, torque in ((120., 0.), (46., 0.), (-46., 0.), (0., 9.), (0., -9.), (30., 12.), (500., -30.)):
    assert not gated(gate, 0.5, steeringAngleDeg=angle, steeringTorque=torque), (angle, torque)
  assert not gated(gate, 4.0, steeringAngleDeg=200., steeringTorque=20.)


def hold_restricted(cp, hold, cs, *, engaged=False):
  """What card counts as restricted for the Mazda native observation (card.py), with the intent's copy of the gate. The
  intent updates its copy on every frame (MazdaStockCardIntent.update); card.py only reads the result."""
  held = hold.update(cs) and not engaged
  return temporary_restriction(cp, cs) or held


def random_drive(rng, frames):
  """A drive in 10 ms car states: stops, creeping, pull-aways turning out of them, doors, belts, gears, hands, and the
  latch dropping and coming back (MAIN presses, at a standstill too). Yields (carState, latch armed, clock)."""
  v, angle, torque, gear, door, belt, armed = 0., 0., 0., 'drive', False, False, True
  for frame in range(frames):
    v = max(0., min(20., v + rng.choice((-1, 0, 1, 1)) * rng.random() * 0.6 if rng.random() < 0.95 else 0.))
    angle = max(-500., min(500., angle + rng.uniform(-40., 40.)))
    torque = max(-30., min(30., torque + rng.uniform(-4., 4.)))
    if rng.random() < 0.005:
      gear = rng.choice(('drive', 'drive', 'drive', 'reverse', 'neutral', 'park'))
    door, belt = rng.random() < 0.003 or door and rng.random() < 0.9, rng.random() < 0.002 or belt and rng.random() < 0.9
    if rng.random() < 0.004:
      armed = not armed
    cs = driving(v, standstill=v < 0.03, steeringAngleDeg=angle, steeringTorque=torque, doorOpen=door, seatbeltUnlatched=belt)
    cs.gearShifter = gear
    yield cs.as_reader(), armed, 10_000 * MS + frame * 10 * MS


@pytest.mark.parametrize('seed', range(8))
def test_card_never_counts_a_missing_grant_while_selfdrived_withholds_lateral_only(seed):
  """Whenever selfdrived's gate withholds lateral-only output (it then requests no lateral, so the panda grants none),
  card's restriction holds: card keeps the latch instead of dropping it 400 ms later. Not the reverse: card holds
  longer during the gate's 300 ms request after an arm at a standstill, which only keeps the latch."""
  cp = ti_re_cp()
  rng = random.Random(seed)
  gate, hold = LateralOnlyGate(), TiReLateralOnlyHold()
  withheld = withheld_moving = windows = 0
  for cs, armed, now in random_drive(rng, 20000):
    inhibited = gate.update(cs, active=False, armed=armed, now_ns=now)
    restricted = hold_restricted(cp, hold, cs)
    windows += bool(cs.standstill and not inhibited)
    if inhibited:
      withheld += 1
      assert restricted, (cs.vEgo, cs.steeringAngleDeg, cs.steeringTorque)
      withheld_moving += not cs.standstill
  # the drive exercised stops, doors, belts and gears while moving, and arm windows at a standstill
  assert withheld > 1000 and withheld_moving > 50 and windows > 10


def test_card_keeps_the_latch_through_a_stop_and_drops_a_missing_grant_400_ms_after_it_at_3_mps():
  card = Card()
  card.run(driving(), 0.01)  # the quick start: the first frame moving in D arms
  card.run(driving(), 0.2, granted=True)
  assert card.intent.allowed_latch
  card.run(driving(0., standstill=True), 2.0)                        # a stop: selfdrived withholds, nothing requested
  card.run(driving(0.3, steeringAngleDeg=150., steeringTorque=12.), 0.3, granted=True)   # granted from the first motion
  assert card.intent.allowed_latch
  card.run(driving(2.9), 2.0)                                        # below 3 m/s no missing grant counts
  assert card.intent.allowed_latch
  card.run(driving(3.0), 0.39)                                       # from 3 m/s the 400 ms grace, then dropped
  assert card.intent.allowed_latch
  card.run(driving(3.0), 0.02)
  assert not card.intent.allowed_latch


def test_card_hold_is_ti_re_only_and_never_while_engaged():
  from openpilot.starpilot.aol.intent import AolSettings as Settings
  from openpilot.starpilot.car.mazda.stock_intent import MazdaStockCardIntent

  def moving_in(gear):
    cs = driving(2.0)
    cs.gearShifter = gear
    return cs
  # every case of the gate's pause (selfdrive_hooks.LateralOnlyGate), the ones while moving included: the hold mirrors
  # them all, though with valid CAN temporary_restriction covers the belt and the gear as well
  stopped_in_n = driving(0., standstill=True)
  stopped_in_n.gearShifter = 'neutral'
  paused = {'standstill': driving(0., standstill=True), 'door': driving(5.0, doorOpen=True),
            'belt': driving(5.0, seatbeltUnlatched=True), 'reverse': moving_in('reverse'), 'neutral': moving_in('neutral'),
            'neutral_stopped': stopped_in_n, 'park': moving_in('park')}
  for cp, engaged, held in ((ti_re_cp(), False, True), (ti_re_cp(), True, False), (stock_cp(), False, False)):
    intent = MazdaStockCardIntent(cp, Settings(True, 0., 0, 0, (0, 0, 0), (0, 0, 0)))
    for i, (case, cs) in enumerate(paused.items()):
      intent.update(cs.as_reader(), now_ns=10_000_000 * (i + 1), standard_enabled=engaged)
      assert intent.lateral_only_held is held, (cp.safetyConfigs[0].safetyParam, engaged, case)
      if case in ('reverse', 'neutral_stopped'):  # D still rolling after R or a stop in N: rolling back to a D stop
        intent.update(driving(0.3).as_reader(), now_ns=10_000_000 * (i + 1) + 2_000_000, standard_enabled=engaged)
        assert intent.lateral_only_held is held, case
        intent.update(driving(0., standstill=True).as_reader(), now_ns=10_000_000 * (i + 1) + 4_000_000,
                      standard_enabled=engaged)
      intent.update(driving(0.3, steeringAngleDeg=150.).as_reader(), now_ns=10_000_000 * (i + 1) + 5_000_000,
                    standard_enabled=engaged)
      assert not intent.lateral_only_held, case  # moving in D: no wheel condition any more


def test_card_py_passes_the_hold_to_the_mazda_native_observation():
  tree = ast.parse((Path(__file__).parents[5] / 'openpilot/selfdrive/car/card.py').read_text())
  calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and getattr(node.func, 'id', '') == 'observe']
  restricted = [ast.unparse(k.value) for call in calls for k in call.keywords if k.arg == 'restricted']
  assert len(restricted) == 1
  assert "mazda_aol and getattr(self.aol_card_intent, 'lateral_only_held', False)" in restricted[0]


def test_selfdrived_requests_at_the_first_motion_of_a_turning_pull_away():
  cp = ti_re_cp()
  sd = selfdrived(cp, MazdaSelfdrive(cp, NS(get_bool=lambda _: False)))
  now = 10_000_000_000
  desired = []
  for v, angle in ((10., 0.), (0., 0.), (0., 400.), (0.3, 408.), (3.0, 408.), (4.5, 200.), (5.5, 60.), (6., 300.)):
    now += 10_000_000
    desired.append(decide(sd, driving(v, standstill=v == 0., steeringAngleDeg=angle), now).desired_lateral)
  assert desired == [True, False, False, True, True, True, True, True]


# ---- the stop-instant race through the real selfdrived -------------------------------------------------------------------

def real_selfdrived():
  """Real SelfdriveD and Controls with this car's CarParams, not engaged, the latch armed; synthetic clock and transport
  (aol/tests/test_ioniq_availability.py's harness, as test_mazda_ti_ordinary_long_withdrawal.py uses it)."""
  from openpilot.common.prefix import OpenpilotPrefix
  from openpilot.starpilot.aol.tests import test_ioniq_availability as fixture
  from openpilot.starpilot.aol.tests.test_mazda_ti_long_withdrawal import mazda_cp
  case = fixture.IoniqAvailabilityTests(methodName='runTest')
  stack = ExitStack()
  stack.callback(case.doCleanups)
  stack.enter_context(OpenpilotPrefix())
  sd, _, step = case._authority_callers(False, cp=mazda_cp(), genuine_events=True)
  sd.aol_settings = AolSettings(True, 0., 0, 0, (0, 0, 0), (0, 0, 0))   # the car's own (4f--0 initData)

  def drive(tick, v, *, refused=False, requested=True):
    from opendbc.car.structs import car
    cs = car.CarState(canValid=True, gearShifter=car.CarState.GearShifter.drive, vEgo=v, standstill=v == 0.)
    return step(tick, observed_state=cs, native_request_lat=requested, allowed=requested and not refused)
  return stack, sd, drive


@pytest.mark.parametrize('ordering', ('axis_withdrawn_first', 'refusal_first'))
def test_selfdrived_takes_the_stop_instant_race_without_a_fault(ordering):
  """Lateral-only steering into a stop; pandad publishes the old request refused (the panda saw the stop first), either
  after selfdrived withdrew at the standstill carState or while it still steers on the last moving one. No event is
  added (the run without the race has the same events), no lost permission, faultReason none, and desiredLateral is
  False from the first standstill carState until the first moving one."""
  runs = []
  for race in (True, False):
    stack, sd, drive = real_selfdrived()
    with stack:
      for tick in range(1, 30):
        axis, state, command = drive(tick, 5.)
      assert axis.lateralActive and command.latActive and not state.enabled   # lateral-only steering
      log = []
      first_standstill = 30
      if ordering == 'refusal_first':
        axis, _, _ = drive(30, 5., refused=race)                                # the refusal before the stop's carState
        log.append((str(axis.faultReason), sorted(str(n) for n in sd.events.names)))
        first_standstill = 31
      for tick in range(first_standstill, 60):
        # pandad's wire: the old request until its next cycle reads the withdrawn axis (tick 32), refused once (tick 31)
        axis, state, command = drive(tick, 0., refused=race and tick == 31, requested=tick <= 31)
        log.append((str(axis.faultReason), sorted(str(n) for n in sd.events.names)))
        assert not axis.desiredLateral and not command.latActive, tick
        assert str(axis.faultReason) == 'none' and 'controlsMismatch' not in log[-1][1], (tick, log[-1])
        assert not sd.aol_authority_lost
      axis, _, _ = drive(60, 0.3, requested=False)                              # the first moving carState
      assert axis.desiredLateral and str(axis.faultReason) == 'none'
      axis, _, command = drive(61, 0.3)                                         # granted again
      assert axis.lateralActive and command.latActive
      runs.append(log)
  assert runs[0] == runs[1]
