from types import SimpleNamespace

import pytest

from cereal import car
from openpilot.system.manager.process_config import allow_uploads, camera_run, managed_processes, sentry_mode


class FakeParams:
  def __init__(self, always_allow_uploads: bool = False):
    self.always_allow_uploads = always_allow_uploads

  def get_bool(self, key: str) -> bool:
    assert key == "AlwaysAllowUploads"
    return self.always_allow_uploads


@pytest.mark.parametrize(
  "started,no_uploads,no_onroad_uploads,always_allow_uploads,expected",
  [
    (True, False, False, False, True),
    (False, False, False, False, True),
    (True, True, False, False, False),
    (False, True, False, False, False),
    (True, True, True, False, False),
    (False, True, True, False, True),
    (True, True, False, True, True),
  ],
)
def test_allow_uploads(started, no_uploads, no_onroad_uploads, always_allow_uploads, expected):
  params = FakeParams(always_allow_uploads)
  toggles = SimpleNamespace(no_uploads=no_uploads, no_onroad_uploads=no_onroad_uploads)

  assert allow_uploads(started, params, car.CarParams.new_message(), toggles) is expected


def test_uploader_runs_at_background_priority():
  assert managed_processes["uploader"].nice == 19


class CameraParams:
  def __init__(self, capture: bool):
    self.capture = capture

  def get_bool(self, key: str) -> bool:
    assert key in {"IsDriverViewEnabled", "SentryModeCapture"}
    return self.capture if key == "SentryModeCapture" else False


@pytest.mark.parametrize(
  "started,capture,expected",
  [
    (False, True, True),
    (False, False, False),
    (True, False, True),
  ],
)
def test_camera_run_preserves_onroad_camera_and_offroad_sentry_capture(started, capture, expected):
  assert camera_run(started, CameraParams(capture), car.CarParams.new_message(), SimpleNamespace()) is expected


class SentryParams:
  def __init__(self, enabled: bool):
    self.enabled = enabled

  def get_bool(self, key: str) -> bool:
    assert key == "SentryModeEnabled"
    return self.enabled


@pytest.mark.parametrize("started,enabled,expected", [(True, True, False), (False, True, True), (False, False, False)])
def test_sentry_process_is_offroad_only(started, enabled, expected):
  assert sentry_mode(started, SentryParams(enabled), car.CarParams.new_message(), SimpleNamespace()) is expected


@pytest.mark.parametrize("enabled", [False, True])
def test_bluetooth_daemon_is_param_gated(enabled):
  from openpilot.system.manager.process_config import bluetooth_enabled
  params = SimpleNamespace(get_bool=lambda key: enabled if key == "BluetoothEnabled" else False)
  assert bluetooth_enabled(False, params, car.CarParams.new_message(), SimpleNamespace()) is enabled


@pytest.mark.parametrize(
  "started,driver_view,audio_test,expected",
  [(True, False, False, True), (False, True, False, True), (False, False, True, True), (False, False, False, False)],
)
def test_soundd_runs_for_drive_view_and_bluetooth_audio_test(started, driver_view, audio_test, expected):
  from openpilot.system.manager.process_config import soundd_run
  values = {"IsDriverViewEnabled": driver_view, "BluetoothAudioTestActive": audio_test}
  params = SimpleNamespace(get_bool=lambda key: values.get(key, False))
  assert soundd_run(started, params, car.CarParams.new_message(), SimpleNamespace()) is expected


def test_wheel_controls_daemon_runs_at_background_priority():
  assert managed_processes["wheel_controlsd"].nice == 19


@pytest.mark.parametrize(
  "enabled,screen_management,standby_mode,wake_button,expected",
  [
    (False, False, False, False, False),
    (True, False, False, False, True),
    (False, True, True, True, True),
    (False, True, True, False, False),
  ],
)
def test_wheel_controls_daemon_is_opt_in_or_screen_wake_gated(enabled, screen_management, standby_mode, wake_button, expected):
  from openpilot.system.manager.process_config import wheel_controls_enabled
  values = {
    "WheelControlsEnabled": enabled,
    "ScreenManagement": screen_management,
    "StandbyMode": standby_mode,
    "StandbyWakeButton": wake_button,
  }
  params = SimpleNamespace(get_bool=lambda key: values.get(key, False))
  assert wheel_controls_enabled(False, params, car.CarParams.new_message(), SimpleNamespace()) is expected
