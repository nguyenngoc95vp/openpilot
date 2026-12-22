"""Rolling back in D after R or a stop in N (stock_aol.after_reverse): the TI + radar emulation car's lateral-only gate
(selfdrive_hooks.LateralOnlyGate), card's copy of it (stock_aol.TiReLateralOnlyHold) and the startup arm
(stock_intent._ti_re_startup) withhold from a carState in R, or in N at a standstill, until a carState in D at a
standstill. A shift through N made while rolling forward sets nothing.

The wheel speeds and ENGINE_DATA have no sign, so the owner's R -> N -> D while still rolling back read as moving in D:
55--0 12-18 19:44:46.140, 0.81 m/s for 0.78 s, then 0.30 s of ENGINE_DATA standstill, then forward; 22 such rolls in
the rlogs (logs/tools/zq-inv-rollback/rd_rolls.txt), each with an ENGINE_DATA standstill of 0.31-1.51 s before the car
rolled forward and vEgo at 0.06-0.12 m/s there (never 0)."""
from types import SimpleNamespace as NS

import pytest
from opendbc.car.mazda.stock_aol import TiReLateralOnlyHold, after_reverse
from openpilot.starpilot.car.mazda.selfdrive_hooks import LateralOnlyGate, MazdaSelfdrive
from openpilot.starpilot.car.mazda.tests.test_lateral_only import decide, selfdrived, stock_cp
from openpilot.starpilot.car.mazda.tests.test_main_startup import Card, driving, ti_re_cp

MS = 1_000_000


def state(v, gear='drive', *, wheels=None, **fields):
  """v is ENGINE_DATA's speed (0: carState.standstill); `wheels` the unsigned wheel speeds' vEgo when it differs"""
  cs = driving(v if wheels is None else wheels, standstill=v == 0., **fields)
  cs.gearShifter = gear
  return cs


# the owner's R -> N -> D at a drive start, as 55--0 logged it at 10 ms: backing out, braking in R, N and D while still
# rolling back (vEgo from the unsigned wheels), the ENGINE_DATA standstill (the wheels still at 0.1 m/s), then forward
ROLL_BACK = ([state(1.2, 'reverse')] * 30 + [state(0.8, 'reverse')] * 10 + [state(0.8, 'neutral')] * 3 +
             [state(0.75)] * 78)
REVERSAL = [state(0., wheels=0.1)] * 30
FORWARD = [state(0.3), state(0.5), state(0.7)] * 20


def test_the_rule():
  r, n, d, p, unknown = 'reverse', 'neutral', 'drive', 'park', 'unknown'
  held = False
  for gear, v, expect in ((d, 1., False), (r, 1., True), (d, 0.8, True), (n, 0.8, True), (d, 0.5, True), (p, 0., True),
                          (unknown, 0.5, True), (d, 0., False), (d, 0.3, False), (n, 0., True), (d, 0., False),
                          (p, 0., False), (d, 0.4, False), (unknown, 0., False),
                          # N while rolling sets nothing (a shift through N made rolling forward); at a standstill it does
                          (n, 1.5, False), (d, 1.5, False), (n, 30., False), (d, 30., False), (n, 0., True),
                          (n, 0.4, True), (d, 0.4, True), (d, 0., False)):
    reader = state(v, gear).as_reader()
    held = after_reverse(held, reader.gearShifter, reader)
    assert held is expect, (gear, v)
  # vEgo above 0 at the ENGINE_DATA standstill does not keep it: carState.standstill decides, as the panda's
  reader = state(0., wheels=0.12).as_reader()
  assert not after_reverse(True, reader.gearShifter, reader)


def test_gate_withholds_the_whole_backward_roll_and_opens_at_the_first_forward_roll():
  gate = LateralOnlyGate()
  now = 10_000 * MS
  for cs in ROLL_BACK:
    now += 10 * MS
    assert gate.update(cs.as_reader(), active=False, armed=True, now_ns=now) and gate.paused
  for cs in REVERSAL:
    now += 10 * MS
    assert gate.update(cs.as_reader(), active=False, armed=True, now_ns=now)
  now += 10 * MS
  assert not gate.update(FORWARD[0].as_reader(), active=False, armed=True, now_ns=now)  # the first forward roll
  # engaged steering is never gated, rolling back included
  gate = LateralOnlyGate()
  for cs in ROLL_BACK:
    now += 10 * MS
    assert not gate.update(cs.as_reader(), active=True, armed=True, now_ns=now)
  assert gate.paused


