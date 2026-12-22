"""Everything selfdrived does for a Mazda, behind one object.

selfdrived builds it once (make_selfdrive_hooks, None for every other brand) and calls it at these places:

  - filter_events:  TCS off (espDisabled) soft-disables only with the MazdaTcsOffAlert toggle
  - horn_bookmarks: one bookmark per horn press with the MazdaHornBookmark toggle (hybrid_buttons.HornBookmarks)
  - planner_mode:   with hybrid longitudinal the driver's ACC-master choice is the planner's mode
                    (hybrid_buttons.planner_experimental)
  - refresh:        the toggles selfdrived re-reads with its other params
  - aol_cues:       always-on lateral of the Torque Interceptor + radar emulation car (safety param 265): one
                    "Steering Assist On" / "Steering Assist Off" cue per automatic arm or unexplained drop (AolCues)
  - lateral_only_inhibit: the same car's lateral-only output gate in _decide_aol_axes (LateralOnlyGate: withheld only at
                    a standstill, outside D, with a door or the belt, and rolling back in D after R or a stop in N)
  - parked_off_events: the same car's shutdown tail, no CAN-loss alert once it is switched off in P (ParkedOffTail)

MazdaHornBookmark is read once, at construction, as before.
"""
from opendbc.car import structs
from opendbc.car.mazda.stock_aol import after_reverse, ti_re_qualified
from openpilot.cereal import log
from openpilot.selfdrive.selfdrived.events import ET, Alert, AlertSize, AlertStatus, AudibleAlert, Priority, VisualAlert
from openpilot.starpilot.aol.intent import ButtonType
from openpilot.starpilot.aol.runtime import INTENT_MAX_AGE_NS
from openpilot.starpilot.car.mazda.hybrid_buttons import HornBookmarks, mazda_hybrid_buttons_active, planner_experimental
from openpilot.starpilot.car.mazda.steer_status import REARM_HINT, STEER_LOSS_RECENT_NS, SteeringStatus

EventName = log.OnroadEvent.EventName
# looked up once: the gate, the cues and the shutdown tail read them on every selfdrived frame
DRIVE, PARK = structs.CarState.GearShifter.drive, structs.CarState.GearShifter.park
DRIVER_TOGGLES = (ButtonType.mainCruise, ButtonType.lkas)

# Always-on lateral cues (AolCues). Ad-hoc alerts as selfdrived's aolAvailability/warning: no EventName, no schema change.
AOL_CUE_EVENT = 'mazdaAolCue'                # their own event type: only AolCues retires them
AOL_ON_ALERT = 'mazdaAolOn/notification'
AOL_OFF_ALERT = 'mazdaAolOff/notification'
AOL_ON_SECONDS = 1.5
AOL_OFF_SECONDS = 2.0
AOL_OFF_RECENT_NS = 2_000_000_000            # Off only when lateral was active this recently
AOL_CUE_DEFER_NS = 3_000_000_000             # a cue held back by another alert is dropped after this
AOL_DRIVER_TOGGLE_NS = 1_000_000_000         # a MAIN/LKAS press this recent explains a drop (a mapped AOL toggle)
# The Off cue plays the disengage chime (disengage.wav, 0.95 s, one shot): with the comma screen off a beep means on and a
# chime means off. AxisAlerts (starpilot/audio/axis_alerts.py) already chimes at the latch fall on a soundd tick where
# no other sound is requested, and soundd does not restart a sound that is still playing, so a cue shown within this of
# the fall merges with that chime; a cue deferred longer behind a silent alert is shown silently instead of chiming twice
AOL_OFF_CHIME_MERGE_NS = 900_000_000

