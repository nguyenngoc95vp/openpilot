"""TI_RE (safety param 265): card keeps the latch through a lateral refusal the panda decided while the car stood
(starpilot/car/mazda/aol.retain_standstill_refusal, called from TransportPauseFeedback.observe).

The panda permits lateral-only only while ENGINE_DATA reads moving (mazda_stock_aol.h) and sees each frame 10-25 ms
before card's carState. selfdrived withdraws lateral-only at carState's standstill, so a pandad cycle in between writes the
old request and publishes it refused (rq1 ok0), before or after the withdrawn axis reaches card (the stop-instant race).
A MAIN press at a standstill requests for 300 ms on purpose (the panda's pending MAIN grant needs a later request) and is
refused the same way. caa35bfac reset the latch on both (transport_pause.py, the not-baseline branch, then `failed`).

Realistic stamps (logs/tools/zs/zs_stop_probe.py): selfdrived's axis every 10 ms card step, pandad's wire every 100 ms
(the newest wire stays the newest until the next one), the real TransportPauseFeedback.observe, the Mazda native
rejection (vehicle.native_latch_rejected) and missing-grant observation (stock_aol.native_observation) as card.py runs
them, and for the MAIN press the real MazdaStockCardIntent."""
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from unittest.mock import patch

import pytest

from opendbc.car import gen_empty_fingerprint, structs
from opendbc.car.mazda.interface import CarInterface
from opendbc.car.mazda.stock_aol import TI_RE_LAT_ONLY_RESUME_MPS, native_observation, temporary_restriction
from opendbc.car.mazda.values import CAR
from openpilot.cereal import log, messaging
from openpilot.selfdrive.selfdrived.events import Events
from openpilot.starpilot.aol import transport_pause
from openpilot.starpilot.aol.intent import AolSettings
from openpilot.starpilot.aol.runtime import AXIS_MAX_AGE_NS, SAFETY_MAX_AGE_NS
from openpilot.starpilot.aol.transport_pause import TransportPauseFeedback
from openpilot.starpilot.aol.vehicle import native_latch_rejected
from openpilot.starpilot.aol.wire import PandaSlot, SafetyState, encode_safety
from openpilot.starpilot.car.mazda import aol as mazda_aol
from openpilot.starpilot.car.mazda.stock_intent import MazdaStockCardIntent
from openpilot.starpilot.car.mazda.tests.test_main_startup import ti_re_cp

EventName = log.OnroadEvent.EventName
MS = 1_000_000
STEP = 10 * MS
NOW = 10_000_000_000
PRODUCER, SESSION, SERIAL = 'mazda-card', 'mazda-axis', 'mazda-panda'
PCM = (EventName.pcmDisable,)  # every frame the car's cruise is off (car_events.py)


def cs_of(v, *, standstill=False, gear='drive', door=False, brake=False, belt=False, main=True, **fields):
  cs = structs.CarState(canValid=True, gearShifter=gear, vEgo=v, standstill=standstill, doorOpen=door, brakePressed=brake,
                        seatbeltUnlatched=belt, **fields)
  cs.cruiseState.available = main
  return cs


MOVING, STOPPED = cs_of(5.0), cs_of(0., standstill=True, brake=True)
PULL, PULL2 = cs_of(0.27), cs_of(0.6)


@contextmanager
def retention_results(enabled=True):
  """What the Mazda retention returned at each call (the call site imports it from the module on every call)."""
  results = []
  original = mazda_aol.retain_standstill_refusal

  def spy(*args, **kwargs):
    result = original(*args, **kwargs) if enabled else False
    results.append(result)
    return result
  with patch.object(mazda_aol, 'retain_standstill_refusal', spy):
    yield results


class Peers:
  def __init__(self, messages):
    self.messages = {m.which(): m for m in messages}
    self.logMonoTime = {n: int(m.logMonoTime) for n, m in self.messages.items()}
    self.seen = dict.fromkeys(self.messages, True)
    self.valid = dict(self.seen)
    self.alive = dict(self.seen)

  def __getitem__(self, name):
    return getattr(self.messages[name], name)


@dataclass
class Wire:
  stamp: int
  requested: bool
  allowed: bool
  long: bool = False          # LONG requested (and refused) as well
  serial: str = SERIAL
  rx_invalid: bool = False
  long_allowed: bool = False  # LONG permitted (not requested)
  pandas_heartbeat_lost: bool = False  # in the newest pandaStates only (pandad publishes it before the next wire)
  pandas_faults: tuple = ()
  inventory: bool = True      # False: the pre-inventory wire (no panda slots, no pandaStates stamp)


@dataclass
class World:
  """card at 100 Hz: selfdrived's newest axis (from the same step), pandad's newest wire (10 Hz)."""
  cp: object
  t: int = NOW
  seq: int = 0
  wire: Wire = field(default_factory=lambda: Wire(NOW, False, False))
  axis: tuple = (NOW, False, False)
  log: list = field(default_factory=list)
  axis_fields: dict = field(default_factory=dict)  # other aolAxisState fields selfdrived publishes (faultReason, ...)

  def __post_init__(self):
    self.f = TransportPauseFeedback(self.cp)
    self.pending_since = 0

  def sm(self, events):
    cfg = self.cp.safetyConfigs[0]
    model, param = int(cfg.safetyModel.raw), int(cfg.safetyParam)
    w = self.wire
    slot = PandaSlot(0, w.serial, model, param, 32, False, w.rx_invalid)
    native = SafetyState(1, True, w.stamp, w.stamp + 200 * MS, model, param, w.allowed, w.long_allowed, w.requested, w.long,
                         w.serial, SESSION, sourcePandaStatesMonoTime=w.stamp - 3 * MS if w.inventory else 0,
                         pandaInventory=(slot,) if w.inventory else ())
    wire = messaging.new_message('aolSafetyWire', 0, valid=True, logMonoTime=w.stamp)
    wire.aolSafetyWire = encode_safety(native)
    at, desired, active = self.axis
    axis = messaging.new_message('aolAxisState', valid=True, logMonoTime=at)
    a = axis.aolAxisState
    a.sessionId = a.faultSessionId = SESSION
    a.sequence, a.qualified, a.faultReason = self.seq, True, 'none'
    a.observedMonoTime, a.sourceCarStateMonoTime, a.validUntilMonoTime = at, at - 2 * MS, at + 30 * MS
    a.intentProducerSessionId, a.intentIntegrityEpoch = PRODUCER, 1
    a.faultEventMonoTime = at
    a.desiredLateral, a.lateralActive, a.nativeAcknowledged = desired, active, True
    a.mode = 'lateralOnly' if active else 'off'
    for name, value in self.axis_fields.items():
      setattr(a, name, value)
    pandas = messaging.new_message('pandaStates', 1, valid=True, logMonoTime=w.stamp - 3 * MS)
    p = pandas.pandaStates[0]
    p.safetyModel, p.safetyParam, p.alternativeExperience = cfg.safetyModel, cfg.safetyParam, 32
    p.safetyRxChecksInvalid, p.heartbeatLost, p.faults = w.rx_invalid, w.pandas_heartbeat_lost, list(w.pandas_faults)
    built = Events()
    for name in events:
      built.add(name)
    msg = built.to_msg()
    onroad = messaging.new_message('onroadEvents', len(msg), valid=True, logMonoTime=at)
    onroad.onroadEvents = msg
    return Peers([wire.as_reader(), axis.as_reader(), pandas.as_reader(), onroad.as_reader()]), native

  def card(self, cs, latched, events, main_arm_ns=0):
    """One card step as card.py runs it: (transport reset, native rejection, missing grant)."""
    sm, native = self.sm(events)
    reader = cs.as_reader()
    reset = self.f.observe(sm, self.cp, reader, self.t, latched=latched, intent_producer_session=PRODUCER,
                           main_arm_ns=main_arm_ns)
    rejected = native_latch_rejected(self.cp, native, state=reader)
    self.pending_since, _, lost = native_observation(native, latched=latched, panda_ready=True,
                                                     restricted=temporary_restriction(self.cp, reader), now_ns=self.t,
                                                     pending_since_ns=self.pending_since)
    return bool(reset), bool(rejected), bool(lost and latched)

  def run(self, phases):
    """phases: (n steps, carState, latched, axis (desired, active) | 'follow' | None (kept), wire (rq, ok) at the next
    100 ms boundary | ('now', rq, ok) at once | None, events[, wire extras]). Returns (t, newest wire's stamp, outcome)
    of every step that would clear the latch."""
    cleared = []
    for n, cs, latched, axis, wire, events, *extra in phases:
      extra = extra[0] if extra else {}
      for i in range(n):
        self.t += STEP
        if axis is not None:
          self.seq += 1
          desired, active = (True, None) if axis == 'follow' else axis
          if active is None:  # lateral active once the newest wire grants it
            active = desired and self.wire.requested and self.wire.allowed
          self.axis = (self.t, desired, active)
        if isinstance(wire, tuple) and wire and wire[0] == 'now':
          if i == 0:
            self.wire = Wire(self.t, wire[1], wire[2], **extra)
        elif wire is not None and (self.t - NOW) % (100 * MS) == 0:
          self.wire = Wire(self.t, wire[0], wire[1], **extra)
        outcome = self.card(cs, latched, events)
        if any(outcome):
          cleared.append((self.t, self.wire.stamp, outcome))
        self.log.append(outcome)
    return cleared


