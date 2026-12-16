# Upstream MetDetPy Inspection (Phase 0)

- Inspected repo: `https://github.com/LilacMeteorObservatory/MetDetPy`
- Pinned submodule commit: `a757ee45882b11a148a56f990e289fcaee2603e2` (`v2.7.0-4-ga757ee4`, tag context)
- Inspection date: 2026-03-15
- Scope: read-only source inspection (no vendor modifications). Evidence cites `vendor/MetDetPy/...` at the pinned commit.

## Executive findings (blockers / reality)

1. **No real-time event stream.** `detect_video()` runs a batch loop and returns a final `MDRF` (or saves JSON with `--save-path`). `--live-mode` only throttles loop speed (`LIVE_MODE_SPEED_CTRL_CONST=0.9`) to approximate real-time (`MetDetPy.py:236-243`, `MetLib/utils.py:23`). There is no stdout JSONL/per-event emitter.
2. **Real-time hook is possible without vendor edits** by running the upstream loop in-process and polling `meteor_collector.met_exporter.meteor_list` after each `meteor_collector.update(...)` and after `clear()` (collector appends finalized `SingleMDRecord`s; exporter uses a background thread joined on `clear()`).
3. **CWD-sensitive but manageable.** `MetLib/utils.py` resolves `./...` via `relative2abs_path()` against `RESOURCE_DIR` (MetDetPy package root), not process CWD (`utils.py:29-35,993-1004`). Model loading uses absolute/relative2abs resolution (`model.py:783-785,976-978`). `OpenCVMetVisu.stop()` always calls `cv2.destroyAllWindows()` (`metvisu.py:607-610`) — relevant to headless OpenCV.
4. **Source input is path/URL string passed to PyAV/OpenCV**; no custom HTTP header/options injection in wrappers. No reconnect logic. No dshow/avfoundation/v4l2 device abstraction.
5. **Mask convention:** grayscale/alpha loaded, thresholded at mid-range into binary 0/1 mask; white (high) => 1 (kept), black (low) => 0 (excluded). Applied by preprocess `mask_with`.
6. **License:** MPL-2.0 confirmed (`LICENSE`).

---

## 1) CLI and config keys (exact)

**Entrypoint:** `python MetDetPy.py <target> [args]` (`MetDetPy.py:349+`).

| Arg | Type / values | Behavior (source) |
|---|---|---|
| `target` (positional) | str | input video path/URL passed to loader (`MetDetPy.py:351-354`, passed to `detect_video`) |
| `--cfg`, `-C` | str, default `./config/m3det_normal.json` | config JSON loaded via `MainDetectCfg.from_json_file` (`401-406`) |
| `--mask`, `-M` | str, default None | mask image path (`358`) |
| `--start-time` | str, default None | passed as `time_range[0]` (`359-366`, `455`) |
| `--end-time` | str, default None | passed as `time_range[1]` |
| `--mode` | `backend`/`frontend`, default `frontend` | logger/tqdm mode (`367-372`) |
| `--debug`, `-D` | flag | debug logging (`373-377`) |
| `--visual`, `-V` | flag | OpenCV visual window (`379-383`) |
| `--resize` | str | overrides `cfg.loader.resize` (`385-388`, `409-413`) |
| `--exp-time` | str (`auto`/`real-time`/`slow`/numeric) | overrides `cfg.loader.exp_time` (`389-395`, `409-411`) |
| `--adaptive-thre` | `on`/`off` (optional const on) | only for BinaryCfg detectors (`396-403`, `416-419`) |
| `--bi-thre` | int | mutually exclusive with `--sensitivity` (`405-414`, `422-423`) |
| `--sensitivity` | str | (`411-414`, `420-421`) |
| `--recheck` | `on`/`off` | sets `cfg.collector.recheck_cfg.switch` (`424-429`, `425-427`) |
| `--provider` | `validate_provider_key` | `cpu`, `default`, `dml[:N]`, `cuda[:N]`, `coreml` (`model.py:27-29,70-105`); applied to recheck model and DL detector (`MetDetPy.py:57-60`) |
| `--live-mode` | `on`/`off` (optional const on) | pacing only (`437-443`, `432-436`, `236-243`) |
| `--save-path` | str | writes final MDRF JSON (`445-448`, `464-468`) |
| `--profile` | flag | stage timing profiler (`450-453`) |