def test_an_arm_while_rolling_back_opens_no_window():
  # a MAIN press (the latch rising) while rolling back in D after R: no 300 ms of requests, and none at the stop after
  gate = LateralOnlyGate()
  now = 10_000 * MS
  gate.update(state(1.0, 'reverse').as_reader(), active=False, armed=False, now_ns=now)
  assert gate.update(state(0.7).as_reader(), active=False, armed=True, now_ns=now + 10 * MS)
  assert gate.arm_ns == 0
  assert gate.update(state(0.).as_reader(), active=False, armed=True, now_ns=now + 100 * MS)


@pytest.mark.parametrize('shape', ('r_d_at_a_standstill', 'n_at_a_red_light', 'p_d', 'drive_only'))
def test_ordinary_starts_are_not_held(shape):
  # the ordinary starts: the shift into D is made at a standstill, so the first forward roll steers as before
  gears = {'r_d_at_a_standstill': ('reverse', 'drive'), 'n_at_a_red_light': ('neutral', 'drive'),
           'p_d': ('park', 'drive'), 'drive_only': ('drive',)}[shape]
  gate, hold = LateralOnlyGate(), TiReLateralOnlyHold()
  now = 10_000 * MS
  for gear in gears:
    for _ in range(20):
      now += 10 * MS
      gate.update(state(0., gear).as_reader(), active=False, armed=True, now_ns=now)
      hold.update(state(0., gear).as_reader())
  now += 10 * MS
  assert not gate.update(state(0.3).as_reader(), active=False, armed=True, now_ns=now)
  assert not hold.update(state(0.3).as_reader()) and not hold.after_reverse


@pytest.mark.parametrize('v', (0.5, 2.0, 8.0, 30.0))
def test_a_rolling_d_n_d_shift_is_not_held(v):
  # the lever bumped into N and back while rolling forward, at a creep or on the highway: steering-only is withheld in N
  # only (outside D) and back from the first D frame, in the gate, card's copy and selfdrived's request alike, as in the
  # zero-speed build. Holding it to the next stop would lose steering-only silently: the latch stays armed, no Off cue
  # (the safety judge's blocker: 0 torque frames in the 60 s after the shift at 2-30 m/s, logs/tools/zq-judge-safety)
  cp = ti_re_cp()
  gate, hold = LateralOnlyGate(), TiReLateralOnlyHold()
  sd = selfdrived(cp, MazdaSelfdrive(cp, NS(get_bool=lambda _: False)))
  now = 10_000 * MS
  for gear, n, paused in (('drive', 50, False), ('neutral', 30, True), ('drive', 6000, False)):  # 60 s in D after it
    for i in range(n):
      now += 10 * MS
      cs = state(v, gear)
      reader = cs.as_reader()
      assert gate.update(reader, active=False, armed=True, now_ns=now) is paused, (gear, i)
      assert hold.update(reader) is paused and not gate.after_reverse and not hold.after_reverse, (gear, i)
      if i < 3 or i == n - 1:
        assert decide(sd, cs, now).desired_lateral is not paused, (gear, i)
  # the startup arm is not held either: with the gas held through the shift it arms at the lift-off, still rolling
  card = Card()
  for gear, seconds in (('drive', 1.0), ('neutral', 0.3), ('drive', 1.0)):
    card.run(state(v, gear, gasPressed=True), seconds)
  assert card.arms == [] and not card.intent.lateral_only_hold.after_reverse
  assert card.step(state(v)) and len(card.arms) == 1


