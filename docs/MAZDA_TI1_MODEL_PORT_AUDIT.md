# Mazda TI1 driving-model port audit

Date: 2026-12-16

## Scope

Prepare a safe model-system upgrade for the Mazda CX-8 / TI1 branch without changing vehicle control, Mazda tuning, or the current longitudinal implementation.

- Target base: `mazda-long-ti1-starpilot-bt-starport`
- Target base commit: `df0283acd95eb092017acac453441f735d108bd7`
- Source: `MoreTore/openpilot:StarPilot-dev`
- Source commit: `59b8fe125400d3ab066094ce3305bafe6cc09ba7`
- Working branch: `mazda-long-ti1-model-port-audit`

## Verified compatibility blockers

1. **Tinygrad ABI mismatch**
   - Target `tinygrad_repo/TINYGRAD_COMMIT`: `8611fe22a7fcc7d1928bbde19ded66277cb12f3e`
   - Source `tinygrad_repo/TINYGRAD_COMMIT`: `e837e367aac9e1a66e689f4f32ce20ca9367df13`
   - Source `docs/MODEL_REBUILD.md` declares v25 artifacts tied to the latter exact Tinygrad revision. v25 artifacts must not be loaded by the target's current runtime.

2. **Model daemon/runtime is not a drop-in replacement**
   - Source `selfdrive/modeld/modeld.py` is materially larger and imports Model Lab composition, Small/Big profile handling, accelerator helpers, and newer compile/runtime interfaces.
   - Target modeld does not provide those interfaces as a compatible set.
   - Source and target `selfdrive/modeld/compile_modeld.py` also differ in firmware handling, artifact compilation, and model input support.
   - Replacing either file wholesale risks breaking the current Comma 4 startup and model inference.

3. **Model Manager is a coordinated subsystem**
   - Source `starpilot/assets/model_manager.py` is 1,227 lines; target copy is 863 lines.
   - Source adds v25 manifest handling, split/chunked artifact support, Small/Big profiles, Model Lab downloads, accelerator metadata, and new resource URL resolution.
   - Copying only this file would leave imports, Params keys, download helpers, runtime, UI, and tests inconsistent.

4. **v25 catalog/artifacts are not fully available from the source-code repository**
   - Source docs specify the manifest at Hugging Face `manifests/model_names_v25.json`; the GitHub Resources branch is the artifact fallback.
   - The public GitHub `StarPilot-Resources:Models` tree contains v25 artifact directories for `cdm`, `cinque-driving`, `cinquev3`, `rdf53`, `rdf63`, and `resfit`.
   - The presence of an artifact directory alone does not prove that its model ID, behavior version, checksum, Tinygrad ABI, or Comma 4 runtime are compatible.
   - Do not infer the full model catalog from filenames or expose entries without the exact manifest metadata.

## Safe implementation order

### Phase A — compatibility foundation (required before exposing new models)

1. Diff and port the required Tinygrad revision as a separately reviewed change; preserve the exact target baseline for rollback.
2. Port compatible `compile_modeld.py` and modeld helper changes incrementally, not by wholesale file replacement.
3. Add v25 manifest retrieval only after its exact manifest and checksums can be fetched and validated.
4. Keep the current model as a fallback until a new artifact has passed hash, size, format, and runtime checks.
5. Add focused tests for manifest parsing, legacy model-ID aliases, chunk assembly, checksum rejection, and fallback behavior.

### Phase B — model catalog and selection

1. Port the source Model Manager features in small commits.
2. Keep on-device Small models separate from external-GPU Big models.
3. Keep Model Randomizer opt-in and exclude unknown/incompatible artifacts.
4. Defer Model Pair / former Model Laboratory and Chestnut-only paths until their complete runtime and hardware requirements are met.
5. Add Galaxy UI only after backend Params and manager APIs are stable.

### Phase C — validation

- Run model pipeline, chunker, modeld, and UI tests.
- Verify the existing built-in model still starts and publishes valid `modelV2`.
- Verify the selected downloadable model's SHA-256 and exact artifact format.
- Test both camera resolutions and check for finite path, lane-line, road-edge, lead, pose, and action outputs.
- Keep Mazda vehicle interface, lateral tuning, TI1, and longitudinal control unchanged.
- Do not install or road-test a new model until bench/parked startup and log validation pass. A model's availability is not evidence that it is safe or suitable for this vehicle.

## Current decision

**No v25 model artifacts are enabled in this branch yet.** The Tinygrad ABI mismatch is a hard blocker. This audit branch intentionally contains no runtime/modeld replacement, no new active model selection, and no vehicle-control changes. This avoids producing a branch that downloads incompatible weights or fails during Comma 4 startup.