**Config schema (dataclasses, `MetLib/metstruct.py`):**
- `MainDetectCfg`: `{loader: LoaderCfg, detector: DetectorCfg, collector: CollectorCfg}` (`573-577`).
- `LoaderCfg`: `name`, `wrapper`, `resize`, `exp_time`, `merge_func`, `grayscale`, `upper_bound?`, `continue_on_err`, `hwaccel?` (`337-347`).
- `DetectorCfg`: `name`, `window_sec`, `cfg` (`BinaryCfg|DLCfg|BrightnessCfg`) (`436-440`).
- `ModelCfg`: `name`, `weight_path`, `dtype`, `nms`, `warmup`, `pos_thre`, `nms_thre`, `multiscale_pred`, `multiscale_partition`, `providers_key?='default'`, `input_color_order='rgb'`, `num_threads=0`, `objectness_thre=0.25` (`365-383`).
- `CollectorCfg`: `meteor_cfg`, `recheck_cfg`, `positive_cfg` (`566-570`).
- `MDRF`: `version, basic_info, config, type, anno_size, results, performance?` (`580-593`).

**Example (m3det_normal.json):** `ThreadVideoLoader + PyAVVideoWrapper`, `hwaccel:null`, `resize:960`, `exp_time:"auto"`, `merge_func:"max"`, `grayscale:true`, M3Detector binary+hough+dynamic, recheck on with gate + YOLO model weights under `./weights/...`.

## 2) Mask convention

- `load_mask()` (`MetLib/fileio.py:258-321`): loads image (unchanged), picks alpha if present else grayscale; resizes to runtime size; thresholds at `max(dtype)/2` (or >0 for float) with `THRESH_BINARY`; returns `uint8` mask with values `{0,1}`.
- **Convention:** white/high pixels -> 1 (kept); black/low pixels -> 0 (excluded). 3-channel repeated when `grayscale=False`.
- Applied by loader preprocess: `self.preprocess.mask_with(self.mask)` when `self.mask_name` set (`videoloader.py:312-315`); mask passed to detector as `video_loader.mask` (`MetDetPy.py:133`).
- Visual mode also draws mask contour from `video_loader.mask` (MetDetPy.py:219-224).

## 3) Source and headers

- `PyAVVideoWrapper.__init__` (`videowrapper.py:182-193`): `av.open(video_name, options={'threads': str(os.cpu_count())}, hwaccel=self.video_decoder)`. **No custom HTTP headers / no user-supplied options / no format selection**. `video_name` can be any string PyAV/FFmpeg accepts (path or URL) — URL support is therefore delegated to FFmpeg/PyAV capability, but header injection is not supported by this wrapper.
- `OpenCVVideoWrapper` uses `cv2.VideoCapture(self.video_name, *api_preference, self.hwaccel)` (`videowrapper.py:103-127`) — also no header/options surface.
- Loader (`ThreadVideoLoader`/`VanillaVideoLoader`) takes `video_name` and passes through to wrapper (`videoloader.py:223-285,550-585`). No reconnect, no source-type branching, no header field.
- `continue_on_err` exists for read failures (`videoloader.py:276,396,627,638`), but no backoff/reopen.

## 4) Device inputs (dshow/avfoundation/v4l2 / injected frames)

- **No explicit device backend abstraction.** PyAV wrapper calls `av.open(video_name, ...)` with no `format=` argument; OpenCV wrapper calls `VideoCapture`. 
- FFmpeg device capture would normally require a format (`dshow`/`avfoundation`/`v4l2`) and device name; current wrapper cannot pass format/options. Therefore **USB/OBS virtual cam via device name is not supported by current MetDetPy wrappers without vendor changes**.
- No injected-frame-iterator / callback frame source interface in loader. Loader owns decode loop (`videoloader.start/pop/release`).
- Practical v1 implication: prefer network/file sources passable as URL/path. For local cameras, use an FFmpeg/OBS virtual-camera-to-RTSP/RTMP/local stream or an external bridge; true direct device capture requires either (a) upstream change (forbidden) or (b) our own loader path that does not reuse MetDetPy wrapper (possible only if we bypass `BaseVideoLoader` contract carefully).