WARM = [
  (5, MOVING, False, (False, False), (False, False), PCM),
  (10, MOVING, True, (True, False), (False, False), PCM),
  (100, MOVING, True, (True, None), (True, True), PCM),     # granted: lateral-only steering at 5 m/s
]


def race_after_steering(first_axis, cs=STOPPED, events=PCM, **extra):
  """Lateral-only steering into a stop: the panda refuses at once (the race); selfdrived's axis either still asks in
  that step (the old axis) or is already withdrawn; then the stop with rq0 wires and the pull-away."""
  return WARM + [
    (1, cs, True, first_axis, ('now', True, False), events, extra),
    (9, cs, True, (False, False), None, events),
    (200, cs, True, (False, False), (False, False), events),
    (5, PULL, True, 'follow', None, PCM),
    (30, PULL2, True, 'follow', (True, True), PCM),
  ]


@pytest.mark.parametrize('first_axis', ((True, True), (False, False)), ids=('axis_still_asking', 'axis_withdrawn_first'))
def test_the_stop_instant_race_keeps_the_latch_in_both_orderings(first_axis):
  w = World(ti_re_cp())
  with retention_results() as held:
    assert w.run(race_after_steering(first_axis)) == []
  assert sum(held) >= 9  # the refusal stayed the newest wire for about 100 ms
  assert not w.f.failed and w.f.lateral_only_baseline  # granted again at the pull-away


def test_the_same_race_reset_the_latch_before_this_change():
  # caa35bfac's behaviour, for the record (logs/tools/zs/zs_retention_probe_caa35bfac_tree.txt P2, P3)
  for first_axis in ((True, True), (False, False)):
    w = World(ti_re_cp())
    with retention_results(enabled=False):
      assert w.run(race_after_steering(first_axis))
    assert w.f.failed


def test_the_race_refusal_landing_after_the_withdrawn_axis_keeps_the_latch():
  w = World(ti_re_cp())
  assert w.run(WARM + [
    (1, STOPPED, True, (False, False), None, PCM),                   # the axis withdrawn, newest wire: the last grant
    (10, STOPPED, True, (False, False), ('now', True, False), PCM),  # then the refusal of the old request
    (200, STOPPED, True, (False, False), (False, False), PCM),
    (5, PULL, True, 'follow', None, PCM),
    (30, PULL2, True, 'follow', (True, True), PCM),
  ]) == []


def test_an_80_ms_blip_stop_with_a_race_refusal_and_motion_while_it_is_still_the_newest_wire():
  w = World(ti_re_cp())
  assert w.run(WARM + [
    (1, STOPPED, True, (True, True), ('now', True, False), PCM),
    (7, STOPPED, True, (False, False), None, PCM),
    (2, PULL, True, 'follow', None, PCM),   # moving again: the axis asks, the newest wire is the refusal
    (30, PULL2, True, 'follow', (True, True), PCM),
  ]) == []


def chatter(*runs):
  """ENGINE_DATA flickering at its 0.84 km/h floor: lateral-only steering into a stop whose race refusal (rq1 ok0) is
  stamped at card's first standstill carState, then (frames stopped, frames moving) runs and a stop, all before pandad's
  next wire (100 ms), so the refusal is still the newest wire at each later stop; then the stop and the pull-away."""
  (stopped, moving), *more = runs
  phases = WARM + [(1, STOPPED, True, (True, True), ('now', True, False), PCM, {}),
                   (stopped - 1, STOPPED, True, (False, False), None, PCM),
                   (moving, PULL, True, 'follow', None, PCM)]
  for stopped, moving in more:
    phases += [(stopped, STOPPED, True, (False, False), None, PCM), (moving, PULL, True, 'follow', None, PCM)]
  return phases + [(3, STOPPED, True, (False, False), None, PCM),
                   (200, STOPPED, True, (False, False), (False, False), PCM),
                   (5, PULL, True, 'follow', None, PCM),
                   (30, PULL2, True, 'follow', (True, True), PCM)]


# (frames stopped, frames moving) before the last stop; 10 ms frames. caf12f78e kept only the stop that was open, so a
# later stop opening more than 50 ms after the refusal's stamp reset the latch (the 30+30 .. 20+60 ms cases).
CHATTER = {'10+10 ms': ((1, 1),), '20+20 ms': ((2, 2),), '30+30 ms': ((3, 3),), '30+40 ms': ((3, 4),),
           '40+40 ms': ((4, 4),), '20+60 ms': ((2, 6),), 'three stops 30+30, 10+10 ms': ((3, 3), (1, 1)),
           'one-frame flicker for 80 ms': ((1, 1),) * 4}


