# SY Node Standard (v1)

One rule book for every SY node. `tests/run_selftest.py` enforces the parts marked [auto].

## 1. Names
| Thing | Rule | Example |
|---|---|---|
| Class id | `SY` + CamelCase name [auto] | `SYSeed` |
| Display name | `<Name> SY` [auto] | `Seed SY` |
| Menu folder | `SY/<Group>`, no emoji [auto] | `SY/Values` |
| Groups | Image, Text, Values, Logic, Resize, Utility, Editors, Notes | |
| Node file | `nodes/sy_<snake>.py` [auto] | `nodes/sy_seed.py` |
| Helper file | `nodes/_sy_<snake>.py` (no node inside) | `nodes/_sy_common.py` |
| Test file | `tests/test_sy_<snake>.py`, has `run()` that returns the number of checks [auto] | |
| JS folder | `js/<snake>/`, extension name `sy.<snake>` | `js/seed/` |
| CSS variables | `--sy-<token>` | `--sy-gold` |
| Server routes | `/sy/<snake>/...` | `/sy/seed/state` |
| User data | `<ComfyUI user dir>/sy/` | |
| Workflow files | `SY - <Title> v<N>.json` | `SY - Krea 2 Basic v1.json` |

Older repo `comfyui-stableyogi-prompt` uses `StableYogiPrompt` / category `StableYogi`. It stays as is. Its next version moves to `SY` names (ASSUMED, veto anytime).

## 2. Colours
- ONE file: `js/sy_theme.json` (it sits in js/ so the browser can load it). Python reads it through `nodes/_sy_common.py` (`theme()`). JS reads the same file.
- No hex colour inside a node file [auto]. Change a colour in the theme file only.
- Values come from the portal palette (skill `sy-brand`): gold `#d4a537` is the brand colour. Font DM Sans.
- Each group has a node colour and a body colour in `groups`.

## 3. Safety rules (every node)
1. Works headless: a run through the API gives the same result as the browser. No node needs JS to do its job.
2. No secret in a plain-text file.
3. No network call unless the user turns it on. No `requests`, `urllib`, `socket`, `http` [auto].
4. Every file write or open goes through `safe_join()` (path guard).
5. No code is downloaded or run at start-up.
6. No `eval`, `exec`, `compile`, `subprocess`, `os.system`, `os.startfile` [auto]. An audited exception goes into `ALLOW` in `tests/run_selftest.py` AND is written here.
   Audited exception: `nodes/_sy_folder_api.py` may call `os.startfile` (owner OK 2026-10-28). It opens a folder or a picture file that sits inside the ComfyUI output or input folder, nothing else.
   Audited exception: `nodes/_sy_download.py` may use `urllib` (Model Downloader SY, owner order 2026-11): only when the user presses a button, only https to Hugging Face, Civitai and GitHub (and their storage hosts), only .safetensors and .gguf files, never overwriting a file, with size and free disk space confirmed first.
   Audited exception: `nodes/_sy_tela_client.py` may use `urllib` (H3 Engine SY, 2026-12-06): only when the user picks the Tela engine on the node, only to 127.0.0.1 or localhost (any other host is refused), only to a Tela server the user started. Nothing is downloaded or uploaded.
7. Node modules do not import `comfy`, `folder_paths` or `server` at top level [auto]. Import inside the function. This keeps the logic testable without ComfyUI.
8. Every node has a `DESCRIPTION` [auto] and a test file [auto].
9. No AI-credit word in any file [auto] (core rule 14).
10. Before the first public release: scan with the registry scanner and fix every hit.

## 4. Node shape
- Pure function holds the logic (`resolve_seed(...)`). The class only wraps it. Tests call the pure function.
- Inputs get a safe `min`/`max`. Bad input raises a clear `ValueError`.
- Add `IS_CHANGED` when the output must change on every run.

## 4b. Result preview (automatic) and node buttons
- Every node gets a result preview for free: `__init__.py` calls `_sy_preview.wrap_all(NODE_CLASS_MAPPINGS)`. A node does nothing extra. The preview shows STRING, INT, FLOAT and BOOLEAN outputs as text, and IMAGE and MASK outputs as small JPEG thumbnails (the picture before the node is kept for the Hold: before button).
- Skipped by design: nodes with `INPUT_IS_LIST` or `OUTPUT_IS_LIST`, async or generator functions, nodes that already return their own `ui` dict, and the three info nodes. A node opts out with `SY_NO_PREVIEW = True` on its class. The whole feature stops with the environment variable `SY_NO_PREVIEW=1`.
- A preview error must never break a node: the wrapper catches it, prints one console line, and returns the plain result.
- Node buttons live in `js/sy_flagship.js` (one `SETUP[className]` function per node). They only change widget values or show information. Never add a button that runs a model, writes a file or opens a network connection.
- The two small web routes `/sy/flagship/size` and `/sy/flagship/textfiles` only read. The size comes from the same pure functions the nodes use.

## 5. Add a node (steps)
1. Write the behaviour list in plain words (clean-room: from the spec, never from GPL code).
2. Copy `docs/NODE-TEMPLATE.md` to `nodes/sy_<snake>.py`. Fill it.
3. Write `tests/test_sy_<snake>.py`.
4. Run `py -3.12 tests/run_selftest.py`. It must end `PASS`.
5. Add one line to `CHANGELOG.md`.
6. Commit as `Stable Yogi <noreply@stableyogi.com>`. Stage files by path.

## 6. Release gate
Owner OK on every public word. Selftest PASS. `os_home.py check` clean. Registry scanner clean. No push before the owner says.

## After a ComfyUI update: the master test
Every SY node sits in one of four test workflows in `master/`: `StableYogi-SY-Test-1-Text`, `-2-Picture`, `-3-Tools`, `-4-Numbers-Logic` (each has a matching `prompt_*.json` for the no-click check). Run `py -3.12 master/sy_master_check.py --port 8188`, or let the 3-hour watcher do it. A new node goes into the test too (see `master/README.md`).

PASS means all of this:
- Every SY node of every part ran, or says "needs a file" (a model or file this computer does not have).
- No node is broken and none waits behind a broken one.
- No SY node that ComfyUI knows is missing from the four prompts (the check lists it: add it).
One part not clean = the whole check is NOT CLEAN. The test proves a node runs with small test input. It does not prove a nice picture from a real model, and it does not test browser buttons (the watcher has a separate browser check).