## 5) Event hook and schema (MDRF)

- Loop (`MetDetPy.py:200-235`): decode frame -> `detector.update(x)` -> `lines,cates = detector.detect()` -> `meteor_collector.update(i, lines=lines, cates=cates)` -> visual/update; on end `meteor_collector.clear()`.
- Final result: `MDRF(version=VERSION, basic_info=video_info, config=cfg, type="prediction", anno_size=video_info.resolution, results=meteor_collector.met_exporter.meteor_list)` (`341-346`).
- `MeteorCollector` builds `MetExporter` (`collector.py:490-497`); on activations/ends exporter exports to `self.meteor_list` (`collector.py:841,915,927,943` etc.). `clear()` exports END_FLAG and joins export thread (`collector.py:706-717`).
- **Best read-only real-time hook:** after each `update()`, snapshot `len(exporter.meteor_list)` delta; also after `clear()`. No vendor mutation required. (Must account for exporter thread append timing; safest to check after update and after clear/join.)
- Record schema (`metstruct.py`):
  - `SingleMDRecord`: `start_time,end_time,video_size,target[],start_frame?,end_frame?` (`193-254`).
  - `MDTarget`: `start_frame,start_time,last_activate_frame,last_activate_time,num_pts,category,pt1,pt2,drct_loss,score,real_dist,drct_cv?,center_point_list,raw_score?,recheck_score?,relative_brightness?,aesthetic_score?` (`146-190`).
  - `MDRF.to_dict()` serializable; saved via `json.dump(result.to_dict(), ...)` (`MetDetPy.py:464-468`).

## 6) CWD and weights

- `RESOURCE_DIR` = packaged `sys.argv[0]` dir or MetDetPy repo root (`utils.py:27-35`). `relative2abs_path("./x")` -> `join(RESOURCE_DIR, x)` (`993-1004`). `CLIP_CONFIG_PATH` absolute (`34`).
- Class names loaded via `relative2abs_path("./global/class_name.txt")` (`46`).
- Model loader resolves relative weight paths via `relative2abs_path` (`model.py:783-785,976-978`); also checks LFS pointer.
- Detector stack/mixins also use relative2abs for some assets (grep shows `relative2abs_path` usage in Detector/model areas).
- **Implication:** importing/running from outside vendor dir is mostly safe for config/weights because paths are resolved against MetDetPy root. Main remaining CWD hazards are any code using raw relative paths not passed through resolver (must confirm during implementation) and visual debug window behavior. No `os.chdir()` in core path observed.
- **Worker-process isolation:** not strictly required for path resolution; still recommended if we need hard crash/GPU isolation or to contain OpenCV highgui/global state.

## 7) Providers

- `validate_provider_key` (`MetLib/model.py:70-105`): accepts `cpu`, `default`, `dml[:N]`, `cuda[:N]`, `coreml` (lowercased, optional non-negative GPU index). Raises `ArgumentTypeError` otherwise.
- `available_providers` (`model.py:38-67`): reads `ort.get_available_providers()`; returns canonical keys including `dml` when DML present, `cuda[:i]` per visible NVIDIA device via `ctypes.WinDLL("nvcuda.dll")` (Windows CUDA path), `coreml` when present.
- Backend maps to ONNX Runtime providers (`model.py:252-347`): `cpu->CPUExecutionProvider`, `coreml->CoreMLExecutionProvider` with CPU fallback, `dml->DmlExecutionProvider` (optionally device_id) with CPU fallback, `cuda[:N]->CUDAExecutionProvider` (device_id) with CPU fallback. Sets CPU intra-op thread count.
- MetDetPy applies `--provider` to both recheck model and DL detector cfg (`MetDetPy.py:57-60`).
- **Our resolver must align** with these keys/names and always preserve CPU fallback.

## 8) OpenCV headless risk

