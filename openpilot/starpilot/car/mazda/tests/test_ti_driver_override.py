"""The Torque Interceptor's own driver override (TI_FEEDBACK STATE 2, DRIVER_OVER) at a crawl is a pause, not a loss
(starpilot/car/mazda/aol.ti_steer_pause in card's TransportPauseFeedback.observe; selfdrive_hooks.ti_driver_override).

A hard push on the wheel below about 25 mph (LKAS_BLOCK set) puts the TI in DRIVER_OVER, so carState.steerFaultTemporary
withdraws lateral; with the hands pressed at the onset no steerTempUnavailable* event explains it, and card reset the latch
as a lost transport: 5f--6 12-20 14:48:46.612 (D, 2.9 m/s, the brake held, 1.07 s pressed, 0.11 s relaxed), 54--15 12-18
12:35:48.918 (D, 0.39 m/s, 4.9 s), 5b--18 12-20 12:52:01.187 (R, 0.14 m/s, 2.2 s, then D). The TI returned to RUN after
0.5-4.9 s in all 8 logged overrides (logs/tools/zq-inv-holds/q5_driver_over.txt). Closed loop on the World harness of
test_standstill_refusal.py (the real TransportPauseFeedback.observe, the Mazda native rejection and missing-grant
observation as card.py runs them, selfdrived's axis every 10 ms, pandad's wire every 100 ms) plus card's disarming_fault
on the step's events; the scenarios are logs/tools/zq-inv-holds/q5_closed_loop.py's."""
import pytest
from opendbc.car import gen_empty_fingerprint, structs
from opendbc.car.mazda.interface import CarInterface
from opendbc.car.mazda.values import CAR
from openpilot.cereal import log
from openpilot.selfdrive.selfdrived.events import Events
from openpilot.starpilot.aol.intent import disarming_fault
from openpilot.cereal import messaging
from openpilot.starpilot.aol.wire import PandaSlot, SafetyState, encode_safety
from openpilot.starpilot.car.mazda.tests.test_standstill_refusal import (MS, PCM, PRODUCER, SESSION, STEP, Peers,
                                                                       World, cs_of, ti_re_cp)

EventName = log.OnroadEvent.EventName
PRESSED = {'steerFaultTemporary': True, 'steeringPressed': True, 'steeringTorque': 53.}
RELAXED = {'steerFaultTemporary': True, 'steeringPressed': False, 'steeringTorque': 3.}


def param0_cp():
  from unittest import mock
  with mock.patch('opendbc.car.mazda.interface.Params') as params:
    params.return_value.get_bool.side_effect = lambda key, *_: False
    cp = CarInterface.get_params(CAR.MAZDA_CX9_2021, gen_empty_fingerprint(), [], False, False, False)
  cp.alternativeExperience = 32
  cp.fingerprintSource = structs.CarParams.FingerprintSource.fw
  return cp


def raw_cs(v, **fields):
  cs = structs.CarState(gearShifter=fields.pop('gear', 'drive'), vEgo=v, **fields)
  cs.cruiseState.available = True
  return cs


