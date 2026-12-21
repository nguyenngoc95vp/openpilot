"""The PEDALS early brake switch (NO_BRAKE; BRAKE_ON_2 is its complement on all 3,057,903 logged PEDALS frames), read by
the Torque Interceptor + radar emulation car's CarState for the always-on startup arm (starpilot/car/mazda/stock_intent.py,
observe_physical_samples). It closes a median 20 ms (p95 119 ms) before BRAKE_ON, the bit carState.brakePressed and the
panda read (logs/tools/zq-inv-holds/q1_brake.txt); 60--0 12-20 15:10:39.231 closed, BRAKE_ON at .321."""
import pytest

from opendbc.can.packer import CANPacker
from opendbc.car.mazda.interface import CarInterface
from opendbc.car.mazda.tests.emulation_bus import ti_re_cp
from opendbc.car.mazda.values import CAR, MazdaSafetyFlags

MS = 1_000_000


def pedals(CP):
  CI = CarInterface(CP)
  CI.update([])
  packer = CANPacker("mazda_2017")
  t = [0]

  def frame(no_brake, brake_on):
    t[0] += 10 * MS
    CI.update([(t[0], [packer.make_can_msg("PEDALS", 0, {"NO_BRAKE": no_brake, "BRAKE_ON": brake_on, "ACC_OFF": 1}),
                       packer.make_can_msg("ENGINE_DATA", 0, {"SPEED": 5.})])])
    return CI.CS
  return frame


def test_ti_re_reads_the_early_switch_apart_from_brake_on():
  frame = pedals(ti_re_cp())
  cs = frame(1, 0)
  assert cs.brake_switch_released and not cs.out.brakePressed
  cs = frame(0, 0)                      # a press begins: the early switch first, brakePressed still clear
  assert not cs.brake_switch_released and not cs.out.brakePressed
  cs = frame(0, 1)
  assert not cs.brake_switch_released and cs.out.brakePressed
  cs = frame(0, 0)                      # the release: BRAKE_ON first
  assert not cs.brake_switch_released and not cs.out.brakePressed
  assert frame(1, 0).brake_switch_released


@pytest.mark.parametrize('kind', ('param0', 'ti_without_emulation'))
def test_other_mazdas_do_not_read_it(kind):
  if kind == 'param0':
    CP = CarInterface.get_non_essential_params(CAR.MAZDA_CX9_2021)
    CP.flags = int(MazdaSafetyFlags.GEN1)
    CP.safetyConfigs[0].safetyParam = 0
  else:
    CP = ti_re_cp(safety_param=9)
  frame = pedals(CP)
  frame(1, 0)
  assert frame(0, 0).brake_switch_released  # not read: the initial value stays
