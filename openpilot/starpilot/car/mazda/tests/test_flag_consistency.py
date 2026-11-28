"""The Mazda safety flags are written in four languages and three build products: Python (opendbc values.py,
stock_aol.py), the panda safety mode (opendbc safety/modes/mazda.h, compiled into libsafety and the panda firmware),
the panda firmware's CAN-mode switch (panda/board/main.c) and pandad's AOL policy (starpilot/car/mazda/aol_policy.h,
compiled into pandad). A mismatch shows up only on the car (wrong CAN mode, AOL refused), so this pins them together.
Pure text parsing: no build needed."""
import re
from pathlib import Path
from types import SimpleNamespace

from opendbc.car.mazda.stock_aol import TI_RE_FLAGS, TI_RE_SAFETY_PARAM
from opendbc.car.mazda.torque_interceptor import configured
from opendbc.car.mazda.values import MazdaSafetyFlags

ROOT = Path(__file__).resolve().parents[5]
MAZDA_H = ROOT / 'opendbc_repo' / 'opendbc' / 'safety' / 'modes' / 'mazda.h'
MAIN_C = ROOT / 'panda' / 'board' / 'main.c'
AOL_POLICY_H = ROOT / 'openpilot' / 'starpilot' / 'car' / 'mazda' / 'aol_policy.h'
AOL_PROTOCOL_TEST = ROOT / 'openpilot' / 'selfdrive' / 'pandad' / 'tests' / 'test_aol_protocol.cc'
FLAG_RE = re.compile(r'const int FLAG_(\w+) = (\d+);')
SHARED = ('GEN1', 'TORQUE_INTERCEPTOR', 'RADAR_EMULATION')


def c_flags(text):
  return {name: int(value) for name, value in FLAG_RE.findall(text)}


def test_safety_mode_flags_match_python():
  flags = c_flags(MAZDA_H.read_text())
  for name in SHARED:
    assert flags[name] == int(MazdaSafetyFlags[name]), name
  # the firmware's own bits (GEN2/GEN3, radar interceptor, no-FSC/no-MRCC) must never alias a Python flag
  firmware_only = {value for name, value in flags.items() if name not in SHARED}
  assert not firmware_only & {int(flag) for flag in MazdaSafetyFlags}


def test_safety_mode_ti_re_param_is_the_python_one():
  text = MAZDA_H.read_text()
  flags = c_flags(text)
  expr, = re.findall(r'mazda_ti_re_param = \(uint16_t\)\(([^)]*)\);', text)
  assert sum(flags[token.strip().removeprefix('FLAG_')] for token in expr.split('|')) == TI_RE_SAFETY_PARAM
  assert TI_RE_FLAGS & 0xFFFF == TI_RE_SAFETY_PARAM == 265


def test_panda_main_can_mode_switch_flags_match_python():
  text = MAIN_C.read_text()
  block = text[text.index('case SAFETY_MAZDA:'):]
  block = block[:block.index('break;')]
  flags = c_flags(block)
  assert flags == {'GEN1': int(MazdaSafetyFlags.GEN1), 'TORQUE_INTERCEPTOR': int(MazdaSafetyFlags.TORQUE_INTERCEPTOR)}


def test_pandad_aol_policy_admits_exactly_stock_and_ti_re():
  params = {int(value) for value in re.findall(r'param == (\d+)U', AOL_POLICY_H.read_text())}
  assert params == {0, TI_RE_SAFETY_PARAM}
  line, = [line for line in AOL_PROTOCOL_TEST.read_text().splitlines() if 'mazda_aol_param(' in line]
  protocol = {int(value) for value in re.findall(r'word == (\d+)U', line)}
  assert protocol == {0, TI_RE_SAFETY_PARAM}


def test_torque_interceptor_rule():
  ti = int(MazdaSafetyFlags.TORQUE_INTERCEPTOR)
  assert configured(SimpleNamespace(brand='mazda', flags=ti | int(MazdaSafetyFlags.GEN1)))
  assert not configured(SimpleNamespace(brand='mazda', flags=int(MazdaSafetyFlags.GEN1)))
  assert not configured(SimpleNamespace(brand='toyota', flags=ti))
  assert not configured(SimpleNamespace())