# Lateral-only gate (LateralOnlyGate). The panda grants a MAIN press as pending and keeps it only if a lateral request
# follows within 300 ms (mazda_stock_aol.h, AOL_HOST_REQUEST_TIMEOUT_US); at a standstill it then refuses the output (its
# token needs motion) but keeps the token. So after an arm made while disengaged the gate lets the request out at a
# standstill for this long: pandad writes it 2-3 times, card keeps the latch through the refusals
# (starpilot/car/mazda/aol.retain_standstill_refusal) and steering starts at the first motion.
TI_RE_STANDSTILL_ARM_REQUEST_NS = 300_000_000

# Shutdown tail (ParkedOffTail). The harness ignition line stays high 52-174 s after the car is switched off, so the device
# stays onroad and showed "CAN Bus Disconnected: Likely Faulty Cable" for all of it at every park. The car says ignition
# off on CAN first (0x9E, which the panda reads into pandaStates.ignitionCan); the alert came 0.47-1.5 s after
# ignitionCan fell (41--16 06:43:26.53 -> 27.00, 45--16 06:41:40.80 -> 41.32, 4f--14 20:15:02.92 -> 04.43).
PARKED_OFF_DWELL_NS = 200_000_000            # ignitionCan false this long (two pandaStates) before the CAN alerts go
PARKED_OFF_MAX_NS = 300_000_000_000          # and never for longer: a cable fault with the car on still shows after this
# Only a switch-off: ignitionCan must fall within this of carState's last valid CAN. The car reports ignition off on a live
# bus, so at the three logged parks ignitionCan fell 0.87 s (45--16 06:41:39.933 -> 40.799) and 0.91 s (41--16) after
# carState's CAN went invalid, and 0.15 s before it (4f--14). A lost CAN or harness clears ignitionCan only through the
# panda's timeout, at its fourth 1 Hz tick without an ignition frame (panda/board/main.c): 3-4 s after the bus went quiet,
# well after carState's CAN went invalid, so the "Likely Faulty Cable" alert stays for that.
PARKED_OFF_CLEAN_NS = 1_500_000_000
PARKED_OFF_EVENTS = (EventName.canBusMissing, EventName.canError)


