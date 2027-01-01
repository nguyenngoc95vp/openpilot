"""The Mazda fork's rows on Dom's Toggles page (selfdrive/ui/layouts/settings/toggles.py), defined here so a wording
change or a new Mazda toggle does not edit Dom's layout. toggles.py adds toggle_defs() to its own definitions, makes
the rows in TOGGLES visible only for a Mazda, and puts lat_smooth_item() after the Torque Interceptor row.
"""
from openpilot.selfdrive.ui.layouts.settings.mazda_lat_smooth import MazdaLatSmoothControl
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.starpilot.car.mazda.model_smoothing import applies as lat_smooth_applies
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.ui.widgets.list_view import ListItem

DESCRIPTIONS = {
  "TorqueInterceptorEnabled": tr_noop("Enable the torque interceptor to control the steering wheel."),
  "LowerMinSetSpeed": tr_noop("Let openpilot hold set speeds below the car's 19 mph floor, down to about 5 mph, with SET-. Requires Radar " +
                              "Emulation; with Hybrid Longitudinal only while openpilot (emulation) is the ACC master. The stock radar " +
                              "(MRCC) keeps the car's 19 mph minimum, and a disengage hands back to it. The dash keeps showing its " +
                              "minimum; the openpilot screen shows the real target."),
  "RadarEmulationEnabled": tr_noop("Silence the stock radar and let openpilot control gas and brake. No extra hardware required."),
  "MazdaHybridLong": tr_noop(
    "Requires Radar Emulation. Stock MRCC drives until you hold distance increase (▲) for half a second: openpilot then " +
    "takes gas and brake in experimental mode. Tap it, or hold it again, to go back to MRCC: above 19 mph openpilot " +
    "cancels the cruise and restarts the radar, which takes about 12 seconds before RES works (the radar icon " +
    "pulses until then)."
  ),
  "MazdaSteerLimitClassifier": tr_noop(
    "Only freeze the steering integrator when a torque mismatch would wind it further. Without this every " +
    "rate-limited step counts as a limit, and the integrator sits frozen on up to 30% of highway steering. " +
    "Ported from zoompilot; try it for a week."
  ),
  "MazdaTcsOffAlert": tr_noop(
    "Treat traction control switched off the way openpilot does on other cars: a warning, then a soft disengage. " +
    "Off by default so the DSC OFF button stays usable for off-road driving."
  ),
  "MazdaWiperWeatherMode": tr_noop(
    "Take the wipers as a rain report: while they sweep, skip automatic lane changes; a nudged lane change still " +
    "goes. No lane change starts for three seconds after the washer. (StarPilot 7 has no weather driving offsets, " +
    "so the following distance and acceleration are not changed.)"
  ),
  "MazdaHornBookmark": tr_noop("A tap of the horn bookmarks the moment in the drive, like the bookmark wheel button."),
  "MazdaNNFFEnabled": tr_noop("Experimental replacement steering controller for Mazda CX-8. Uses the available CX-9 NNFF model as a substitute; not validated for CX-8. The ordinary SP7 torque controller remains active when this switch is off."),
}

# param -> title, in the order the rows appear (after Dom's own toggles)
TITLES = {
  "TorqueInterceptorEnabled": tr_noop("Enable Torque Interceptor"),
  "RadarEmulationEnabled": tr_noop("Enable Radar Emulation"),
  "MazdaHybridLong": tr_noop("Hybrid Longitudinal"),
  "MazdaSteerLimitClassifier": tr_noop("Smarter Steer Limit Flag"),
  "MazdaTcsOffAlert": tr_noop("Traction Control Off Alert"),
  "MazdaWiperWeatherMode": tr_noop("Wipers Mean Rain"),
  "MazdaHornBookmark": tr_noop("Horn Tap Bookmarks"),
  "MazdaNNFFEnabled": tr_noop("NNFF Full (CX-8)"),
  "LowerMinSetSpeed": tr_noop("Lower Minimum Set Speed"),
}

TOGGLES = frozenset(TITLES)


def toggle_defs():
  """param -> (title, description, icon, needs_restart), the shape of TogglesLayout._toggle_defs."""
  return {param: ((lambda title=title: tr(title)), DESCRIPTIONS[param], "chffr_wheel.png", True) for param, title in TITLES.items()}


def visible() -> bool:
  return ui_state.CP is not None and ui_state.CP.brand == "mazda"


def lat_smooth_item() -> ListItem:
  item = ListItem(
    title=lambda: tr("Steering Smoothing"),
    description=lambda: tr("Mazda with the Torque Interceptor: how much the model's steering request is smoothed, with the " +
                           "matching lookahead. More is calmer, less answers sooner. StarPilot 6 ran 0.10 s; the default is " +
                           "0.05 s. Changes apply the next time the car starts."),
    action_item=MazdaLatSmoothControl(),
    icon="chffr_wheel.png",
  )
  item.set_visible(lambda: ui_state.CP is not None and lat_smooth_applies(ui_state.CP))
  return item
