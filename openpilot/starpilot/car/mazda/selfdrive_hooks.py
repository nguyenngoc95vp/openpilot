"""Everything selfdrived does for a Mazda, behind one object.

selfdrived builds it once (make_selfdrive_hooks, None for every other brand) and calls it at four places:

  - filter_events:  TCS off (espDisabled) soft-disables only with the MazdaTcsOffAlert toggle
  - horn_bookmarks: one bookmark per horn press with the MazdaHornBookmark toggle (hybrid_buttons.HornBookmarks)
  - planner_mode:   with hybrid longitudinal the driver's ACC-master choice is the planner's mode
                    (hybrid_buttons.planner_experimental)
  - refresh:        the toggles selfdrived re-reads with its other params

MazdaHornBookmark is read once, at construction, as before.
"""
from openpilot.cereal import log
from openpilot.starpilot.car.mazda.hybrid_buttons import HornBookmarks, mazda_hybrid_buttons_active, planner_experimental

EventName = log.OnroadEvent.EventName


class MazdaSelfdrive:
  def __init__(self, CP, params):
    self.hybrid_long = mazda_hybrid_buttons_active(CP)
    self.horn = HornBookmarks(params.get_bool("MazdaHornBookmark"))
    self.tcs_off_alert = False
    self.hybrid_choice = False
    self.refresh(params)

  def refresh(self, params) -> None:
    self.tcs_off_alert = params.get_bool("MazdaTcsOffAlert")
    if self.hybrid_long:
      self.hybrid_choice = params.get_bool("ExperimentalMode")

  def filter_events(self, car_events):
    """Mazda reports TCS off as espDisabled, which soft-disables; off-road use is legitimate, so it is opt-in."""
    if self.tcs_off_alert:
      return car_events
    return [event for event in car_events if event.name != EventName.espDisabled]

  def horn_bookmarks(self, sm) -> int:
    if not self.horn.enabled or not sm.seen['starpilotCarState']:
      return 0
    return self.horn.update(sm['starpilotCarState'].hornPressed)

  def planner_mode(self, experimental_mode: bool) -> bool:
    return planner_experimental(experimental_mode, self.hybrid_choice) if self.hybrid_long else experimental_mode


def make_selfdrive_hooks(CP, params) -> MazdaSelfdrive | None:
  return MazdaSelfdrive(CP, params) if CP.brand == "mazda" else None