class MazdaSelfdrive:
  def __init__(self, CP, params):
    self.hybrid_long = mazda_hybrid_buttons_active(CP)
    self.horn = HornBookmarks(params.get_bool("MazdaHornBookmark"))
    self.tcs_off_alert = False
    self.hybrid_choice = False
    self.aol_cue = AolCues() if ti_re_qualified(CP, marked_only=True) else None
    self.lateral_only_gate = LateralOnlyGate() if ti_re_qualified(CP, marked_only=True) else None
    self.parked_off = ParkedOffTail() if ti_re_qualified(CP, marked_only=True) else None
    # the same car: the car camera's fault explains a steering refusal (camera_fault), and the driver is told when
    # steering is gone while engaged or around that fault in lateral-only, and when the Torque Interceptor drops out
    # while openpilot steers (steer_status.SteeringStatus, from aol_cues)
    self.ti_re = ti_re_qualified(CP, marked_only=True)
    self.steer_status = SteeringStatus(AOL_OFF_ALERT, self.camera_fault) if self.ti_re else None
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

  def aol_cues(self, alerts, clear_event_types, *, desired_lateral=None, sm=None, car_state_ns=0, aol_enabled=False,
               **kwargs):
    """selfdrived.update_alerts, before the alerts go to the AlertManager: add this frame's always-on lateral cue, if
    any, to `alerts`; add AOL_CUE_EVENT to `clear_event_types` to retire a shown one. TI_RE only. With selfdrived's
    desired_lateral and SubMaster also the steering warnings and cues of steer_status.SteeringStatus: the warnings (the
    car camera's, then the Torque Interceptor's from this carState) go in before AolCues (its cues wait behind them),
    their cues after."""
    if self.aol_cue is None:
      return alerts
    held = self.lateral_only_gate is not None and self.lateral_only_gate.paused
    status = self.steer_status
    if status is None or desired_lateral is None or sm is None:
      return self.aol_cue.update(alerts, clear_event_types, held=held, **kwargs)
    status.sm, status.car_state_ns = sm, car_state_ns
    lateral_active = kwargs['lateral_active']
    warned = status.warning(alerts, clear_event_types, kwargs['enabled'], desired_lateral, lateral_active,
                            kwargs['events'], kwargs['now_ns'])
    # the Torque Interceptor's warning, only when it has something to do: an episode or its debounce open, or steering
    # with the TI's fault on this carState (on every other frame it would change nothing). CS._get is the reader's own
    # field getter, which attribute access calls: about 3k instructions less on every steering frame (pycapnp 2.1.0;
    # Dom's pandad_api_impl reads every CAN frame through these getters for the same reason)
    # with the TI's fault, and on the frames within a second after steering stopped (the TI's fault in the LKAS_BLOCK
    # band withdraws it at once: steer_status.ti_warning's withdrawn case)
    CS, now_ns = kwargs['CS'], kwargs['now_ns']
    if (status.ti_episode_ns or status.ti_since_ns or (lateral_active and CS._get('carFaultedNonCritical')) or
        (not lateral_active and status.lat_ns and now_ns - status.lat_ns <= STEER_LOSS_RECENT_NS and
         CS._get('carFaultedNonCritical'))):
      intent = kwargs['intent']
      warned = status.ti_warning(warned, clear_event_types, CS, lateral_active, kwargs['events'], now_ns,
                                 bool(kwargs['enabled'] or intent is not None and intent.lateralArmed))
    out = self.aol_cue.update(warned, clear_event_types, held=held, **kwargs)
    return status.cues(out, warned, clear_event_types, kwargs, aol_enabled, self.aol_cue)

  def camera_fault(self, sm, car_state_ns: int) -> bool:
    """The car camera's fault as card published it for this carState (starpilotCarState.lateralAuthorityUnavailable,
    opendbc mazda carstate.camera_fault): a valid companion within 30 ms of selfdrived's carState. TI_RE only."""
    if not self.ti_re or not car_state_ns or not sm.seen['starpilotCarState'] or not sm.valid['starpilotCarState']:
      return False
    companion = sm['starpilotCarState']
    return bool(abs(companion.sourceCarStateMonoTime - car_state_ns) <= INTENT_MAX_AGE_NS and
                companion.lateralAuthorityUnavailable)

  def parked_off_events(self, events, CS, sm, *, enabled: bool, now_ns: int) -> bool:
    """selfdrived.step, right after update_events: drop the CAN-loss events while the car is switched off in P (the
    shutdown tail, ParkedOffTail). True when it dropped them. TI_RE only."""
    return self.parked_off is not None and self.parked_off.update(events, CS, sm, enabled=enabled, now_ns=now_ns)

  def ti_driver_override(self, CS) -> bool:
    """selfdrived.step's armed-AOL steerTempUnavailableSilent: not for the Torque Interceptor's own handover (its driver
    override or ramp-down: steerFaultTemporary with no TI fault, carstate.ti_fault). The driver is pushing the wheel and
    card keeps the latch through it (aol.ti_steer_pause); lateral-only resumes by itself when the TI is back in RUN, so
    the relaxed tail of a push no longer plays "Steering Assist Temporarily Unavailable", the same prompt as "Steering
    Assist On" (5f--6 14:48:47.60, 54--15 12:35:53.55 replayed with the latch held; 5 of 8 logged overrides had
    0.08-0.20 s of relaxed hands before RUN). A TI fault keeps it (steer_status' warning covers it). TI_RE only."""
    return bool(self.ti_re and CS.steerFaultTemporary and not CS.carFaultedNonCritical)

  def lateral_only_inhibit(self, CS, *, active: bool, armed: bool | None = None, now_ns: int = 0) -> bool:
    """selfdrived._decide_aol_axes' lateral_inhibit: True withholds lateral-only output (LateralOnlyGate). Never while
    openpilot is active: engaged steering (at a standstill too) is unchanged. `armed` is the accepted intent's
    lateralArmed (None when there is no current intent), `now_ns` selfdrived's clock of this step. TI_RE only."""
    return self.lateral_only_gate is not None and self.lateral_only_gate.update(CS, active=active, armed=armed,
                                                                                now_ns=now_ns)