- `MetLib/metvisu.py` imports cv2 and defines `OpenCVMetVisu` which calls `cv2.waitKey`/`cv2.imshow` in `display_a_frame()` only when `flag` is true (`536-605`), but calls `cv2.destroyAllWindows()` unconditionally in `stop()` (`607-610`).
- `MetDetPy.detect_video()` always constructs `OpenCVMetVisu` and always calls `visual_manager.stop()` in `finally` (`173-176,291`). It only calls `display_a_frame()` when `visual_mode` is true (`214-234`).
- **Conclusion:** `cv2.imshow` is not called during import or non-visual detection, but `cv2.destroyAllWindows()` is called on every run end/exception. This is a headless-OpenCV compatibility hazard. Safe options: use `opencv-python` (not headless) OR avoid calling MetDetPy's visual path by using our own loop/visual-manager shim (we control loop in adapter) OR guard `stop()` via monkeypatch/wrapper in our process.

## 9) Snapshot export / frame access

- Collector/exporter can produce stacked recheck images (`frame_cache`, `yolo_stack_source`, `recheck_cache.py`, `collector.py:611-623` and exporter stack logic). Exporter has stack health logs (`MetDetPy.py:299-307`).
- `ClipToolkit.py` exists (clip generation tooling) — likely offline clip extraction from MDRF results; not a live rolling 5s MP4 buffer.
- In our library-driven loop we receive `x` (current frame) every iteration and can access detector/collector state; this is the clean point to capture/stack PNG snapshots on event acceptance without double-decoding. No need to use MetDetPy visualizer.

## 10) Deps and licenses

- `requirements.txt` (upstream, pinned/minimal): `numpy>=2.0.0,<2.3.0`, `opencv-python<=4.12.0.88`, `onnxruntime>=1.18.0`, `onnxruntime-gpu>=1.18.0;sys_platform!='darwin'`, `av>=15.0.0`, `dacite>=1.9.0`, `tqdm`, `multiprocess>=0.70.18`, `pyobjc-framework-Cocoa; sys_platform=='darwin'`. Also `easydict` appears in packaging metadata (`make_package.py` has easydict hook) — verify import usage during Phase 1.
- Python packaging metadata: `>=3.9,<=3.12` (`make_package.py`).
- **Conflict with manifest draft:** upstream pins `opencv-python<=4.12.0.88` and includes both `onnxruntime` and `onnxruntime-gpu` in requirements (not split by extras). We must not copy this into base deps; we should split ORT by extras and keep opencv compatible with 4.12.0.88.
- **License:** `vendor/MetDetPy/LICENSE` is Mozilla Public License 2.0 (MPL-2.0). Root project must also be MPL-2.0 with NOTICE attribution and pinned commit.

---

## Proposed Phase 1+ adapter design (pending your approval)

### A. Adapter shape
- `src/meteortrack/detector/metdet_adapter.py` = only module importing `MetLib` / vendor code.
- Run as an in-process worker owned by a `multiprocessing.Process` (or dedicated thread only if Phase 1 proves safe) with a command/result queue. This gives: crash isolation, no `os.chdir()`, containment for cv2 highgui/global state, and clean stop semantics.
- Worker steps:
  1. Build absolute paths for config/mask/weights; load `MainDetectCfg` via upstream dataclasses.
  2. Normalize provider via our resolver -> set `cfg.collector.recheck_cfg.model.providers_key` and DL cfg provider as MetDetPy does.
  3. Construct loader/detector/collector/recheck loader/frame cache exactly like `detect_video()` but **without** `OpenCVMetVisu` and without `set_default_logger` side effects leaking into FastAPI.
  4. For each frame: `update/detect/collector.update`; poll exporter `meteor_list` delta and emit `MeteorEvent` messages (with timestamp/frame/confidence/category/line/score/raw record id).
  5. On event emission, capture current frame (and optional stack) for PNG snapshot export in our store.
  6. On stop/EOF: `collector.clear()`, drain final delta, send final summary.
- Batch/offline parity: optional code path that also writes MDRF JSON like upstream.

