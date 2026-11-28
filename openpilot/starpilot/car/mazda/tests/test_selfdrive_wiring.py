"""selfdrived's Mazda hooks (starpilot/car/mazda/selfdrive_hooks.py) and their call sites in selfdrived.py."""
import ast
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace as NS
from typing import cast
from unittest.mock import patch

from opendbc.car import structs
from opendbc.car.mazda.values import MazdaSafetyFlags
from openpilot.cereal import messaging
from openpilot.selfdrive.selfdrived.bookmarks import BookmarkCounter
from openpilot.selfdrive.selfdrived.events import EventName, Events
from openpilot.starpilot.car.mazda.selfdrive_hooks import MazdaSelfdrive, make_selfdrive_hooks

HYBRID = int(MazdaSafetyFlags.GEN1 | MazdaSafetyFlags.TORQUE_INTERCEPTOR | MazdaSafetyFlags.RADAR_EMULATION |
             MazdaSafetyFlags.HYBRID_LONG)
SOURCE = Path(__file__).parents[4] / 'selfdrive' / 'selfdrived' / 'selfdrived.py'


class FakeParams:
  def __init__(self, **values):
    self.values = dict(values)

  def get_bool(self, key):
    return bool(self.values.get(key, False))


def cx9(flags=HYBRID):
  return structs.CarParams(brand='mazda', carFingerprint='MAZDA_CX9_2021', flags=flags)


def test_only_a_mazda_gets_hooks():
  assert isinstance(make_selfdrive_hooks(cx9(), FakeParams()), MazdaSelfdrive)
  assert make_selfdrive_hooks(structs.CarParams(brand='toyota'), FakeParams()) is None


def test_tcs_off_is_filtered_unless_the_toggle_is_on():
  events = [NS(name=EventName.espDisabled), NS(name=EventName.doorOpen)]
  params = FakeParams()
  hooks = MazdaSelfdrive(cx9(), params)
  assert [e.name for e in hooks.filter_events(events)] == [EventName.doorOpen]
  params.values['MazdaTcsOffAlert'] = True
  hooks.refresh(params)
  assert hooks.filter_events(events) == events


def test_planner_follows_the_hybrid_choice_only_with_hybrid_long():
  params = FakeParams(ExperimentalMode=True)
  hybrid = MazdaSelfdrive(cx9(), params)
  assert hybrid.planner_mode(False) is True
  params.values['ExperimentalMode'] = False
  hybrid.refresh(params)
  assert hybrid.planner_mode(True) is False
  plain = MazdaSelfdrive(cx9(int(MazdaSafetyFlags.GEN1 | MazdaSafetyFlags.TORQUE_INTERCEPTOR)), FakeParams(ExperimentalMode=True))
  assert plain.planner_mode(False) is False and plain.planner_mode(True) is True


def test_horn_bookmarks_count_rising_edges_when_enabled():
  sm = {'starpilotCarState': NS(hornPressed=True)}
  sm = type('SM', (dict,), {'seen': {'starpilotCarState': True}})(sm)
  off = MazdaSelfdrive(cx9(), FakeParams())
  assert off.horn_bookmarks(sm) == 0
  on = MazdaSelfdrive(cx9(), FakeParams(MazdaHornBookmark=True))
  assert on.horn_bookmarks(sm) == 1
  assert on.horn_bookmarks(sm) == 0  # held
  sm['starpilotCarState'] = NS(hornPressed=False)
  assert on.horn_bookmarks(sm) == 0
  sm['starpilotCarState'] = NS(hornPressed=True)
  assert on.horn_bookmarks(sm) == 1


def _method(name):
  module = ast.parse(SOURCE.read_text())
  owner = next(node for node in module.body if isinstance(node, ast.ClassDef) and node.name == 'SelfdriveD')
  return next(node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name == name), owner


def test_selfdrived_bookmark_count_includes_the_horn():
  method, _ = _method('_update_bookmarks')
  namespace: dict[str, object] = {'messaging': messaging, 'EventName': EventName}
  exec(compile(ast.Module(body=[method], type_ignores=[]), str(SOURCE), 'exec'), namespace)
  update_bookmarks = cast(Callable[[NS], None], namespace['_update_bookmarks'])

  class Sources(dict):
    seen = {'deviceState': True, 'starpilotCarState': True}

  drive = NS(bookmarks=BookmarkCounter(), bookmark_sock=object(), params=NS(get=lambda _: b'0'))
  drive.events = Events(drive.bookmarks.event_rules())
  drive.sm = Sources(deviceState=NS(started=True, startedMonoTime=10), starpilotCarState=NS(hornPressed=True))
  drive.mazda_hooks = MazdaSelfdrive(cx9(), FakeParams(MazdaHornBookmark=True))
  with patch.object(messaging, 'recv_one_or_none', return_value=None):
    update_bookmarks(drive)
  assert drive.bookmarks.count == 1
  assert drive.events.names == [EventName.userBookmark]