class LateralOnlyGate:
  """Lateral-only output (always-on lateral, openpilot not engaged) of the TI + radar emulation car: withheld at the
  panda's own standstill (carState.standstill, ENGINE_DATA at 0.1 km/h or less: there the panda permits no lateral-only
  torque), outside D, with a door open or the driver's belt unlatched, and in D after R or a standstill in N until a
  standstill in D (stock_aol.after_reverse: rolling back, which the unsigned wheel speeds read as moving; a shift
  through N made rolling forward does not set it). Otherwise it is on from the first motion down to the last moving
  frame, with no speed, wheel or hand condition (at crawl speed the car controller yields to the driver's hands,
  carcontroller.LatOnlyCrawlYield). Engaged steering is never gated. Output only: card keeps the latch
  (stock_aol.temporary_restriction and its copy of this pause, stock_aol.TiReLateralOnlyHold; for the panda's refusal
  decided at the stop starpilot/car/mazda/aol.retain_standstill_refusal).

  An arm made while disengaged (a MAIN press or the startup arm: the latch rising while not engaged and the cruise not
  engaged, in D, door shut, belt latched, not rolling back) opens a window of TI_RE_STANDSTILL_ARM_REQUEST_NS in which a
  standstill does not withhold the request, for the panda's pending grant. It ends early with the latch, outside D, a
  door, the belt or rolling back; an engagement's arm and the first intent after a restart open none. `paused` (the
  output withheld when disengaged) is what AolCues reads as held."""
  def __init__(self):
    self.paused = True
    self.armed = None  # the intent's lateralArmed last seen; None until one is seen, so a restart is never an arm
    self.arm_ns = 0    # the start of the window after a disengaged arm
    self.after_reverse = False  # rolling back in D after R or a stop in N (stock_aol.after_reverse)

  def update(self, CS, *, active: bool, armed: bool | None = None, now_ns: int = 0) -> bool:
    gear = CS.gearShifter
    self.after_reverse = after_reverse(self.after_reverse, gear, CS)
    blocked = gear != DRIVE or self.after_reverse or CS.doorOpen or CS.seatbeltUnlatched
    rose = bool(armed and self.armed is False)
    if armed is not None:
      self.armed = bool(armed)
    if blocked or not self.armed:
      self.arm_ns = 0
    elif rose and not active and not CS.cruiseState.enabled and now_ns > 0:  # a MAIN press, never an engagement's arm
      self.arm_ns = now_ns
    window = bool(self.arm_ns and self.arm_ns <= now_ns <= self.arm_ns + TI_RE_STANDSTILL_ARM_REQUEST_NS)
    self.paused = bool(blocked or (CS.standstill and not window))
    return self.paused and not active