def test_a_roll_back_in_n_from_a_stop_is_held_until_the_standstill_in_d():
  # a stop in D, N at the standstill, the car rolls back in N (a slope), D while it still rolls back: withheld until the
  # standstill in D, then from the first forward roll, as after R
  gate, hold = LateralOnlyGate(), TiReLateralOnlyHold()
  now = 10_000 * MS
  shape = ([(state(2.0), False)] * 20 + [(state(0.), True)] * 30 + [(state(0., 'neutral'), True)] * 30 +
           [(state(0.6, 'neutral'), True)] * 40 + [(state(0.7), True)] * 50 + [(state(0., wheels=0.1), True)] * 30 +
           [(state(0.3), False), (state(0.6), False)])
  for i, (cs, paused) in enumerate(shape):
    now += 10 * MS
    reader = cs.as_reader()
    assert gate.update(reader, active=False, armed=True, now_ns=now) is paused, i
    assert hold.update(reader) is paused and gate.after_reverse == hold.after_reverse, i
  # the price, as before for N: a stop in N, then rolling FORWARD in N (downhill, a car wash's conveyor) and D while
  # still rolling is held the same way until the next standstill in D (silent, no torque; never logged)
  gate = LateralOnlyGate()
  for cs, paused in ((state(0., 'neutral'), True), (state(1.5, 'neutral'), True), (state(1.6), True), (state(5.0), True),
                     (state(0.), True), (state(0.3), False)):
    now += 10 * MS
    assert gate.update(cs.as_reader(), active=False, armed=True, now_ns=now) is paused


def test_card_copy_holds_the_same_frames_as_the_gate():
  gate, hold = LateralOnlyGate(), TiReLateralOnlyHold()
  now = 10_000 * MS
  for cs in ROLL_BACK + REVERSAL + FORWARD:
    now += 10 * MS
    reader = cs.as_reader()
    assert gate.update(reader, active=False, armed=True, now_ns=now) == hold.update(reader)
    assert gate.after_reverse == hold.after_reverse


def test_card_keeps_the_latch_and_counts_no_missing_grant_while_rolling_back():
  card = Card()
  card.run(driving(), 0.01)  # the quick start: the first frame moving in D arms
  card.run(driving(), 0.2, granted=True)
  assert card.intent.allowed_latch
  # a 3-point turn mid-drive with the latch held: R, then D while still rolling back, faster than card's 3 m/s bound
  for cs in [state(3.5, 'reverse')] * 50 + [state(3.2)] * 100:
    card.step(cs)
    assert card.intent.allowed_latch
  assert card.intent.lateral_only_held
  card.run(state(0.), 0.4)
  card.run(driving(1.0), 0.3, granted=True)
  assert card.intent.allowed_latch and not card.intent.lateral_only_held


def test_the_startup_arm_never_arms_while_rolling_back():
  # a backward roll longer than any dwell: no arm; the arm comes after the standstill in D, rolling forward
  card = Card()
  card.run(state(0., 'reverse'), 5.0)
  for cs in [state(1.0, 'reverse')] * 100 + [state(0.8, 'neutral')] * 5 + [state(0.8)] * 300:
    card.step(cs)
  assert card.arms == [] and card.intent.startup_main_pending and card.intent.lateral_only_hold.after_reverse
  card.run(state(0.), 0.3)
  assert not card.intent.lateral_only_hold.after_reverse
  card.run(driving(0.5), 2.0)
  assert len(card.arms) == 1


@pytest.mark.parametrize('ti', (True, False))
def test_selfdrived_requests_nothing_while_rolling_back(ti):
  cp = ti_re_cp() if ti else stock_cp()
  sd = selfdrived(cp, MazdaSelfdrive(cp, NS(get_bool=lambda _: False)))
  now = 10_000 * MS
  desired = []
  for cs in (state(1.0, 'reverse'), state(0.8, 'neutral'), state(0.7), state(0.5), state(0.), state(0.3), state(1.0)):
    now += 10 * MS
    desired.append(decide(sd, cs, now).desired_lateral)
  # R and N are withheld by decide_axes anyway; D while rolling back by the gate only (param 0 has no gate)
  assert desired == ([False, False, False, False, False, True, True] if ti else [False, False, True, True, True, True, True])
