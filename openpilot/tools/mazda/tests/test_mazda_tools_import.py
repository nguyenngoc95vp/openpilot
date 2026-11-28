"""The log tools in tools/mazda import against this tree's opendbc and cereal (they broke once when opendbc's
get_raw_value moved onto Signal). analysis/ holds one-off scratch readers that run at import and are not covered."""
import importlib

import pytest

TOOLS = ('can_census', 'can_dump_events', 'hybrid_report', 'ti_fault_dump', 'ti_steer_report', 'ti_turn_trace',
         'tune_export')


@pytest.mark.parametrize('name', TOOLS)
def test_tool_imports(name):
  module = importlib.import_module(f'openpilot.tools.mazda.{name}')
  assert callable(getattr(module, 'main', None)), f'{name} has no main()'