class ParkedOffTail:
  """The car switched off in P while the harness ignition still holds the device onroad: canBusMissing and canError are
  dropped once every pandaStates panda has shown ignitionCan false for PARKED_OFF_DWELL_NS, in P at a standstill (the
  carState kept from before the CAN went quiet), never while openpilot is enabled, and for at most PARKED_OFF_MAX_NS.
  Only after a switch-off: ignitionCan must have fallen, seen in P, within PARKED_OFF_CLEAN_NS of carState's last valid
  CAN; a lost CAN or harness with the car on (ignitionCan cleared by the panda's timeout) keeps its alert.
  Their alerts were "CAN Bus Disconnected: Likely Faulty Cable" and "Unknown Vehicle Variant". When the device goes
  offroad is unchanged (hardwared, from the ignition line); controlsMismatch and every other event are kept."""
  def __init__(self):
    self.off_since_ns = 0
    self.can_valid_ns = 0      # the last step with carState's CAN valid
    self.ignition_on = False   # ignitionCan seen on in P since the car was last out of P (or this process started)
    self.switched_off = False  # it fell from there within PARKED_OFF_CLEAN_NS of valid CAN: the car was switched off

  def update(self, events, CS, sm, *, enabled: bool, now_ns: int) -> bool:
    if CS.canValid and not CS.canTimeout:
      self.can_valid_ns = now_ns
    parked = CS.gearShifter == PARK and CS.standstill
    if not parked or enabled:  # P first: the pandaStates are only read in P
      self.off_since_ns = 0
      self.ignition_on = self.switched_off = False
      return False
    try:
      pandas = sm['pandaStates']
      known = bool(sm.seen['pandaStates'] and sm.alive['pandaStates'] and len(pandas))
      ignition_off = known and not any(panda.ignitionCan for panda in pandas)
    except (AttributeError, KeyError, TypeError, IndexError):
      known = ignition_off = False
    if known and not ignition_off:
      self.ignition_on, self.switched_off = True, False
    elif ignition_off and self.ignition_on:
      self.ignition_on = False
      self.switched_off = bool(self.can_valid_ns and now_ns - self.can_valid_ns <= PARKED_OFF_CLEAN_NS)
    if not (ignition_off and self.switched_off):
      self.off_since_ns = 0
      return False
    self.off_since_ns = self.off_since_ns or now_ns
    if not PARKED_OFF_DWELL_NS <= now_ns - self.off_since_ns <= PARKED_OFF_MAX_NS:
      return False
    events.events = [event for event in events.names if event not in PARKED_OFF_EVENTS]
    return True


def _cue(alert_type, text1, text2, seconds, *, silent=False):
  # mid shows the second line (the StarPilot shell draws text2 only for mid alerts); never above LOW. Off chimes, On beeps
  sound = AudibleAlert.none if silent else AudibleAlert.disengage if alert_type == AOL_OFF_ALERT else AudibleAlert.prompt
  alert = Alert(text1, text2, AlertStatus.normal, AlertSize.mid if text2 else AlertSize.small, Priority.LOW,
                VisualAlert.none, sound, seconds)
  alert.alert_type, alert.event_type = alert_type, AOL_CUE_EVENT
  return alert


