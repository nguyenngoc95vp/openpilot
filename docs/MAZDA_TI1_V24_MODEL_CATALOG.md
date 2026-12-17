# StarPilot v24 model catalog — Mazda TI1 branch

Resource source: `firestar5683/StarPilot-Resources`, branch `Models`, root `model_names_v24.json`.

Target model runtime:
- Manifest generation: v24 (the target ModelManager requests only v24).
- Target Tinygrad pin: `8611fe22a7fcc7d1928bbde19ded66277cb12f3e`.
- Models in manifest: 94.
- Artifact files found in the resource tree: 94/94.
- Behavior-version counts: v8: 7, v9: 3, v10: 5, v11: 30, v12: 11, v14: 1, v15: 28, v16: 9.
- Entries explicitly flagged as external-GPU: 12.
- Entries with a manifest SHA-256: 13.

**Interpretation:** “Not marked” means the v24 manifest does not set `uses_external_gpu: true`; it is not a separate runtime benchmark. “SHA-256: No” means the manifest did not publish a hash for that entry. Artifact presence does not prove a model is well-behaved on this Mazda or safe to road-test.

Do not expose v25 artifacts on this branch. Chestnut/Big models are not suitable for this Comma 4 configuration without the appropriate external GPU runtime.

## Manifest entries

