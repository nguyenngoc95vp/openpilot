"""Everything card.py does for a Mazda, behind one object.

card builds it once (make_card_hooks, None for every other brand) and calls it at four places:

  - owns_set_speed:     the cruise helper's owner_set_speed (Lower Minimum Set Speed, low_set_speed.py)
  - update_buttons:     the hybrid longitudinal mode switch on the distance-increase button (hybrid_buttons.py)
  - ti_startup_pending: the Torque Interceptor's startup readiness rule before ControlsReady (ti_startup.py)
  - inactive_keepalive: inactive frames while carControl is alive but invalid (ti_startup.py)

Each card.py call site is a single guarded line; the behaviour lives here and in the modules named above, which have
their own tests (starpilot/car/mazda/tests/).
"""
from openpilot.starpilot.car.mazda.hybrid_buttons import MazdaCardHooks
from openpilot.starpilot.car.mazda.low_set_speed import LowSetSpeed
from openpilot.starpilot.car.mazda.ti_startup import inactive_keepalive, ti_startup_pending


class MazdaCard:
  def __init__(self, CP, params):
    self.CP = CP
    self.low_set_speed = LowSetSpeed(CP, params)
    self.buttons = MazdaCardHooks(CP, params)

  def owns_set_speed(self, CI) -> bool:
    """CI is the Mazda CarInterface; its car controller knows whether emulation is the ACC master."""
    return self.low_set_speed.owns_set_speed(CI.CC)

  def update_buttons(self, CI, can_valid: bool) -> None:
    self.buttons.update(CI.CS, can_valid=can_valid)

  def ti_startup_pending(self, CI, CS) -> bool:
    return ti_startup_pending(self.CP, CI.can_parsers, CS)

  def inactive_keepalive(self, CI, CS) -> bool:
    return inactive_keepalive(self.CP, CI.can_parsers, CS)


def make_card_hooks(CP, params) -> MazdaCard | None:
  return MazdaCard(CP, params) if CP.brand == 'mazda' else None