class AolCues:
  """Tell the driver when always-on lateral turned itself on or off, without nagging.

  On:  the accepted intent's lateralArmed rose while disengaged (the startup arm, a MAIN press), and lateral then became
       active for the first time: one cue per arm. Engagement arms are silent (the engage chime covers them), and the
       pull-away after a stop is not an arm (the latch is held), so it is silent too.
  Off: lateralArmed fell while disengaged with MAIN on, in D with valid CAN, lateral was active within
       AOL_OFF_RECENT_NS (a lateral-only pause that began while steering counts, see `held`), no IMMEDIATE or SOFT
       disable event explains it (those show their own alert) and no MAIN/LKAS press just did it. Not in P/N/R and not
       on a CAN loss: switching the car off is not a drop the driver needs to hear about.
  A cue waits (at most AOL_CUE_DEFER_NS) while any other alert that is LOW or above, or sounds, is up, and a shown
  cue is retired as soon as one appears: it never sits above or replaces a safety alert. On plays the prompt, Off the
  disengage chime (AOL_OFF_CHIME_MERGE_NS: one chime with AxisAlerts' at the fall).
  """
  def __init__(self):
    self.armed = False
    self.on_pending = False      # armed while disengaged, lateral not active yet
    self.due = None              # (alert_type, since_ns): a cue to show once nothing else is up
    self.last_active_ns = 0
    self.toggle_ns = 0
    self.cue_live = False        # a cue was handed to the AlertManager and may still be up: watch the shown alerts
    self.fall_sounding = False   # at the latch fall the alert on top had a sound: AxisAlerts' chime was not played

  @staticmethod
  def _busy(alerts):
    return any(a.priority >= Priority.LOW or a.audible_alert != AudibleAlert.none or a.alert_status != AlertStatus.normal or
               a.visual_alert != VisualAlert.none for a in alerts if a.alert_type not in (AOL_ON_ALERT, AOL_OFF_ALERT))

  def update(self, alerts, clear_event_types, *, CS, intent, enabled, lateral_active, events, entries, frame, now_ns,
             held=False):
    if any(event.type in DRIVER_TOGGLES for event in CS.buttonEvents):
      self.toggle_ns = now_ns
    if lateral_active or (held and self.armed and self.last_active_ns and now_ns - self.last_active_ns <= AOL_OFF_RECENT_NS):
      # a lateral-only pause (LateralOnlyGate) that began while steering still counts as steering: a drop when the car
      # pulls away again (the panda refusing a token lost at the stop) gets its Off cue
      self.last_active_ns = now_ns
    steering_expected = bool(CS.cruiseState.available and CS.canValid and not CS.canTimeout and
                             CS.gearShifter == DRIVE)
    if intent is not None:
      armed = bool(intent.lateralArmed)
      if armed and not self.armed:
        self.on_pending, self.due = not enabled, None
      elif not armed and self.armed:
        self.on_pending, self.due = False, None
        if (not enabled and steering_expected and self.last_active_ns and
            now_ns - self.last_active_ns <= AOL_OFF_RECENT_NS and now_ns - self.toggle_ns > AOL_DRIVER_TOGGLE_NS and
            not events.contains(ET.IMMEDIATE_DISABLE) and not events.contains(ET.SOFT_DISABLE)):
          self.due = (AOL_OFF_ALERT, now_ns)
      self.armed = armed
    if enabled:
      self.on_pending = False
      if self.due is not None and self.due[0] == AOL_ON_ALERT:
        self.due = None
    if self.on_pending and lateral_active:
      self.on_pending, self.due = False, (AOL_ON_ALERT, now_ns)
    if self.due is None and not self.cue_live:
      return alerts  # nothing to show and none of ours up: the shown alerts need no scan (most frames)
    shown = [entry.alert for entry in entries
             if entry.alert is not None and entry.active(frame) and entry.alert.event_type not in clear_event_types]
    busy = self._busy(alerts) or self._busy(shown)
    self.cue_live = any(alert.alert_type in (AOL_ON_ALERT, AOL_OFF_ALERT) for alert in shown)
    if (busy or enabled) and self.cue_live:
      clear_event_types.add(AOL_CUE_EVENT)
    if self.due is None:
      return alerts
    kind, since_ns = self.due
    if kind == AOL_OFF_ALERT and since_ns == now_ns:
      # the fall's own frame: whether the alert on top requests a sound (then AxisAlerts' chime was dropped)
      top = max((*alerts, *shown), key=lambda a: a.priority, default=None)
      self.fall_sounding = bool(top is not None and top.audible_alert != AudibleAlert.none)
    still = (self.armed and lateral_active and not enabled if kind == AOL_ON_ALERT else
             not self.armed and not enabled and steering_expected)
    if not still or now_ns - since_ns > AOL_CUE_DEFER_NS:
      self.due = None
    elif not busy:
      self.due, self.cue_live = None, True
      return [*alerts, _cue(AOL_ON_ALERT, "Steering Assist On", "", AOL_ON_SECONDS) if kind == AOL_ON_ALERT else
              _cue(AOL_OFF_ALERT, "Steering Assist Off", REARM_HINT, AOL_OFF_SECONDS,
                   silent=now_ns - since_ns > AOL_OFF_CHIME_MERGE_NS and not self.fall_sounding)]
    return alerts


def make_selfdrive_hooks(CP, params) -> MazdaSelfdrive | None:
  return MazdaSelfdrive(CP, params) if CP.brand == "mazda" else None