@pytest.mark.parametrize('case', CHATTER)
def test_a_second_stop_before_the_next_wire_keeps_the_latch(case):
  w = World(ti_re_cp())
  with retention_results() as held:
    assert w.run(chatter(*CHATTER[case])) == [], case
  assert sum(held) >= 6 and not w.f.failed
  with retention_results(enabled=False):
    assert World(ti_re_cp()).run(chatter(*CHATTER[case]))  # without the retention (caa35bfac) the race resets it


@pytest.mark.parametrize('gap_ms', (20, 60))
def test_a_refusal_produced_while_moving_is_held_only_into_a_stop_within_50_ms(gap_ms):
  # stop A with a withdrawn request, then a refusal produced 40 ms into the motion and stop B `gap_ms` later. Below 3 m/s
  # card holds a refusal while it is at most 50 ms old (the panda may have seen stop B first); a stop inside that time
  # makes it B's race refusal, decided by the first wire after B's motion (the token lost: reset within 50 ms of it, no
  # torque meanwhile); a stop after it finds it 60 ms old: reset then, no later. (bdce8bc75: reset at the refusal.)
  k = gap_ms // 10
  w = World(ti_re_cp())
  cleared = w.run(WARM + [
    (3, STOPPED, True, (False, False), ('now', False, False), PCM, {}),
    (4, PULL, True, 'follow', None, PCM),
    (1, PULL, True, 'follow', ('now', True, False), PCM, {}),
    (k - 1, PULL, True, 'follow', None, PCM),
    (10, STOPPED, True, (False, False), None, PCM),
  ])
  refusal = w.wire.stamp
  if gap_ms > 50:
    assert cleared and cleared[0][0] == refusal + gap_ms * MS and cleared[0][1] == refusal and w.f.failed
    return
  assert cleared == [] and not w.f.failed
  cleared = w.run([(100, STOPPED, True, (False, False), (False, False), PCM),
                   (5, PULL, True, 'follow', None, PCM),
                   (30, PULL2, True, 'follow', (True, False), PCM)])
  t, wire_stamp, (reset, _, _) = cleared[0]
  assert reset and t == wire_stamp + mazda_aol.STANDSTILL_REFUSAL_LEAD_NS + STEP and w.f.failed


CREEP = cs_of(0.3)


def creep_then_stop(creep_steps):
  """The final safety judge's short creep (logs/tools/zs-final-safety-1/tests/test_zsf_creep_race.py): lateral-only
  steering, a 1 s stop (rq0 wires), a creep of creep_steps x 10 ms in which selfdrived asks from its 3rd step, and
  pandad's next cycle 10 ms before card's next standstill carState refusing the request (the panda already reads the
  stop): no grant since the last stop, so Dom's stop retention has no baseline; then the stop and the pull-away."""
  return WARM + [(100, STOPPED, True, (False, False), (False, False), PCM),
                 (2, CREEP, True, (False, False), None, PCM),
                 (creep_steps - 3, CREEP, True, (True, False), None, PCM),
                 (1, CREEP, True, (True, False), ('now', True, False), PCM, {}),   # the race wire, card still moving
                 (1, STOPPED, True, (True, False), None, PCM),
                 (9, STOPPED, True, (False, False), None, PCM),
                 (200, STOPPED, True, (False, False), (False, False), PCM),
                 (5, PULL, True, 'follow', None, PCM),
                 (30, PULL2, True, 'follow', (True, True), PCM)]


@pytest.mark.parametrize('creep_steps', (5, 8, 12))
def test_a_stop_right_after_a_short_creep_keeps_the_latch(creep_steps):
  # bdce8bc75 reset the latch at the race wire (the judge's FINDING); now it is held while card still reads moving and
  # from card's standstill as that stop's race refusal
  w = World(ti_re_cp())
  with retention_results() as held:
    assert w.run(creep_then_stop(creep_steps)) == []
  assert not w.f.failed and w.f.lateral_only_baseline and sum(held) >= 10


@pytest.mark.parametrize('v', (TI_RE_LAT_ONLY_RESUME_MPS, 5.0))
def test_a_refusal_at_3_mps_or_more_still_resets_on_its_own_step(v):
  # no stop in the 200 ms before the refusal: the call returns at the moving early return, before the short-creep hold
  # (its 3 m/s bound is reached by the next two tests)
  w = World(ti_re_cp())
  assert w.run(WARM + [(20, cs_of(v), True, 'follow', (True, True), PCM)]) == []
  with retention_results() as held:
    cleared = w.run([(20, cs_of(v), True, 'follow', (True, False), PCM)])
  assert cleared and cleared[0][0] == cleared[0][1] and w.f.failed and not any(held)


@pytest.mark.parametrize('v', (2.9, TI_RE_LAT_ONLY_RESUME_MPS, 5.0))
def test_the_short_creep_hold_after_a_stop_is_only_below_3_mps(v):
  """The short-creep hold's speed bound, inside the 200 ms after a stop's motion where the hold is looked at: the token
  lost at a 1 s stop (no grant since, so Dom's stop retention has no baseline), moving again at v, and the first wire
  produced after the motion refusing lateral. Below 3 m/s it is held while at most 50 ms old and resets 60 ms after its
  stamp; at 3 m/s or more it resets on its own step."""
  w = World(ti_re_cp())
  assert w.run(WARM + [(5, STOPPED, True, (False, False), None, PCM),
                       (100, STOPPED, True, (False, False), (False, False), PCM),
                       (5, cs_of(v), True, 'follow', None, PCM)]) == []
  with retention_results() as held:
    cleared = w.run([(20, cs_of(v), True, 'follow', (True, False), PCM)])
  t, stamp, (reset, _, _) = cleared[0]
  assert reset and w.f.failed
  if v < TI_RE_LAT_ONLY_RESUME_MPS:
    assert t == stamp + mazda_aol.STANDSTILL_REFUSAL_LEAD_NS + STEP and sum(held) == 6
  else:
    assert t == stamp and not any(held)


@pytest.mark.parametrize('v', (TI_RE_LAT_ONLY_RESUME_MPS, 5.0))
def test_a_refusal_at_speed_right_after_a_spurious_stop_resets_on_its_own_step(v):
  # one standstill carState while steering at v (an ENGINE_DATA glitch), then a genuine refusal 90 ms into the motion,
  # inside the 200 ms where the short-creep hold is looked at: at 3 m/s or more it is not held
  w = World(ti_re_cp())
  w.run(WARM)
  assert w.run([(1, STOPPED, True, 'follow', None, PCM), (9, cs_of(v), True, 'follow', None, PCM)]) == []
  with retention_results() as held:
    cleared = w.run([(10, cs_of(v), True, 'follow', ('now', True, False), PCM)])
  assert cleared and cleared[0][0] == cleared[0][1] and w.f.failed and not any(held), cleared[:1]