def test_selfdrived_calls_every_hook():
  # a call site deleted or renamed in selfdrived.py (e.g. by a Dom merge) fails here instead of on the road
  module = ast.parse(SOURCE.read_text())
  owner = next(node for node in module.body if isinstance(node, ast.ClassDef) and node.name == 'SelfdriveD')
  called = {node.func.attr for node in ast.walk(owner)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and
            isinstance(node.func.value, (ast.Attribute, ast.Name)) and
            getattr(node.func.value, 'attr', getattr(node.func.value, 'id', None)) == 'mazda_hooks'}
  assert called == {'filter_events', 'horn_bookmarks', 'planner_mode', 'refresh'}


def _hook_site(hook):
  """The `if self.mazda_hooks is not None:` block in SelfdriveD that calls `hook`, the statement list holding it and
  its index there, so a test can run the block together with the Dom statements around it."""
  _, owner = _method('__init__')
  for node in ast.walk(owner):
    for body in (getattr(node, name, None) for name in ('body', 'orelse')):
      if not isinstance(body, list):
        continue
      for index, statement in enumerate(body):
        if (isinstance(statement, ast.If) and ast.unparse(statement.test) == 'self.mazda_hooks is not None' and
            any(isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == hook
                for call in ast.walk(statement))):
          return body, index
  raise AssertionError(f'no guarded mazda_hooks.{hook} call in selfdrived.py')


def _run(statements, args, namespace):
  function = ast.FunctionDef(name='_slice', args=ast.arguments(posonlyargs=[], args=[ast.arg(arg=a) for a in args],
                             kwonlyargs=[], kw_defaults=[], defaults=[]), body=statements, decorator_list=[], returns=None,
                             type_params=[])
  module = ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[]))
  exec(compile(module, str(SOURCE), 'exec'), namespace)
  return namespace['_slice']


def test_selfdrived_publishes_the_hybrid_choice_as_the_planner_mode():
  # the override runs after Conditional Mode decided and before selfdriveState goes out, whatever Conditional Mode said
  body, index = _hook_site('planner_mode')
  assert ast.unparse(body[index - 1]) == 'self.update_conditional_mode(CS)'
  assert ast.unparse(body[index + 1]).startswith('self.publish_selfdriveState(CS')
  publish, _ = _method('publish_selfdriveState')
  assert 'ss.experimentalMode = self.experimental_mode' in [ast.unparse(node) for node in ast.walk(publish)
                                                            if isinstance(node, ast.Assign)]
  tail = _run(body[index - 1:index + 2], ('self', 'CS', 'axis_published'), {})
  for hybrid_choice in (False, True):
    for conditional in (False, True):
      published = []
      drive = NS(mazda_hooks=MazdaSelfdrive(cx9(), FakeParams(ExperimentalMode=hybrid_choice)))
      drive.update_conditional_mode = lambda CS, drive=drive, conditional=conditional: setattr(drive, 'experimental_mode', conditional)
      drive.publish_selfdriveState = lambda CS, axis_published, drive=drive, published=published: published.append(drive.experimental_mode)
      tail(drive, None, False)
      assert published == [hybrid_choice]


def test_selfdrived_drops_tcs_off_before_adding_the_car_events():
  body, index = _hook_site('filter_events')
  assert 'self.events.add_from_msg' in ast.unparse(body[index + 1])
  add = _run(body[index:index + 2], ('self', 'car_events'), {'EventName': EventName})
  for alert, expected in ((False, [EventName.doorOpen]), (True, [EventName.espDisabled, EventName.doorOpen])):
    drive = NS(mazda_hooks=MazdaSelfdrive(cx9(), FakeParams(MazdaTcsOffAlert=alert)), events=Events())
    add(drive, [messaging.log.OnroadEvent.new_message(name=name).as_reader() for name in (EventName.espDisabled, EventName.doorOpen)])
    assert sorted(drive.events.names) == sorted(expected)  # Events keeps them sorted
