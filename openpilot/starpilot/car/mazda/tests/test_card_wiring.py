"""card.py's Mazda call sites (starpilot/car/mazda/card_hooks.py): the hooks object is built only for a Mazda, the
readiness rule and the inactive keepalive consult it, and other brands never touch it. Modelled on Dom's
selfdrive/car/tests/test_init_lifecycle.py, which drives the same Car.step() with fakes."""
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from opendbc.car import structs
from opendbc.car.can_definitions import CanData
from opendbc.car.mazda.values import MazdaSafetyFlags
from openpilot.selfdrive.car.card import Car
from openpilot.starpilot.car.mazda.card_hooks import MazdaCard, make_card_hooks
from openpilot.starpilot.vehicle_startup import VehicleStartupOwner

TI_RE_HYBRID = int(MazdaSafetyFlags.GEN1 | MazdaSafetyFlags.TORQUE_INTERCEPTOR | MazdaSafetyFlags.RADAR_EMULATION |
                   MazdaSafetyFlags.HYBRID_LONG)


class FakeParams:
  def __init__(self, **values):
    self.values = dict(values)
    self.put = []

  def get_bool(self, key):
    return bool(self.values.get(key, False))

  def put_bool(self, key, value, block=False):
    self.put.append((key, value))


def cx9(flags=TI_RE_HYBRID):
  return structs.CarParams(brand='mazda', carFingerprint='MAZDA_CX9_2021', flags=flags, openpilotLongitudinalControl=True,
                           pcmCruise=True)


class SubMaster:
  def __init__(self):
    self.valid = {'carControl': False}
    self.alive = {'carControl': True}
    self.seen = {'onroadEvents': True, 'carControl': True}
    self.logMonoTime = {'carControl': time.monotonic_ns()}
    self.recv_time = {'carControl': time.monotonic()}

  def __getitem__(self, key):
    return [] if key == 'onroadEvents' else structs.CarControl().as_reader()

  def all_alive(self, services):
    return all(self.alive[name] for name in services)


class TestFactory(unittest.TestCase):
  def test_only_a_mazda_gets_hooks(self):
    self.assertIsInstance(make_card_hooks(cx9(), FakeParams()), MazdaCard)
    self.assertIsNone(make_card_hooks(structs.CarParams(brand='toyota'), FakeParams()))
    self.assertIsNone(Car.mazda_hooks)  # cards built without __init__ (Dom's tests) see no hooks

  def test_delegation(self):
    hooks = make_card_hooks(cx9(), FakeParams(LowerMinSetSpeed=True, ExperimentalMode=False))
    emulating = SimpleNamespace(CC=SimpleNamespace(hybrid_radar=SimpleNamespace(emulating=True)))
    mrcc = SimpleNamespace(CC=SimpleNamespace(hybrid_radar=SimpleNamespace(emulating=False)))
    self.assertTrue(hooks.owns_set_speed(emulating))
    self.assertFalse(hooks.owns_set_speed(mrcc))
    # radar emulation always keeps the car bus fed while carControl is invalid
    cs = SimpleNamespace(canValid=True, canTimeout=False)
    self.assertTrue(hooks.inactive_keepalive(SimpleNamespace(can_parsers={}), cs))
    self.assertFalse(hooks.ti_startup_pending(SimpleNamespace(can_parsers={}), cs))  # CarState valid: nothing pending


class TestCardCallSites(unittest.TestCase):
  def make_card(self, cp, hooks):
    card = Car.__new__(Car)
    card.CP = cp
    card.vehicle_startup = VehicleStartupOwner()
    card.ci_initialized = False
    card.initialized_prev = False
    card.aol_replay = False
    card.ioniq6_long_prearmed = False
    card.ioniq6_long_selected = False
    card.can_callbacks = (lambda wait_for_one=False: [], lambda frames: None)
    card.mazda_hooks = hooks
    self.sent = []
    self.ci = SimpleNamespace(CS=SimpleNamespace(), CC=SimpleNamespace(), init=Mock(),
                              apply=Mock(return_value=(object(), [CanData(0x243, b'\x00' * 8, 0)])))
    self.enterContext(patch.object(card, 'CI', self.ci, create=True))
    self.enterContext(patch.object(card, 'params', FakeParams(), create=True))
    self.enterContext(patch.object(card, 'pm', SimpleNamespace(send=lambda service, packet: self.sent.append(packet)), create=True))
    self.sm = SubMaster()
    self.enterContext(patch.object(card, 'sm', self.sm, create=True))
    card.state_publish = Mock()
    self.cs = SimpleNamespace(canValid=False, canTimeout=False)
    card.state_update = Mock(return_value=(self.cs, None))
    card.RI = SimpleNamespace(update=Mock(return_value=None))
    card._deferred_radar_can = []
    return card

  def test_ti_startup_lets_card_initialize_on_the_car_bus(self):
    hooks = Mock(spec=MazdaCard)
    hooks.ti_startup_pending.return_value = False
    card = self.make_card(cx9(), hooks)
    card.step()
    hooks.ti_startup_pending.assert_called_with(self.ci, self.cs)
    self.ci.init.assert_not_called()  # CAN invalid and no TI startup: stock output stays intact

    hooks.ti_startup_pending.return_value = True
    card.step()
    self.ci.init.assert_called_once()

  def test_inactive_keepalive_sends_on_invalid_carcontrol(self):
    hooks = Mock(spec=MazdaCard)
    hooks.ti_startup_pending.return_value = True
    card = self.make_card(cx9(), hooks)
    card.step()
    self.ci.init.assert_called_once()
    applied = self.ci.apply.call_count
    hooks.inactive_keepalive.return_value = True
    card.step()
    hooks.inactive_keepalive.assert_called_with(self.ci, self.cs)
    self.assertEqual(self.ci.apply.call_count, applied + 1)
    hooks.inactive_keepalive.return_value = False
    card.step()
    self.assertEqual(self.ci.apply.call_count, applied + 1)

  def test_other_brands_never_read_can_parsers(self):
    # the readiness rule must not touch CI.can_parsers for a car without hooks (Dom's fake CIs have none)
    card = self.make_card(structs.CarParams(brand='toyota'), None)
    card.step()
    self.ci.init.assert_not_called()


if __name__ == '__main__':
  unittest.main()