class Run(World):
  """World plus card's disarming_fault (immediate disables, steerFaultPermanent) on every step, and onroadEvents published
  as selfdrived publishes it (selfdrived.py: when the event names change, or once a second), so selfdrived's axis carries
  the same faultEventMonoTime until then (the harness stamps a new events message on every step)."""
  def sm(self, events):
    names = tuple(events)
    if names != getattr(self, 'ev_names', None) or self.t - self.ev_stamp >= 1_000 * MS:
      self.ev_names, self.ev_stamp = names, self.t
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
    a.faultEventMonoTime = self.ev_stamp
    a.desiredLateral, a.lateralActive, a.nativeAcknowledged = desired, active, True
    a.mode = 'lateralOnly' if active else 'off'
    pandas = messaging.new_message('pandaStates', 1, valid=True, logMonoTime=w.stamp - 3 * MS)
    p = pandas.pandaStates[0]
    p.safetyModel, p.safetyParam, p.alternativeExperience = cfg.safetyModel, cfg.safetyParam, 32
    p.safetyRxChecksInvalid, p.heartbeatLost, p.faults = w.rx_invalid, w.pandas_heartbeat_lost, list(w.pandas_faults)
    built = Events()
    for name in events:
      built.add(name)
    msg = built.to_msg()
    onroad = messaging.new_message('onroadEvents', len(msg), valid=True, logMonoTime=self.ev_stamp)
    onroad.onroadEvents = msg
    return Peers([wire.as_reader(), axis.as_reader(), pandas.as_reader(), onroad.as_reader()]), native

  def card(self, cs, latched, events, main_arm_ns=0):
    reset, rejected, lost = super().card(cs, latched, events, main_arm_ns)
    built = Events()
    for name in events:
      built.add(name)
    fault = disarming_fault(built.to_msg(), cs.as_reader()) if latched else False
    self.faults.append(bool(fault))
    self.active_log.append(bool(self.axis[2]))
    return reset, rejected, lost

  def __post_init__(self):
    super().__post_init__()
    self.faults, self.active_log = [], []


def scenario(v, *, brake, gear='drive', pressed_s=1.07, relaxed_s=0.11, break_guard=None, cp=None, then_drive=False):
  cp = cp or ti_re_cp()
  w = Run(cp)
  brk = (EventName.pedalPressed,) if brake else ()
  gear_ev = (EventName.wrongGear, EventName.reverseGear) if gear == 'reverse' else ()
  base = cs_of(v, brake=brake, gear=gear)
  steer = (True, True) if gear == 'drive' else (False, False)
  steer_n = (True, None) if gear == 'drive' else (False, False)
  phases = [
    (5, cs_of(v, brake=brake), False, (False, False), (False, False), PCM + brk),
    (10, cs_of(v, brake=brake), True, (True, False), (False, False), PCM + brk),
    (100, cs_of(v, brake=brake), True, (True, None), (True, True), PCM + brk),
  ]
  if gear != 'drive':
    phases.append((50, base, True, (False, False), (False, False), PCM + brk + gear_ev))
  over_ev = PCM + brk + gear_ev + (EventName.steerOverride,)
  phases.append((20, cs_of(v, brake=brake, gear=gear, steeringPressed=True, steeringTorque=30.), True, steer_n,
                 (True, True) if gear == 'drive' else (False, False), over_ev))
  extra, wire, cs_over = {}, (False, False), cs_of(v, brake=brake, gear=gear, **PRESSED)
  if break_guard == 'refused':
    wire = ('now', True, False)
  elif break_guard == 'rx_invalid':
    extra = {'rx_invalid': True}
  elif break_guard == 'heartbeat_lost':
    extra = {'pandas_heartbeat_lost': True}
  elif break_guard == 'can_invalid':
    cs_over = raw_cs(v, canValid=False, brakePressed=brake, gear=gear, **PRESSED)
  elif break_guard == 'steer_permanent':
    cs_over = cs_of(v, brake=brake, gear=gear, steerFaultPermanent=True, **PRESSED)
  elif break_guard == 'acc_faulted':
    cs_over = cs_of(v, brake=brake, gear=gear, accFaulted=True, **PRESSED)
  elif break_guard == 'controls_mismatch':
    over_ev = over_ev + (EventName.controlsMismatch,)
  onset_step = len(w.log) + sum(p[0] for p in phases)
  phases += [
    (1, cs_over, True, steer, None, over_ev, extra),                      # the axis of this step still active
    (int(round(pressed_s * 100)) - 1, cs_over, True, (False, False), wire, over_ev, extra),
    (int(round(relaxed_s * 100)), cs_of(v, brake=brake, gear=gear, **RELAXED), True, (False, False), (False, False),
     PCM + brk + gear_ev + (EventName.steerTempUnavailableSilent,)),
  ]
  return_step = onset_step + int(round(pressed_s * 100)) + int(round(relaxed_s * 100))
  if gear == 'drive':
    phases.append((60, base, True, 'follow', (True, True), PCM + brk))
  else:
    phases += [
      (50, base, True, (False, False), (False, False), PCM + brk + gear_ev),           # the TI back, still in R
      (30, cs_of(0., standstill=True, brake=True, gear=gear), True, (False, False), (False, False), PCM + brk + gear_ev),
      (30, cs_of(0., standstill=True, brake=True), True, (False, False), (False, False), PCM + (EventName.pedalPressed,)),
      (5, cs_of(0.27), True, 'follow', None, PCM),
      (55, cs_of(0.6), True, 'follow', (True, True), PCM),
    ]
  w.run(phases)
  clears = []
  for i, (outcome, fault) in enumerate(zip(w.log, w.faults, strict=True)):
    if any(outcome) or fault:
      why = [n for n, x in zip(('transport_reset', 'native_rejection', 'missing_grant'), outcome, strict=True) if x]
      if fault:
        why.append('disarming_fault')
      clears.append((round((i - onset_step) * STEP / 1e6), why))
  # lateral active again (the World's axis is active when desired and the newest wire grants), after the TI's return
  ret = return_step
  resumed = next((i - ret for i in range(ret, len(w.active_log)) if w.active_log[i]), None)
  return clears, return_step - onset_step, resumed, w