def test_crawl_frames_without_a_stop_return_at_once_as_at_speed():
  # the short-creep hold looks only at the 200 ms after a stop's motion: a crawl with no stop before it costs what a frame
  # at speed costs (no wire decode, no CarParams check, no validation)
  w = World(ti_re_cp())
  w.run(WARM)
  with retention_calls() as counts, retention_results() as held:
    w.run([(200, cs_of(1.0), True, 'follow', (True, True), PCM)])
  assert len(held) == 200 and not any(held)
  assert counts['cp'] == 0 and counts['validate'] == 0 and counts['decode'] == 0, counts


MAIN_PRESS = [
  (20, STOPPED, False, (False, False), (False, False), PCM),   # idle at a standstill
  (25, STOPPED, True, (True, False), (True, False), PCM),      # armed: selfdrived asks, the panda acks and refuses
]
AFTER_PRESS = [
  (10, STOPPED, True, (False, False), None, PCM),              # withdrawn after the window, newest wire: the refusal
  (100, STOPPED, True, (False, False), (False, False), PCM),
  (5, PULL, True, 'follow', None, PCM),
  (30, PULL2, True, 'follow', (True, True), PCM),
]


def test_a_main_press_at_a_standstill_keeps_the_latch_through_the_acknowledgement_refusals():
  w = World(ti_re_cp())
  assert w.run(MAIN_PRESS + AFTER_PRESS) == []
  assert w.f.lateral_only_baseline


def test_a_pull_away_150_ms_after_the_press_with_the_refusal_still_the_newest_wire():
  w = World(ti_re_cp())
  assert w.run([MAIN_PRESS[0], (15, STOPPED, True, (True, False), (True, False), PCM),
                (5, PULL, True, 'follow', None, PCM),
                (30, PULL2, True, 'follow', (True, True), PCM)]) == []


def test_a_refusal_from_a_wire_produced_after_the_motion_resets_within_50_ms():
  # the token was lost at the stop: the first wire produced while moving refuses; below 3 m/s card holds it while it is at
  # most 50 ms old (a refusal the panda may have decided at a stop card has not seen yet), then resets: no later
  w = World(ti_re_cp())
  cleared = w.run(WARM + [
    (5, STOPPED, True, (False, False), None, PCM),
    (100, STOPPED, True, (False, False), (False, False), PCM),
    (5, PULL, True, 'follow', None, PCM),
  ])
  assert cleared == []
  pull_away = w.t - 4 * STEP
  cleared = w.run([(30, PULL2, True, 'follow', (True, False), PCM)])
  t, wire_stamp, (reset, _, _) = cleared[0]
  assert reset and wire_stamp > pull_away and t == wire_stamp + mazda_aol.STANDSTILL_REFUSAL_LEAD_NS + STEP
  assert w.f.failed


def cs_with(**fields):
  """STOPPED with fields that cs_of does not take (canValid, the cruise engaged)."""
  cs = cs_of(0., standstill=True, brake=True)
  for name, value in fields.items():
    if name == 'cruise_enabled':
      cs.cruiseState.enabled = value
    else:
      setattr(cs, name, value)
  return cs


NEGATIVES = {
  # case: (carState at the stop, events, wire extras)
  'immediate_disable': (STOPPED, (*PCM, EventName.canBusMissing), {}),
  'soft_disable': (STOPPED, (*PCM, EventName.steerTempUnavailable), {}),
  'button_cancel': (STOPPED, (*PCM, EventName.buttonCancel), {}),
  'door': (cs_of(0., standstill=True, door=True), PCM, {}),
  'belt': (cs_of(0., standstill=True, belt=True), PCM, {}),
  'reverse': (cs_of(0., standstill=True, gear='reverse'), PCM, {}),
  'park': (cs_of(0., standstill=True, gear='park'), PCM, {}),
  'main_off': (cs_of(0., standstill=True, main=False), PCM, {}),
  'can_timeout': (cs_of(0., standstill=True, canTimeout=True), PCM, {}),
  'steer_fault': (cs_of(0., standstill=True, steerFaultTemporary=True), PCM, {}),
  'acc_fault': (cs_of(0., standstill=True, accFaulted=True), PCM, {}),
  'long': (STOPPED, PCM, {'long': True}),
  'other_panda': (STOPPED, PCM, {'serial': 'another-panda'}),
  'rx_invalid': (STOPPED, PCM, {'rx_invalid': True}),
  'can_invalid': (cs_with(canValid=False), PCM, {}),
  'steer_fault_permanent': (cs_of(0., standstill=True, steerFaultPermanent=True), PCM, {}),
  'long_allowed': (STOPPED, PCM, {'long_allowed': True}),
  'pandas_heartbeat_lost': (STOPPED, PCM, {'pandas_heartbeat_lost': True}),
  'pandas_blocking_fault': (STOPPED, PCM, {'pandas_faults': ('relayMalfunction',)}),
}


@pytest.mark.parametrize('case', sorted(NEGATIVES))
def test_a_race_refusal_with_anything_else_wrong_still_resets(case):
  """Never held by the retention: card resets exactly as it did before it."""
  cs, events, extra = NEGATIVES[case]
  phases = WARM + [(1, cs, True, (False, False), ('now', True, False), events, extra),
                   (9, cs, True, (False, False), None, events)]
  logs = []
  for enabled in (True, False):
    w = World(ti_re_cp())
    with retention_results(enabled) as held:
      cleared = w.run(phases)
    assert not any(held), case
    assert cleared and w.f.failed, case
    logs.append(w.log)
  assert logs[0] == logs[1], case


# Leaving the stop inside the race window. What zr's own selfdrived publishes from the step the driver does it
# (logs/tools/zr/fu/f2_sd: the real SelfdriveD over 52--5's lateral-only stop 12:28:38.661 with the carState edited and
# the race refusal as the newest wire): N and R the axis 'none', acknowledged, with wrongGear (and reverseGear); a door
# 'none' with doorOpen; the belt seatbeltNotLatched with 'none' (the order where selfdrived has not seen the race refusal
# yet) or 'availabilityPause', still acknowledged, while it is the newest wire and 'none' after pandad's next one
# ('belt_paused'); P 'availabilityPause', unacknowledged, for as long as the car is in P.
EXITS = {
  'reverse': (cs_of(0., standstill=True, brake=True, gear='reverse'), (*PCM, EventName.wrongGear, EventName.reverseGear),
              {}, {}),
  'neutral': (cs_of(0., standstill=True, brake=True, gear='neutral'), (*PCM, EventName.wrongGear), {}, {}),
  'door': (cs_of(0., standstill=True, brake=True, door=True), (*PCM, EventName.doorOpen), {}, {}),
  'belt': (cs_of(0., standstill=True, brake=True, belt=True), (*PCM, EventName.seatbeltNotLatched), {}, {}),
  'belt_paused': (cs_of(0., standstill=True, brake=True, belt=True), (*PCM, EventName.seatbeltNotLatched),
                  {'faultReason': 'availabilityPause'}, {}),
  'park': (cs_of(0., standstill=True, brake=True, gear='park'), (*PCM, EventName.wrongGear),
           {'faultReason': 'availabilityPause', 'nativeAcknowledged': False},
           {'faultReason': 'availabilityPause', 'nativeAcknowledged': False}),
}
BACK_IN_D = cs_of(0., standstill=True, brake=True)