| Model | Model ID | Behavior version | External GPU marked | v24 artifact on server | SHA-256 in manifest |
|---|---|---:|---|---|---|
| TR14 👀📡 | `tr14223` | v8 | Not marked | single PKL | No |
| TR15 👀📡 | `tr15223` | v8 | Not marked | single PKL | No |
| TR16 👀📡 | `tr16223` | v8 | Not marked | single PKL | Yes |
| LeTR 👀📡 | `letr223` | v8 | Not marked | single PKL | No |
| Space Lab 2 👀📡 | `spacelab22223` | v8 | Not marked | single PKL | No |
| Vikander 👀📡 | `vikander223` | v8 | Not marked | single PKL | No |
| Filet-O-Fish 👀📡 | `fof223` | v9 | Not marked | single PKL | No |
| Vegetarian-Filet-O-Fish 👀📡 | `vfof223` | v9 | Not marked | single PKL | No |
| Down To Ride 👀📡 | `dtr223` | v8 | Not marked | single PKL | No |
| Down To Ride v6 👀📡 | `dtr6223` | v10 | Not marked | single PKL | No |
| UV DTR v6 👀📡 | `uvdtr6223` | v10 | Not marked | single PKL | No |
| Steam Powered 👀📡 | `sp2223` | v10 | Not marked | single PKL | No |
| Falling Phoenix 👀📡 | `fp223` | v10 | Not marked | single PKL | No |
| Kumar's Vibe 👀📡 | `kv223` | v10 | Not marked | single PKL | No |
| Green Watermelon v3 👀📡 | `gwm3223` | v11 | Not marked | single PKL | No |
| Green Watermelon v5 👀📡 | `gwm5223` | v11 | Not marked | single PKL | No |
| Green Watermelon v6 👀📡 | `gwm6223` | v11 | Not marked | single PKL | No |
| Green Watermelon v8 👀📡 | `gwm8223` | v11 | Not marked | single PKL | No |
| Green Watermelon v9 👀📡 | `gwm9223` | v11 | Not marked | single PKL | No |
| Cool Green Watermelon 👀📡 | `cgwm223` | v11 | Not marked | single PKL | No |
| Firehose 👀📡 | `bd223` | v11 | Not marked | single PKL | No |
| Neurips 👀📡 | `nr223` | v11 | Not marked | single PKL | No |
| The Cool People v2 👀📡 | `tcp2223` | v11 | Not marked | single PKL | No |
| The Cool People v3 👀📡 | `tcp3223` | v11 | Not marked | single PKL | No |
| Fly By Wire 👀📡 | `fbw223` | v11 | Not marked | single PKL | No |
| Nevada 👀📡 | `nevada223` | v11 | Not marked | single PKL | No |
| Watermelon Indigo v4 👀📡 | `wmi4223` | v11 | Not marked | single PKL | No |
| Watermelon Indigo v5 👀📡 | `wmi523` | v11 | Not marked | single PKL | No |
| Watermelon Indigo v6 👀📡 | `wmi623` | v11 | Not marked | single PKL | No |
| Watermelon Indigo v7 👀📡 | `wmi723` | v11 | Not marked | single PKL | No |
| Watermelon Indigo v7 👀📡 | `wmi7223` | v11 | Not marked | single PKL | No |
| Watermelon Indigo v8 👀📡 | `wmi823` | v11 | Not marked | single PKL | No |
| Watermelon Indigo v9 👀📡 | `wmi923` | v11 | Not marked | single PKL | No |
| Watermelon Indigo v10 👀📡 | `wmi1023` | v11 | Not marked | single PKL | No |
| Watermelon Indigo v11 👀📡 | `wmi1123` | v11 | Not marked | single PKL | No |
| CD210 👀📡 | `cd21023` | v11 | Not marked | single PKL | No |
| Off Policy v2 👀📡 | `op223` | v12 | Not marked | single PKL | No |
| Off Policy v3 👀📡 | `op323` | v12 | Not marked | single PKL | No |
| Off Policy v4 👀📡 | `op423` | v12 | Not marked | single PKL | No |
| Off Policy v5 👀📡 | `op523` | v12 | Not marked | single PKL | No |
| Off Policy v6 👀📡 | `op623` | v12 | Not marked | single PKL | No |
| Off Policy v7 👀📡 | `opv73` | v12 | Not marked | single PKL | No |
| Off Policy v8 👀📡 | `opv83` | v12 | Not marked | single PKL | No |
| Off Policy v9 👀📡 | `opv93` | v12 | Not marked | single PKL | No |
| Off Policy v10 👀📡 | `opv103` | v12 | Not marked | single PKL | No |
| Off Policy v11 👀📡 | `opv113` | v12 | Not marked | single PKL | No |
| Off Policy v12 👀📡 | `opv123` | v12 | Not marked | single PKL | No |
| Off Policy v13 👀📡 | `opv133` | v14 | Not marked | single PKL | No |
| Off Policy v16 👀📡 | `op163` | v15 | Not marked | single PKL | No |
| Off Policy v16 Deep 👀📡 | `op16d3` | v15 | Not marked | multipart | No |
| Off Policy v16 Deep V2 👀📡 | `op16dv23` | v15 | Not marked | multipart | No |
| RL V1 Lateral Only 👀📡 | `rlv1dl3` | v15 | Not marked | multipart | No |
| Deep RL 3 👀📡 | `deeprl33` | v15 | Not marked | multipart | No |
| Deep RL 3 V3 👀📡 | `deeprl333` | v15 | Not marked | multipart | No |
| Rebel Legion 👀📡 | `rl343` | v15 | Not marked | multipart | No |
| Divided RL 👀📡 | `drl3` | v15 | Not marked | multipart | No |
| No PP 👀📡 | `nopp3` | v15 | Not marked | multipart | No |
| Toby RL 👀📡 | `tobyrl3` | v15 | Not marked | multipart | No |
| Michael RL 👀📡 | `michael-rl3` | v15 | Not marked | multipart | No |
| Michael RL V2 👀📡 | `michael-rl23` | v15 | Not marked | multipart | No |
| Karnbir 👀📡 | `karnbir3` | v15 | Not marked | multipart | No |
| Karnbir V2 👀📡 | `karnbir23` | v15 | Not marked | multipart | No |
| Macrostiff 👀📡 | `ms23` | v11 | Not marked | single PKL | No |
| Plan Plus v2 👀📡 | `pp2223` | v11 | Not marked | single PKL | No |
| Dark Souls v2 👀📡 | `ds2223` | v11 | Not marked | single PKL | No |
| North Nevada v2 👀📡 | `nn2223` | v11 | Not marked | single PKL | No |
| South Carolina 👀📡 | `sc23` | v11 | Not marked | single PKL | No |
| Pop Model 👀📡 | `pop23` | v11 | Not marked | single PKL | No |
| Pop Model V2 👀📡 | `pop223` | v11 | Not marked | single PKL | No |
| Nuggets in Dijon 👀📡 | `nid223` | v11 | Not marked | single PKL | No |
| Kerrygold 👀📡 | `kerrygold223` | v9 | Not marked | single PKL | No |
| Deep RL 3 V2 👀📡 | `deeprl3v23` | v15 | Not marked | multipart | No |
| Rebellious Hope 👀📡 | `rh3` | v15 | Not marked | multipart | No |
| GYHU 👀📡 | `gyhu3` | v15 | Not marked | multipart | No |
| Regret Driven Framework 👀📡 | `rdfv23` | v15 | Not marked | multipart | No |
| Regret Driven Framework V2 👀📡 | `rdf23` | v15 | Not marked | multipart | No |
| Regret Driven Framework V4 👀📡 | `rdf43` | v15 | Not marked | multipart | No |
| Regret Driven Framework V3 👀📡 | `rdf33` | v15 | Not marked | multipart | No |
| Regret Driven Framework V5 👀📡 | `rdf53` | v15 | Not marked | multipart | No |
| Regret Driven Framework V6 👀📡 | `rdf63` | v15 | Not marked | multipart | No |
| Terrific Super Fantastic 👀📡 | `tsf` | v15 | Not marked | multipart | No |
| Terrific Super Fantastic Do Over 👀📡 | `tsfdo` | v15 | Not marked | multipart | No |
| Lebowski 👀📡 | `lebowski3` | v15 | Yes | multipart | Yes |
| TT Driving 👀📡 | `tt-driving` | v15 | Yes | multipart | Yes |
| Tee Time 👀📡 | `tee-time` | v15 | Yes | multipart | Yes |
| BMRLNAP V2 👀📡 | `bmrlnapv2` | v16 | Yes | multipart | Yes |
| Happy Birthday 👀📡 | `happybirthday` | v16 | Yes | multipart | Yes |
| Be Right Here 👀📡 | `berightthere` | v16 | Yes | multipart | Yes |
| Remove AvgPool V4 👀📡 | `remove-avgpoolv4` | v16 | Yes | multipart | Yes |
| Remove AvgPool V3 👀📡 | `remove-avgpoolv3` | v16 | Yes | multipart | Yes |
| Remove AvgPool V2 👀📡 | `remove-avgpoolv2` | v16 | Yes | multipart | Yes |
| Remove AvgPool V1 👀📡 | `remove-avgpoolv1` | v16 | Yes | multipart | Yes |
| RDF Driving 👀📡 | `rdf-driving` | v16 | Yes | multipart | Yes |
| Sad 😢 | `sad` | v16 | Yes | multipart | Yes |

## Device validation still required

1. Refresh the v24 manifest while parked.
2. Keep the built-in model selected as rollback.
3. Download one candidate at a time, verify the Manager's artifact hash/format checks, then restart modeld while parked.
4. Confirm stable `modelV2` publication and inspect logs at both camera resolutions.
5. Do not use a model on-road until it has passed device and controlled vehicle validation.
