"""Lazy adapter between StarPilot 6.7.6 / openpilot 0.11.2 and Jetlink API 4."""
from __future__ import annotations

import functools
import os

API = 4
OWNER = "jetlinkd"


def _adapter_class():
  from jetlink.openpilot.stock import Stock

  class Adapter(Stock):
    # Stock 0.11.2 uses carControl/selfdriveState to decide whether it is safe
    # to swap models. carControl.latActive protects lateral-only steering too.
    pass

  return Adapter


def adapter():
  return _adapter_class()()


def owner_config():
  return _adapter_class().owner_config()


def main():
  _adapter_class().main()


def link_on() -> bool:
  prefix = os.environ.get("OPENPILOT_PREFIX", "")
  root = os.environ.get("PARAMS_ROOT") or ("/data/params" if os.path.isfile("/AGNOS") else
                                           os.path.expanduser(f"~/.comma{prefix}/params"))
  try:
    with open(os.path.join(root, os.environ.get("OPENPILOT_PREFIX", "d"), "JetlinkLink")) as f:
      return f.read().strip() not in ("", "0")
  except OSError:
    return False


def _cloudlog():
  from openpilot.common.swaglog import cloudlog
  return cloudlog


@functools.cache
def hooks():
  try:
    from jetlink.openpilot.hooks import Hooks
    return Hooks(API, adapter, link_on=link_on, log=_cloudlog)
  except Exception as e:
    try:
      from jetlink.openpilot.hooks import Off
      return Off(str(e), link_on=link_on)
    except Exception:
      return _NoJetlink(f"Jetlink unavailable: {e}")


def should_run(started, params, CP, starpilot_toggles=None) -> bool:
  return hooks().should_run(started, params, CP)


class _NoJetlink:
  """Safe no-op when the Jetlink checkout is absent or cannot be imported."""
  def __init__(self, why):
    self._why = why

  def should_run(self, started, params, CP):
    return False

  def status(self):
    return None

  def reason(self):
    return self._why if link_on() else None

  def prepare(self, chestnut):
    return False

  def attach(self, model, small_model, cam_w, cam_h):
    return model

  def handed_over(self, model):
    return False

  def state(self, model):
    return "none"

  def shutdown_step(self, should_shutdown, reason=""):
    return should_shutdown

  def runtime(self):
    return None

  def swap_events(self, tick_s):
    return None