def leave_the_stop(what, after_ms, *, race=True, extra_events=()):
  """Lateral-only steering into a stop whose race refusal (rq1 ok0, stamped at card's first standstill carState) stays the
  newest wire for 100 ms (pandad's next wire, rq0 ok0, then every 100 ms); `after_ms` after the stop the driver leaves it
  with what selfdrived publishes then (EXITS); 1 s later back in D (doors shut, belt latched) and the pull-away.
  Returns (the world, the steps that would clear the latch, the frames the retention held)."""
  cs_after, events_after, axis_race, axis_later = EXITS[what]
  events_after = (*events_after, *extra_events)
  w = World(ti_re_cp())
  w.run(WARM)
  k = after_ms // 10
  cleared = []
  with retention_results() as held:
    cleared += w.run([(1, STOPPED, True, (False, False), ('now', True, False) if race else None, PCM, {})])
    if k > 1:
      cleared += w.run([(min(k, 10) - 1, STOPPED, True, (False, False), None, PCM)])
    w.axis_fields = axis_race if race else axis_later
    if k < 10:
      cleared += w.run([(10 - k, cs_after, True, (False, False), None, events_after)])
    w.axis_fields = axis_later if k < 10 else {}
    cleared += w.run([(1, cs_after if k < 10 else STOPPED, True, (False, False), ('now', False, False),
                       events_after if k < 10 else PCM, {})])
    if k > 10:
      cleared += w.run([(k - 10, STOPPED, True, (False, False), (False, False), PCM)])
    w.axis_fields = axis_later
    cleared += w.run([(100, cs_after, True, (False, False), (False, False), events_after)])
    w.axis_fields = {}
    cleared += w.run([(20, BACK_IN_D, True, (False, False), (False, False), PCM),
                      (5, PULL, True, 'follow', None, PCM),
                      (30, PULL2, True, 'follow', (True, True), PCM)])
  return w, cleared, sum(held)


@pytest.mark.parametrize('after_ms', (10, 20, 50, 90))
@pytest.mark.parametrize('what', ('neutral', 'reverse', 'door', 'belt'))
def test_leaving_the_stop_inside_the_race_window_keeps_the_latch(what, after_ms):
  """N or R (a 3-point turn), a door or the belt while the stop's race refusal is the newest wire: the latch is kept and
  the pull-away in D is granted (zs-final-realworld-1/test_zsfrw_shift.py: 15/15 reset at 20-90 ms before)."""
  w, cleared, held = leave_the_stop(what, after_ms)
  assert cleared == [] and not w.f.failed, (what, after_ms, cleared[:2])
  assert held >= 9 and w.f.lateral_only_baseline  # the refusal held while it was the newest wire; granted again


@pytest.mark.parametrize('after_ms', (120, 300))
@pytest.mark.parametrize('what', ('neutral', 'reverse', 'door', 'belt'))
def test_leaving_the_stop_after_pandads_next_wire_keeps_the_latch_as_before(what, after_ms):
  w, cleared, _ = leave_the_stop(what, after_ms)
  assert cleared == [] and not w.f.failed and w.f.lateral_only_baseline


@pytest.mark.parametrize('what', ('neutral', 'reverse', 'door', 'belt'))
def test_leaving_the_stop_without_the_race_keeps_the_latch_as_before(what):
  w, cleared, held = leave_the_stop(what, 20, race=False)
  assert cleared == [] and not w.f.failed and held == 0 and w.f.lateral_only_baseline


def test_a_three_point_turn_keeps_the_latch():
  # lateral-only into a stop, D -> R 40 ms later (the race refusal still the newest wire), backing up, stopping in R,
  # D again and the pull-away: steering is granted at the first motion in D, the latch never reset
  cs_r, events_r, axis_race, _ = EXITS['reverse']
  w = World(ti_re_cp())
  w.run(WARM)
  backing = cs_of(0.8, gear='reverse')
  with retention_results() as held:
    cleared = w.run([(1, STOPPED, True, (False, False), ('now', True, False), PCM, {}),
                     (3, STOPPED, True, (False, False), None, PCM)])
    w.axis_fields = axis_race
    cleared += w.run([(6, cs_r, True, (False, False), None, events_r)])
    cleared += w.run([(1, cs_r, True, (False, False), ('now', False, False), events_r, {}),
                      (50, cs_r, True, (False, False), (False, False), events_r),
                      (200, backing, True, (False, False), (False, False), events_r),
                      (50, cs_r, True, (False, False), (False, False), events_r),
                      (30, BACK_IN_D, True, (False, False), (False, False), PCM),
                      (5, PULL, True, 'follow', None, PCM),
                      (30, PULL2, True, 'follow', (True, True), PCM)])
  assert cleared == [] and not w.f.failed and w.f.lateral_only_baseline
  assert 0 < sum(held) <= 10  # only the race refusal's own lifetime


@pytest.mark.parametrize('after_ms', (10, 50, 90))
def test_the_belt_with_selfdrived_paused_is_kept_by_doms_ordinary_warning_retention(after_ms):
  """selfdrived pausing for the belt while the race refusal is its newest wire (the other order): this retention holds only
  the frames before the belt (the axis paused is not 'none'); Dom's _ordinary_warning_intent_current keeps the latch
  through the rest, as at bdce8bc75 (logs/tools/zr/fu/f2/negctl_f2.txt)."""
  w, cleared, held = leave_the_stop('belt_paused', after_ms)
  assert cleared == [] and not w.f.failed and w.f.lateral_only_baseline
  assert held == after_ms // 10


@pytest.mark.parametrize('race', (True, False))
@pytest.mark.parametrize('after_ms', (20, 300))
def test_park_still_drops_the_latch(race, after_ms):
  """P is not held: Dom's AOL ends the latch in P (selfdrived's axis is unacknowledged there), with or without the race,
  at any timing, as at 346cc9ab0 (logs/tools/zr/fu/f2/realaxis_base.txt)."""
  w, cleared, held = leave_the_stop('park', after_ms, race=race)
  assert cleared and w.f.failed
  assert held <= after_ms // 10  # nothing held once in P


@pytest.mark.parametrize('extra', (EventName.canBusMissing, EventName.steerTempUnavailable, EventName.buttonCancel,
                                   EventName.parkBrake, EventName.commIssue))
def test_leaving_the_stop_with_anything_else_wrong_still_resets(extra):
  w, cleared, _ = leave_the_stop('reverse', 20, extra_events=(extra,))
  assert cleared and w.f.failed, extra


def left_at(probe, cs, stamp, now, events=PCM, axis_fields=None):
  """The retention called directly at a stop the driver has left: the newest wire refuses lateral, stamped `stamp`."""
  probe.wire = Wire(stamp, True, False)
  probe.axis = (now, False, False)
  probe.axis_fields = axis_fields or {}
  sm, _ = probe.sm(events)
  return mazda_aol.retain_standstill_refusal(probe.f, sm, probe.cp, cs.as_reader(), sm['aolAxisState'], now,
                                             current=True, continuity=True, latched=True, producer=PRODUCER)


