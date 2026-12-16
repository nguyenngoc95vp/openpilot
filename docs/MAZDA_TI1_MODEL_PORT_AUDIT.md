# Mazda TI1 driving-model port audit

Date: 2026-12-16

## Scope

Prepare a safe model-system upgrade for the Mazda CX-8 / TI1 branch without changing vehicle control, Mazda tuning, or the current longitudinal implementation.

- Target base: `mazda-long-ti1-starpilot-bt-starport`
- Target base commit: `df0283acd95eb092017acac453441f735d108bd7`
- Source: `MoreTore/openpilot:StarPilot-dev`
- Source commit recorded for this audit: `59b8fe125400d3ab066094ce3305bafe6cc09ba7`
- Working branch: `mazda-long-ti1-model-port-audit`

## Verified compatibility blockers

1. **The target is a v24 model generation; source is v25**
   - Target `starpilot/assets/model_manager.py` sets `MANIFEST_CANDIDATES = ("v24",)`.
   - Source sets `MANIFEST_CANDIDATES = ("v25",)`.
   - Target Tinygrad pin: `8611fe22a7fcc7d1928bbde19ded66277cb12f3e`.
   - Source Tinygrad pin: `e837e367aac9e1a66e689f4f32ce20ca9367df13`.
   - Source `docs/MODEL_REBUILD.md` explicitly states v25 artifacts must use the exact v25 Tinygrad pin and that the downloader does not fall back to v24 artifact paths.
   - Therefore, v25 model artifacts cannot safely be exposed in the target by changing the manifest string or copying model names.

2. **Model daemon/runtime is not a drop-in replacement**
   - Source `selfdrive/modeld/modeld.py` imports Model Lab composition, Small/Big profile handling, accelerator helpers, and newer compile/runtime interfaces.
   - Target modeld does not provide those interfaces as a compatible set.
   - Source and target `selfdrive/modeld/compile_modeld.py` differ in firmware handling, artifact compilation, and model input support.
   - Replacing either file wholesale risks breaking Comma 4 startup and model inference.

3. **Model Manager is a coordinated subsystem**
   - Source `starpilot/assets/model_manager.py` is substantially larger than target (source adds v25 manifest support, chunked artifact handling, Small/Big profiles, Model Lab downloads, accelerator metadata, and resource URL resolution).
   - Target `starpilot/assets/model_manager.py` is a v24 manager. Copying the v25 manager alone would leave imports, Params keys, download helpers, runtime, UI, and tests inconsistent.

4. **The source catalog is not fully described by the GitHub code tree**
   - Source `docs/MODEL_REBUILD.md` specifies the manifest at Hugging Face `manifests/model_names_v25.json`; GitHub Resources is an artifact fallback.
   - Artifact folders or model display names do not prove model ID, behavior version, checksum, Tinygrad ABI, or Comma 4 runtime compatibility.
   - Do not infer the full catalog from filenames or expose entries without the exact manifest metadata.

## What has been completed on this branch

- Created an isolated audit branch from the user's Mazda TI1 + StarPilot/StarPort base.
- Compared the target and source model manager, model daemon, compiler, model-version helper, manifest generation, and Tinygrad pins.
- Confirmed that the existing target model-version helper is identical to source, but that does **not** make v25 artifacts compatible: the Tinygrad pin and runtime/compiler generation differ.
- No runtime/model files, model catalog, vehicle interface, Mazda tuning, TI1, or longitudinal-control files have been changed.

## Implementation decision

**Do not port or enable v25 models on the current v24 target.** A metadata-only change would let the UI offer artifacts that the current runtime cannot safely load. A wholesale runtime upgrade would be a separate model-platform migration, not a small model update, and requires a matching Tinygrad bump, compiler/runtime port, exact manifest, and rebuilt or cryptographically verified artifacts.

The safe next implementation is to keep this branch as the isolated v24 baseline and prepare a separate v25 migration branch only when the complete v25 manifest and artifact checksums are accessible. That migration must be tested independently before any merge or device installation.

## Required work before v25 can be enabled

1. Port the exact Tinygrad revision and record its full SHA; review all dependency changes.
2. Port the compiler/modeld changes incrementally, keeping the existing model as a fallback.
3. Obtain and validate the exact v25 manifest and per-artifact SHA-256/chunk metadata.
4. Add focused tests for manifest parsing, legacy aliases, chunk assembly, checksum rejection, and fallback behavior.
5. Run model pipeline, chunker, modeld, and UI tests; verify finite model outputs at both camera resolutions on Comma 4.
6. Keep Mazda vehicle interface, lateral tuning, TI1, and longitudinal control unchanged.
7. Do not install or road-test a new model until parked/bench startup and log validation pass. Model availability is not evidence that a model is safe or suitable for this vehicle.