### B. Ingest design (v1)
- Primary: pass file/RTSP/RTMP/HTTP(S) URL directly to adapter as `video_name` (PyAV/FFmpeg decides). No double decode.
- `ResolvedStream` still produced by resolver chain for UI/health/logging; for direct/network URLs playable_url == original_source.
- `Streamlink/yt-dlp` optional `[streams]` extra resolves platform pages to playable URL (+ headers for yt-dlp). **Header limitation:** PyAV wrapper cannot pass HTTP headers; therefore header-bearing resolved URLs require either (a) ffmpeg headers embedded in URL only when supported, (b) local ffmpeg->pipe/localhost relay, or (c) small custom PyAV open wrapper in our adapter path (not vendor) that passes `options`/`format`. This is a Phase 0 finding that must drive Phase 2 design.
- Device inputs (`dshow/avfoundation/v4l2`, OBS virtual cam): **not natively supported by upstream wrapper**. v1 options: (1) recommend OBS Virtual Camera / RTSP bridge (no code risk), (2) implement our own device-capable source wrapper in adapter path (bypassing vendor wrapper but still using MetLib detector/collector) — preferred for the manifest’s device UX, but needs Phase 2 design.
- Reconnect: adapter/supervisor state machine around the worker; on EOF/error/backoff, re-resolve original source and restart worker.

### C. Mask/snapshot design
- Canonical mask JSON in our app; export PNG mask using MetDetPy convention (white=keep, black=exclude). 
- Snapshots: save PNG/JPG from in-memory frame on accepted event (and optional stacked frame from exporter cache) to `snapshots/`; no 5s MP4 ring buffer.

---

## Reconciled dependency pins (proposed)

```toml
[project]
requires-python = ">=3.11,<3.14"
dependencies = [
  "numpy>=2.0.0,<2.3.0",          # align with upstream
  "av>=15.0.0",
  "dacite>=1.9.0",
  "tqdm>=4.66.0",
  "fastapi>=0.115.0",
  "uvicorn[standard]>=0.32.0",
  "pydantic>=2.9.0",
  "websockets>=13.0",
  "opencv-python>=4.10.0,<=4.12.0.88", # align with upstream; HEADLESS RISK due to destroyAllWindows() in visualizer.stop()
  "multiprocess>=0.70.18",         # upstream uses it
  "easydict>=1.13",                # packaging hook references it; verify import before finalizing
]

[project.optional-dependencies]
cpu = ["onnxruntime>=1.18.0,<2"]
directml = ["onnxruntime-directml>=1.18.0; sys_platform == 'win32'"]
cuda = ["onnxruntime-gpu>=1.18.0; sys_platform != 'darwin'"]
openvino = ["onnxruntime-openvino>=1.18.0; sys_platform == 'linux'"]
streams = ["streamlink>=7.0.0", "yt-dlp>=2025.1.1"]

[tool.uv]
conflicts = [[{ extra = "cpu" }, { extra = "directml" }, { extra = "cuda" }, { extra = "openvino" }]]
```

**Notes / decisions needed:**
- Keep `opencv-python` (non-headless) for v1 because upstream `OpenCVMetVisu.stop()` always calls `destroyAllWindows()`; our adapter can avoid instantiating it, but non-headless is safest until we shim. Revisit headless after Phase 1 shim.
- Do NOT pin opencv 5.x. Upstream requires `<=4.12.0.88`.
- ORT versions are floor-aligned to upstream (1.18+) but not globally identical across extras; uv conflict prevents mixing.
- `onnxruntime` and `onnxruntime-gpu` must never be co-installed (upstream requirements do this; we must not).
- `easydict`/`pyobjc-framework-Cocoa` may be needed by upstream imports on some paths; confirm in Phase 1.

---

## Blockers / decisions for approval

1. **Device capture & header-bearing streams:** upstream wrapper cannot pass FFmpeg format/options/headers. Approve either (A) v1 device/headers via our own PyAV/open wrapper inside adapter (no vendor edit) or (B) v1.0 supports only URL/file and documents OBS/RTSP bridge for cameras.
2. **opencv headless:** keep non-headless `opencv-python<=4.12.0.88` for safety (recommended) vs headless + shim.
3. **Process model:** multiprocessing worker (recommended) vs in-process thread.
4. **TikTok/streams:** `streamlink/yt-dlp` can resolve URLs, but headered URLs may need adapter-side open options; confirm acceptable.
5. **GitHub publish:** deferred until Phase 6 approval; owner `R03LV1S`, repo `live-meteor-shower-tracker`, public (per manifest).

**Phase 0 complete. No feature code written. Awaiting your “GO Phase 1” (and decisions on blockers 1-4).**