def test_only_the_stops_own_race_refusal_is_held_once_the_driver_left():
  # The stop comes after a short creep, 150 ms after pandad's last wire, so no stamp tried is a wire card has met: such a
  # wire ends the call before its stamp is looked at (with the stop on pandad's grid the -60 ms stamp was the last WARM
  # wire's, and the lower bound went untested).
  cp = ti_re_cp()
  neutral, events = EXITS['neutral'][:2]
  for offset_ms, held in ((-50, True), (-40, True), (0, True), (50, True), (-51, False), (-60, False), (-70, False),
                          (51, False), (60, False)):
    probe = World(cp)
    probe.run(WARM + [(9, cs_of(1.0), True, 'follow', None, PCM), (1, STOPPED, True, (False, False), None, PCM)])
    stop = probe.t
    probe.t += 7 * STEP  # after every stamp tried
    stamp = stop + offset_ms * MS
    assert stamp != getattr(probe.f, 'mazda_other_wire_ns', None), offset_ms
    assert left_at(probe, neutral, stamp, probe.t, events) is held, offset_ms
    # in D with the doors shut and the belt latched the stop's window is as before: from 50 ms before it to its motion
    assert left_at(probe, STOPPED, stamp, probe.t) is (offset_ms >= -50), offset_ms


@pytest.mark.parametrize('case', ('began_in_neutral', 'began_with_the_door_open', 'began_unbelted', 'unknown_gear',
                                  'events_in_d', 'pause_in_d'))
def test_what_leaving_the_stop_does_not_cover(case):
  """A stop that did not begin in D with the doors shut and the belt latched, a gear other than N or R, and the exit's
  events or availability pause while the car is in D with everything shut: as before, not held."""
  probe = World(ti_re_cp())
  onset = {'began_in_neutral': cs_of(0., standstill=True, brake=True, gear='neutral'),
           'began_with_the_door_open': cs_of(0., standstill=True, brake=True, door=True),
           'began_unbelted': cs_of(0., standstill=True, brake=True, belt=True)}.get(case, STOPPED)
  probe.run(WARM + [(1, onset, True, (False, False), None, PCM)])
  stop = probe.t
  probe.t += 2 * STEP
  cs, events, fields = {
    'began_in_neutral': (EXITS['neutral'][0], EXITS['neutral'][1], None),
    'began_with_the_door_open': (EXITS['door'][0], EXITS['door'][1], None),
    'began_unbelted': (EXITS['belt'][0], EXITS['belt'][1], None),
    'unknown_gear': (cs_of(0., standstill=True, brake=True, gear='unknown'), (*PCM, EventName.wrongGear), None),
    'events_in_d': (STOPPED, (*PCM, EventName.wrongGear), None),
    'pause_in_d': (STOPPED, PCM, {'faultReason': 'availabilityPause'}),
  }[case]
  assert left_at(probe, cs, stop, probe.t, events, fields) is False, case


def race_retained(*, cs=STOPPED, axis=None, feedback=None, flags=None, events_age_ns=0, axis_source_age_ns=0,
                  wire_age_ns=5 * MS, **wire):
  """The retention called directly at the stop-instant race (lateral-only steering into a stop; at the first standstill
  carState the axis is withdrawn and the newest wire refuses lateral, stamped 5 ms before) with one thing changed: the
  carState, axis fields, feedback fields, the call's flags, the events', the axis source's or the wire's age, or the wire."""
  w = World(ti_re_cp())
  w.run(WARM)
  w.t += STEP
  w.seq += 1
  w.axis = (w.t, False, False)
  w.wire = Wire(**{'stamp': w.t - wire_age_ns, 'requested': True, 'allowed': False, **wire})
  sm, _ = w.sm(PCM)
  state = sm['aolAxisState']
  if axis or axis_source_age_ns:
    builder = state.as_builder()
    for name, value in (axis or {}).items():
      setattr(builder, name, value)
    if axis_source_age_ns:
      builder.sourceCarStateMonoTime = w.t - axis_source_age_ns
    state = builder.as_reader()
  if events_age_ns:
    sm.logMonoTime['onroadEvents'] = w.t - events_age_ns
  for name, value in (feedback or {}).items():
    setattr(w.f, name, value)
  call = {'current': True, 'continuity': True, 'latched': True, 'producer': PRODUCER, **(flags or {})}
  return mazda_aol.retain_standstill_refusal(w.f, sm, w.cp, cs.as_reader(), state, w.t, **call)


GUARDS = {
  'axis not current': {'flags': {'current': False}},
  'axis sequence not continuous': {'flags': {'continuity': False}},
  'latch not held': {'flags': {'latched': False}},
  'feedback failed': {'feedback': {'failed': True}},
  'feedback paused': {'feedback': {'paused': True}},
  'feedback pending event': {'feedback': {'pending_event': NOW}},
  'feedback retaining': {'feedback': {'retention_started_ns': NOW}},
  'feedback retaining a source': {'feedback': {'source_retention_started_ns': NOW}},
  'feedback LONG cancel': {'feedback': {'longitudinal_cancel_ns': NOW}},
  'carState canValid false': {'cs': cs_with(canValid=False)},
  'steerFaultPermanent': {'cs': cs_with(steerFaultPermanent=True)},
  'cruise engaged': {'cs': cs_with(cruise_enabled=True)},
  'axis session differs': {'axis': {'sessionId': 'another-axis', 'faultSessionId': 'another-axis'}},
  'producer differs': {'flags': {'producer': 'another-card'}},
  'axis producer differs': {'axis': {'intentProducerSessionId': 'another-card'}},
  'intent epoch differs from the last signature': {'axis': {'intentIntegrityEpoch': 2}},
  'axis fault critical': {'axis': {'faultReason': 'critical'}},
  'axis availability pause': {'axis': {'faultReason': 'availabilityPause'}},
  'axis not acknowledged': {'axis': {'nativeAcknowledged': False}},
  'axis lateral active one axis lifetime after the wire': {'axis': {'lateralActive': True}, 'wire_age_ns': 35 * MS},
  'axis LONG desired': {'axis': {'desiredLongitudinal': True}},
  'axis LONG active': {'axis': {'longitudinalActive': True}},
  'axis source older than AXIS_MAX_AGE_NS': {'axis_source_age_ns': AXIS_MAX_AGE_NS + 1},
  'onroadEvents older than 1.5 s': {'events_age_ns': 1_500_000_001},
  'wire LONG allowed': {'long_allowed': True},
  'wire LONG requested': {'long': True},
  'wire lateral allowed': {'allowed': True},
  'pandaStates heartbeat lost': {'pandas_heartbeat_lost': True},
  'pandaStates blocking fault': {'pandas_faults': ('relayMalfunction',)},
}