def kept(result):
  clears, _, _, _ = result
  return not clears


@pytest.mark.parametrize('shape', ('5f_6', '54_15', '5b_18', 'no_brake_5_mps'))
def test_the_override_keeps_the_latch_and_lateral_only_resumes_when_the_ti_is_back(shape):
  result = {'5f_6': lambda: scenario(2.9, brake=True),
            '54_15': lambda: scenario(0.4, brake=False, pressed_s=4.80, relaxed_s=0.12),
            '5b_18': lambda: scenario(0.14, brake=True, gear='reverse', pressed_s=2.19, relaxed_s=0.0),
            'no_brake_5_mps': lambda: scenario(5.0, brake=False)}[shape]()
  clears, back, resumed, _ = result
  assert kept(result), clears
  # in D lateral is active again within 100 ms of the TI's return; in R at the pull-away in D after the stop
  assert resumed is not None and (resumed * STEP <= 100 * MS if shape != '5b_18' else resumed * STEP <= 1_200 * MS), resumed


@pytest.mark.parametrize('guard', ('refused', 'rx_invalid', 'heartbeat_lost', 'can_invalid', 'steer_permanent',
                                   'acc_faulted', 'controls_mismatch'))
def test_every_genuine_fault_during_the_override_still_drops_the_latch(guard):
  clears, _, _, _ = scenario(2.9, brake=True, break_guard=guard)
  assert clears and 0 <= clears[0][0] <= 50, clears[:1]


def test_a_param_0_mazda_is_unchanged():
  # the stock GEN1 has no Torque Interceptor: its steer fault resets as before
  clears, _, _, _ = scenario(2.9, brake=True, cp=param0_cp())
  assert clears and clears[0][0] == 10 and 'transport_reset' in clears[0][1]


def test_the_pause_needs_the_ti_car_and_a_clean_car_state():
  from opendbc.car.mazda.stock_aol import ti_re_qualified
  from openpilot.starpilot.car.mazda.aol import ti_steer_pause
  cp = ti_re_cp()
  assert ti_re_qualified(cp, marked_only=True)
  assert ti_steer_pause(cp, cs_of(2.9, **PRESSED).as_reader())
  for bad in ({'canValid': False}, {'steerFaultPermanent': True}, {'accFaulted': True}):
    cs = cs_of(2.9, **PRESSED)
    for key, value in bad.items():
      setattr(cs, key, value)
    assert not ti_steer_pause(cp, cs.as_reader()), bad
  assert not ti_steer_pause(cp, cs_of(2.9).as_reader())  # no steer fault: nothing to pause
  assert not ti_steer_pause(param0_cp(), cs_of(2.9, **PRESSED).as_reader())