## Phase 1 implementation update — 2026-12-16

The isolated working branch now includes a first code-port tranche from `MoreTore/openpilot:StarPilot-dev` for non-driving Galaxy/device features. This is separate from the earlier audit-only commit.

### Ported in this tranche

- Galaxy backend: `the_galaxy.py`, system monitor, utilities, version history/install, update recovery, web push, and factory reset modules.
- Galaxy frontend: dashboard/home, router/sidebar, device settings, error logs, Sentry notifications and tools, troubleshooting, update manager, V-ASM tool, and related CSS.
- Shared StarPilot utility/download helper updates used by Galaxy.
- Bluetooth Galaxy controls and assets, plus Bluetooth-focused tests.
- Galaxy diagnostics/system-monitor/device-settings/Sentry/recovery/factory-reset/V-ASM tests.
- Galaxy phone bridge workflow and live helper script.

### Deliberately not included in this tranche

- v25 model weights, manifest switch, Tinygrad upgrade, modeld/compiler replacement, or model selection changes. The v24/v25 ABI mismatch remains a hard blocker.
- Navigation/lane-centering/longitudinal behavior changes, Mazda vehicle interface, TI1, DBC, panda safety, and CAN control changes.
- The new Galaxy mobile PWA's full frontend tree has not yet been ported as a complete tested unit.

### Validation status

These changes have been written to the isolated GitHub branch, but the full Python/UI test suites and Comma 4 runtime have not been executed in this environment. Treat this as a source port awaiting CI and device validation, not a release-ready build. Do not install it on the vehicle until the branch builds, tests pass, and parked/bench startup is verified.

### Next audit/port phases

1. Finish and validate the Galaxy mobile PWA / Bluetooth phone bridge as a coherent feature.
2. Audit and selectively port Sentry/V-ASM and navigation integrations that do not alter vehicle control.
3. Review lane-centering, longitudinal/force-stop, DBC/CAN and panda safety changes separately against Mazda CX-8 + TI1; port only changes with verified compatibility and tests.
4. Keep model platform migration separate until a complete v25 Tinygrad/compiler/runtime/artifact set is available.

## Navigation port update — 2026-12-16

A separate navigation tranche has now been copied from StarPilot-dev:

- `starpilot/navigation/destination_store.py`
- `starpilot/navigation/mapd_wrapper.py`
- `starpilot/navigation/navigationd.py`
- `starpilot/navigation/route_engine.py`
- Navigation settings and on-road card UI
- Navigation daemon/UI tests

This is navigation data, route handling, and display integration. It has not been represented as a validated autonomous steering feature.

## Driving-control / DBC compatibility audit

The source branch is not a safe drop-in for the Mazda TI1 target:

- `selfdrive/controls/controlsd.py` differs substantially. The target contains Mazda-specific steer-limit reclassification and TI-related lateral/longitudinal activation logic absent from the source version.
- `selfdrive/controls/lib/longitudinal_planner.py` and `longitudinal_mpc_lib/long_mpc.py` differ substantially; source adds numerous vehicle-specific follow/stop behaviors and new planner/MPC interfaces.
- `selfdrive/controls/lib/lane_centering.py` has a different controller API and new driver-override/visual-direction helpers. Copying it without all call sites and tests risks breaking the current controller.
- `opendbc_repo/opendbc/dbc/mazda_2017.dbc` differs. The user's target contains additional Mazda signals (including LKAS fault, speed-sign, door/liftgate, lighting, wiper and brake-related signals) not present in the source DBC. Replacing the target DBC would discard existing vehicle signal definitions.
- `opendbc_repo/opendbc/safety/longitudinal.h` is identical between source and target.
- Source introduces new longitudinal mode/personality-profile modules that depend on the newer planner/MPC behavior. They have not been enabled.

**Decision:** preserve the target's Mazda control stack, DBC, panda safety, TI1, and vehicle tuning. Do not cherry-pick the source planner, MPC, controlsd, lane-centering controller, or DBC into this branch without a Mazda-specific port and regression tests.

## Current branch status

- Phase 1 Galaxy/device diagnostics and Bluetooth tranche: source files copied; tests added, not yet executed here.
- Navigation tranche: source files copied; tests added, not yet executed here.
- Driving-control and v25 model migration: audited and intentionally held back due concrete compatibility blockers.
- No merge into the original base branch and no Comma 4 installation has been performed.