def test_the_race_alone_is_retained_by_the_direct_call():
  assert race_retained() is True
  # selfdrived's axis may still show the grant before the refusal for one axis lifetime after the wire
  assert race_retained(axis={'lateralActive': True}, wire_age_ns=AXIS_MAX_AGE_NS) is True
  assert race_retained(axis={'lateralActive': True}, wire_age_ns=AXIS_MAX_AGE_NS + MS) is False


@pytest.mark.parametrize('guard', GUARDS)
def test_each_guard_alone_stops_the_retention(guard):
  """Each condition alone makes the race refusal an ordinary one (card's own path decides, which resets the latch): a
  later edit that drops any of them fails here."""
  assert race_retained(**GUARDS[guard]) is False, guard


def test_a_refusal_while_creeping_without_a_stop_is_left_to_doms_stop_retention():
  # unchanged from caa35bfac: with no stop in the last 200 ms this retention returns at once (as at speed); Dom's
  # _angle_stop_intent_current holds the refusal below 3 m/s with a lateral baseline
  w = World(ti_re_cp())
  with retention_results() as held:
    assert w.run(WARM + [(30, cs_of(1.5), True, 'follow', (True, False), PCM)]) == []
  assert not any(held)


def retained(probe, cs, stamp, now, *, desired=False):
  probe.wire = Wire(stamp, True, False)
  probe.axis = (now, desired, False)
  sm, _ = probe.sm(PCM)
  return mazda_aol.retain_standstill_refusal(probe.f, sm, probe.cp, cs.as_reader(), sm['aolAxisState'], now,
                                             current=True, continuity=True, latched=True, producer=PRODUCER)


def test_the_refusal_must_be_stamped_from_50_ms_before_the_stop_until_the_first_motion():
  cp = ti_re_cp()
  assert mazda_aol.STANDSTILL_REFUSAL_LEAD_NS == 50 * MS
  for lead, held in ((50, True), (60, False)):
    probe = World(cp)
    probe.run(WARM)
    first_standstill = probe.t + STEP
    assert retained(probe, STOPPED, first_standstill - lead * MS, first_standstill) is held, lead
  # after a stop: a wire stamped at or after the first moving carState was produced after the panda saw the motion; below
  # 3 m/s it is held only while it is at most 50 ms old (the panda may have seen a next stop first)
  probe = World(cp)
  probe.run(WARM + [(20, STOPPED, True, (False, False), (False, False), PCM)])
  moved = probe.t + STEP
  assert retained(probe, PULL, moved - 10 * MS, moved, desired=True)
  assert retained(probe, PULL, moved, moved, desired=True)
  assert not retained(probe, PULL, moved, moved + 60 * MS, desired=True)
  # and from 200 ms after the motion the stop's refusal is not looked at any more
  later = moved + mazda_aol.STANDSTILL_REFUSAL_AFTER_MOTION_NS
  assert retained(probe, PULL2, later - 100 * MS, later, desired=True) is False
  assert not retained(probe, PULL2, moved - 10 * MS, later + STEP, desired=True)


def test_an_earlier_stop_holds_only_refusals_stamped_before_its_motion():
  # stop A (50 ms), 60 ms of motion, then stop B: at B's first standstill carState a refusal stamped during A is still A's
  # (an earlier stop whose motion began less than 200 ms ago); one stamped after A's motion and more than 50 ms before B
  # was produced while the panda saw the car moving: never held; within B's 50 ms lead it is B's own race
  probe = World(ti_re_cp())
  probe.run(WARM + [(5, STOPPED, True, (False, False), (False, False), PCM), (6, PULL, True, 'follow', None, PCM)])
  a_stop, a_moved, b_stop = probe.t - 100 * MS, probe.t - 50 * MS, probe.t + STEP
  # (stamps off pandad's 100 ms grid: a stamp names one wire, and the stop's own rq0 wire at a_moved - 10 ms was seen)
  for stamp, held in ((a_stop - 10 * MS, True), (a_moved - 15 * MS, True), (a_moved, False), (a_moved + 5 * MS, False),
                      (b_stop - 50 * MS, True)):
    assert retained(probe, STOPPED, stamp, b_stop) is held, (stamp - a_stop) // MS


def test_a_wire_without_the_panda_inventory_is_never_held():
  # the pre-inventory wire carries no panda slots: never held, even with card's last healthy inventory empty as well
  assert race_retained(inventory=False, feedback={'healthy_inventory': (SERIAL, ())}) is False


def test_the_after_motion_bound_is_one_wire_lifetime():
  assert mazda_aol.STANDSTILL_REFUSAL_AFTER_MOTION_NS == SAFETY_MAX_AGE_NS


def test_frames_at_speed_return_after_the_bookkeeping():
  # card calls it on nearly every Mazda frame: moving and no stop in the last 200 ms, nothing but the bookkeeping runs
  w = World(ti_re_cp())
  w.run(WARM)
  sm, _ = w.sm(PCM)
  with patch.object(mazda_aol, 'ti_re_qualified', side_effect=AssertionError('evaluated at speed')):
    assert not mazda_aol.retain_standstill_refusal(w.f, sm, w.cp, MOVING.as_reader(), sm['aolAxisState'], w.t,
                                                   current=True, continuity=True, latched=True, producer=PRODUCER)
  assert getattr(w.f, 'mazda_standstill_ns', 0) == 0


@contextmanager
def retention_calls():
  """What the retention itself calls, counted only inside it: the wire decode, the CarParams check, the full validation
  (observe calls the same validation for itself)."""
  counts, inside = Counter(), [False]
  original = mazda_aol.retain_standstill_refusal

  def retention(*args, **kwargs):
    inside[0] = True
    try:
      return original(*args, **kwargs)
    finally:
      inside[0] = False

  def counted(name, fn):
    def wrapper(*args, **kwargs):
      counts[name] += inside[0]
      return fn(*args, **kwargs)
    return wrapper
  with patch.object(mazda_aol, 'retain_standstill_refusal', retention), \
       patch.object(mazda_aol, 'decode_safety', counted('decode', getattr(mazda_aol, 'decode_safety', None)), create=True), \
       patch.object(mazda_aol, 'ti_re_qualified', counted('cp', mazda_aol.ti_re_qualified)), \
       patch.object(transport_pause, '_configured_transport_native',
                    counted('validate', transport_pause._configured_transport_native)):
    yield counts


@pytest.mark.parametrize('stop', ('lateral_only', 'engaged'))
def test_a_stop_decodes_each_wire_once_and_validates_none_that_cannot_be_held(stop):
  """card calls the retention on every frame of a stop, about ten times per wire. At a lateral-only stop every wire after
  the withdrawal requests nothing, at an engaged stop each is granted and asks LONG: neither can be held, so each is
  decoded once and never reaches the CarParams check or the full validation (caf12f78e ran both on every frame of a
  lateral-only stop and the CarParams check on every frame of an engaged one)."""
  w = World(ti_re_cp())
  w.run(WARM)
  phase = ((200, STOPPED, True, (False, False), (False, False), PCM) if stop == 'lateral_only' else
           (200, cs_with(cruise_enabled=True), True, (True, True), (True, True), (), {'long': True, 'long_allowed': True}))
  with retention_calls() as counts, retention_results() as held:
    w.run([phase])
  assert len(held) == 200 and not any(held)
  assert counts['cp'] == 0 and counts['validate'] == 0, counts
  assert 0 < counts['decode'] <= 21, counts  # the newest wire when the stop began, then one every 100 ms