def test_the_relaxed_tail_of_the_override_is_silent_but_a_ti_fault_is_not():
  from types import SimpleNamespace as NS
  from openpilot.starpilot.car.mazda.selfdrive_hooks import MazdaSelfdrive
  hooks = MazdaSelfdrive(ti_re_cp(), NS(get_bool=lambda _: False))
  over = cs_of(2.9, **RELAXED)
  assert hooks.ti_driver_override(over.as_reader())
  fault = cs_of(2.9, **RELAXED)
  fault.carFaultedNonCritical = True  # the TI's own fault (carstate.ti_fault): steer_status' warning and its prompt
  assert not hooks.ti_driver_override(fault.as_reader())
  assert not hooks.ti_driver_override(cs_of(2.9).as_reader())
  assert not MazdaSelfdrive(param0_cp(), NS(get_bool=lambda _: False)).ti_driver_override(over.as_reader())


def armed_aol_block():
  """selfdrived.step's armed-AOL `if` (the one that adds steerTempUnavailableSilent and appends the WARNING type) as a
  function of (self, CS, intent): its condition and body run as selfdrived runs them, not read as text"""
  import ast
  from openpilot.selfdrive.selfdrived.events import ET
  from openpilot.starpilot.car.mazda.tests.test_selfdrive_wiring import _method, _run
  step, _ = _method('step')
  blocks = [node for node in ast.walk(step) if isinstance(node, ast.If) and 'intent.lateralArmed' in ast.unparse(node.test) and
            any(ast.unparse(call) == 'self.events.add(EventName.steerTempUnavailableSilent)'
                for call in ast.walk(node) if isinstance(call, ast.Call))]
  assert len(blocks) == 1, len(blocks)
  return _run([blocks[0]], ('self', 'CS', 'intent'), {'EventName': EventName, 'ET': ET})


def test_selfdrived_skips_its_armed_aol_prompt_only_for_the_tis_own_handover():
  # the TI's own handover (steerFaultTemporary, no TI fault: DRIVER_OVER or RAMP_DOWN) with an armed latch and relaxed
  # hands: no "Steering Assist Temporarily Unavailable" prompt and no WARNING type (5f--6 14:48:47.60, 54--15 12:35:53.55);
  # a TI fault (carFaultedNonCritical), param 0, every other car and the latch down behave as before
  from types import SimpleNamespace as NS
  from openpilot.selfdrive.selfdrived.events import ET
  from openpilot.starpilot.car.mazda.selfdrive_hooks import MazdaSelfdrive
  block = armed_aol_block()

  def run(cp, hooks, *, ti_fault=False, armed=True, **fields):
    drive = NS(aol_replay=True, CP=cp, mazda_hooks=hooks, events=Events(),
               state_machine=NS(current_alert_types=[ET.PERMANENT]))
    cs = cs_of(2.9, **{**RELAXED, **fields})
    cs.carFaultedNonCritical = ti_fault
    block(drive, cs.as_reader(), NS(lateralArmed=armed))
    added = EventName.steerTempUnavailableSilent in drive.events.names
    assert added is (ET.WARNING in drive.state_machine.current_alert_types)
    return added
  params = NS(get_bool=lambda _: False)
  ti, p0 = ti_re_cp(), param0_cp()
  ti_hooks, p0_hooks = MazdaSelfdrive(ti, params), MazdaSelfdrive(p0, params)
  assert not run(ti, ti_hooks)                         # the driver's own push on the TI car: silent
  assert run(ti, ti_hooks, ti_fault=True)              # a TI fault keeps it (under steer_status' warning)
  assert run(p0, p0_hooks)                             # the stock GEN1 has no TI: as before
  assert run(ti, None)                                 # no Mazda hooks (another brand's selfdrived): as before
  assert not run(ti, ti_hooks, ti_fault=True, armed=False)
  assert not run(ti, ti_hooks, ti_fault=True, steeringPressed=True)  # hands on the wheel: Dom's override policy
  assert not run(ti, ti_hooks, ti_fault=True, steerFaultPermanent=True)