def test_the_race_still_takes_the_full_path_on_every_frame():
  w = World(ti_re_cp())
  with retention_calls() as counts, retention_results() as held:
    assert w.run(race_after_steering((False, False))) == []
  assert sum(held) >= 9 and counts['validate'] >= sum(held) and counts['cp'] >= sum(held)


@pytest.mark.parametrize('case', ['race_axis_still_asking', 'race_axis_withdrawn_first', 'main_press', *CHATTER])
def test_the_wire_stamp_shortcut_never_changes_an_answer(case):
  """The same steps with the remembered stamp forgotten before every call (each wire decoded on every frame)."""
  phases = SEQUENCES[case]() if case in SEQUENCES else chatter(*CHATTER[case])
  runs = []
  for forget in (False, True):
    original = mazda_aol.retain_standstill_refusal

    def retention(feedback, *args, _original=original, _forget=forget, **kwargs):
      if _forget:
        vars(feedback).pop('mazda_other_wire_ns', None)
      return _original(feedback, *args, **kwargs)
    w = World(ti_re_cp())
    with patch.object(mazda_aol, 'retain_standstill_refusal', retention), retention_results() as held:
      cleared = w.run(phases)
    runs.append((cleared, held, w.log, w.f.failed, w.f.lateral_only_baseline))
  assert runs[0] == runs[1]


def stock_cp():
  stock = CarInterface.get_params(CAR.MAZDA_CX9_2021, gen_empty_fingerprint(), [], False, False, False)
  stock.alternativeExperience = 32
  return stock


def other_brand_cp(brand):
  if brand == 'gm':
    from opendbc.car.gm.tests.test_bolt_volt_configurations import ordinary_params
    from opendbc.car.gm.values import CAR as GM
    cp = ordinary_params(GM.CHEVROLET_VOLT_ASCM, alpha=True, sascm=True, radar=True)
  else:
    from opendbc.car.subaru.interface import CarInterface as SubaruInterface
    from opendbc.car.subaru.values import CAR as SUBARU
    cp = SubaruInterface.get_params(SUBARU.SUBARU_IMPREZA, gen_empty_fingerprint(), [], False, False, False)
  cp.alternativeExperience = 32
  return cp


SEQUENCES = {
  'race_axis_still_asking': lambda: race_after_steering((True, True)),
  'race_axis_withdrawn_first': lambda: race_after_steering((False, False)),
  'main_press': lambda: MAIN_PRESS + AFTER_PRESS,
}


@pytest.mark.parametrize('sequence', sorted(SEQUENCES))
@pytest.mark.parametrize('car', ('param0', 'gm', 'subaru'))
def test_other_cars_behave_as_before(car, sequence):
  """param 0 and other brands: every step exactly as with the Mazda retention switched off (caa35bfac's behaviour)."""
  cp = stock_cp() if car == 'param0' else other_brand_cp(car)
  runs = []
  for enabled in (True, False):
    w = World(cp)
    with retention_results(enabled) as held:
      w.run(SEQUENCES[sequence]())
    assert not any(held)
    assert bool(held) is (car == 'param0')  # only a Mazda reaches the call site
    runs.append((w.log, w.f.failed, w.f.paused, w.f.lateral_only_baseline, w.f.session, w.f.signature))
  assert runs[0] == runs[1]


class Pipeline:
  """card.py's per-frame order for the Mazda intent: the transport feedback, the native observation and rejection, then
  the intent with the fault and the rejection (test_main_startup.Card plus TransportPauseFeedback)."""
  def __init__(self, cp):
    self.world = World(cp)
    self.intent = MazdaStockCardIntent(cp, AolSettings(True, 0., 0, 0, (0, 0, 0), (0, 0, 0)))
    self.cleared = []

  def run(self, n, cs, *, axis, wire, events=PCM):
    w = self.world
    for _ in range(n):
      w.t += STEP
      latched = self.intent.allowed_latch
      a = axis(latched) if callable(axis) else axis
      if a is not None:
        w.seq += 1
        desired, active = a
        w.axis = (w.t, desired, desired and w.wire.requested and w.wire.allowed if active is None else active)
      if wire is not None and (w.t - NOW) % (100 * MS) == 0:
        rq, ok = wire(latched) if callable(wire) else wire
        w.wire = Wire(w.t, rq, ok)
      main_arm_ns = getattr(self.intent, 'main_arm_ns', 0) or self.intent.physical_arm_ns
      reset, rejected, lost = w.card(cs, latched, events, main_arm_ns=main_arm_ns)
      self.intent.update(cs.as_reader(), fault_active=True if (reset or lost) else None, now_ns=w.t,
                         native_rejection_ns=w.wire.stamp if rejected else 0)
      if latched and not self.intent.allowed_latch:
        self.cleared.append((w.t, self.intent.latch_clear_reason))
    return self.intent.allowed_latch


def test_card_pipeline_main_press_at_a_standstill_then_a_stop_and_the_pull_away():
  card = Pipeline(ti_re_cp())
  stopped = cs_of(0., standstill=True, brake=True)
  off = cs_of(0., standstill=True, brake=True, main=False)
  # MAIN on at a standstill (the startup arm waits for motion), then off and on again: the driver's press
  assert not card.run(30, stopped, axis=(False, False), wire=(False, False))
  assert not card.run(30, off, axis=(False, False), wire=(False, False), events=(EventName.wrongCarMode,))
  # the press: selfdrived asks for 300 ms (its gate's arm window), the panda acknowledges its pending grant and
  # refuses (standstill)
  assert card.run(30, stopped, axis=lambda latched: (latched, False), wire=lambda latched: (latched, False))
  assert card.intent.physical_arm_ns
  assert card.world.wire.requested and not card.world.wire.allowed
  # then the 5 s stop with nothing requested, and the pull-away: granted at the motion, the latch kept throughout
  assert card.run(500, stopped, axis=(False, False), wire=(False, False))
  assert card.run(5, PULL, axis=(True, None), wire=None)
  assert card.run(30, PULL2, axis=(True, None), wire=(True, True))
  assert card.world.axis[2] and card.cleared == []
  # before this change the acknowledgement refusals reset the fresh arm at the stop
  card = Pipeline(ti_re_cp())
  with retention_results(enabled=False):
    card.run(30, stopped, axis=(False, False), wire=(False, False))
    card.run(30, off, axis=(False, False), wire=(False, False), events=(EventName.wrongCarMode,))
    card.run(30, stopped, axis=lambda latched: (latched, False), wire=lambda latched: (latched, False))
  assert card.cleared and card.cleared[0][1] == 'disarming_fault'
