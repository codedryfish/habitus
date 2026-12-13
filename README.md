# Habitus

A private, single-person wardrobe for a Mac or Linux machine. Keep track of garments, plan what to wear, schedule care, save looks and see what gets used. The interface runs from a local SQLite snapshot. Rules choose garments. An optional local ComfyUI process photographs the idea of a saved look.

## First run

Use Python 3.11 or newer, a local filesystem, and a machine with IANA timezone data. Run these commands from a checkout.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -c requirements.lock '.[dev]'
cp habitus.example.toml habitus.local.toml
.venv/bin/python seed_demo.py
./hab serve
```

Open [Habitus on loopback](http://127.0.0.1:8765). The demo has 30 fictional pieces with locally generated photos, wear histories, care reminders, a shopping list and three saved looks. Select **Looks → Render** to generate a portrait after configuring ComfyUI. The seed refuses to overwrite an existing wardrobe.

For an empty wardrobe, skip the seed step. To keep the demo separate, set `HABITUS_DATA=data/demo` for both the seed and server commands. To switch to a fresh wardrobe later, stop the process and run `HABITUS_DATA=data/personal ./hab serve`. Use the same environment for CLI commands. The quickest way to start is **Wardrobe → Add photos**. You can also use **Add piece** for manual entry or **Import** for CSV and JSON.

## Photo inbox

1. Open [Photo inbox](http://127.0.0.1:8765/#inbox). Drop a batch, paste an image or select several files. On a phone you can use **Take photo**. Use one garment or one pair of shoes per image, ideally centred in good light. JPEG, PNG and WebP work on all hosts. A Mac host also accepts HEIC and HEIF through its local image converter.
2. Each photo becomes a draft immediately. Exact duplicate files already in the wardrobe or inbox are skipped. Failed uploads are reported individually. It is safe to leave after the uploads finish. Analysis continues while the server runs.
3. Review the suggestions inline. Each edit is saved locally. Changing colour or category updates the suggested name until you type your own. Clear the name to restore automatic naming. Apply a category or register to all photos or just the ticked ones. The default register is the first configured key.
4. Choose **Add ready** to accept every ready draft, or tick specific photos and use **Add selected**. Missing categories stay in the inbox. Only accepted pieces enter recommendations, care and totals. Open any piece in Wardrobe to edit more details later.

Drafts are persisted in SQLite with re-encoded images under the configured data folder's `inbox/` directory. Staged edits update the inbox portion of the snapshot without repeated weather requests. Acceptance adds the selected garments in one transaction, generates distinct slugs even for identical names and refreshes the full snapshot. Discard only affects selected drafts.

### Optional local image recognition

On Apple silicon, set `vision_model` to an **existing local MLX vision model directory** and `vision_python` to the Python executable of an environment with `mlx_vlm` installed. See [the config example](habitus.example.toml). The local helper was tested with MLX-VLM 0.7.12 and a 4-bit Qwen vision model. It processes a thumbnail at a time, disables model downloads and telemetry, and exits after 60 seconds idle by default. No photo is sent to a remote API. The model supplies tentative category, type and colour only. Check its guesses. Manual corrections take priority even if suggestions arrive later.

Without that model the inbox can still sample a colour and recognise garment words in filenames. Use the batch category control for camera filenames such as IMG_0012. A failed analysis leaves an editable draft with a retry action.

The photo CLI can also import a whole folder. Run `inbox analyse` to drain the local queue when the web service is stopped. The service normally handles this automatically. Use the draft IDs returned by `inbox`.

```sh
./hab inbox add ./wardrobe-photos
./hab inbox add coat.jpg shoes.png
./hab inbox
./hab inbox analyse
./hab inbox edit 1 2 --fields '{"register":"street"}'
./hab inbox edit 1 --fields '{"name":"Field coat","category":"outerwear","colours":["Olive"]}'
./hab inbox accept 1 2
./hab inbox retry 3
./hab inbox discard 4
```

The browser posts each photo to `/api/inbox` as multipart field `file`. GET returns the inbox. PATCH takes `ids` and a `fields` object. DELETE discards a list of `ids`. POST to `/api/inbox/accept` or `/api/inbox/retry` with `{"ids":[1,2]}` to approve or reanalyse a selection.

## Configuration and privacy

The [sample TOML](habitus.example.toml) mirrors [the defaults](habitus/config.py). Copy it to `habitus.local.toml` or point `HABITUS_CONFIG` to another TOML file. Relative paths resolve from the working directory. Restart after changes. `HABITUS_DATA` overrides the data folder. The default render folder follows it. Keep any custom render directory exclusive to Habitus.

- The default example uses London, Europe/London and GBP. Change the city label, coordinates, timezone and currency together. Only latitude, longitude, timezone and daily field choices go to Open-Meteo. Set `weather_enabled = false` before seeding for offline operation.
- Use stable register keys and change their labels freely. Assign one register per garment. The first key is the default. The built-in home key uses indoor rules. Additional keys get normal outdoor rules and a neutral atelier scene. Reassign existing pieces before removing a key.
- Set `host` to a specific loopback, LAN, ULA or Tailscale IP. The server rejects wildcard and public binds, public clients and cross-origin writes. Use the built-in single worker. There is **no user authentication**. Everyone who can reach the private port can read and change the wardrobe. Use host firewall rules or Tailscale access controls, keep ComfyUI private, and never forward either port to the internet.
- The only external service contacted by Habitus is [Open-Meteo](https://open-meteo.com/). Each attempt is recorded in `data/egress.log` before sending. Network redirects and environment proxies are disabled. Local ComfyUI requests are audited separately in `data/render.log`. Retailer URLs open only through an explicit browser link. The app never fetches prices or remote photos.
- DM Sans and IBM Plex Mono are bundled with their OFL notices in [static/fonts](habitus/static/fonts). No browser CDN, cloud model, analytics or external scripts are used.

## Import

Download [template.csv](habitus/static/template.csv) from the import dialogue. Use UTF-8, one header row, comma delimiters and normal CSV quoting. An optional UTF-8 BOM is accepted.

```csv
slug,name,category,subcategory,brand,model,colours,fibre,care_class,fit,size,condition,location,state,register,price,currency,purchased,photo,notes
slate-overshirt,Slate overshirt,jacket,mid,North Fell,Field,Charcoal|Grey,Merino wool,wool,Relaxed,M,good,home,in-wardrobe,street,145,GBP,2025-10-04,,Horn buttons
```

- A new row needs a name and category. Supply a lowercase, hyphenated slug for reliable future updates. Missing slugs derive from names. Valid categories are `suit`, `shirt`, `knit`, `bottom`, `outerwear`, `jacket`, `shoes` and `accessory`. Use `long`, `overcoat` or `parka` in subcategory for cold coats and `mock` for a mock neck.
- Header case, punctuation and spaces are normalised. Examples include Item Name, Type, Color, Fabric, Care, Cost, Purchase Date and Context. See [ingest.py](habitus/ingest.py) for aliases. Unknown fields, duplicate slugs, bad dates, unknown registers and invalid values are flagged before the batch commits.
- Use ISO dates, numeric prices, uppercase currency codes and primary colour first. Separate colours with a pipe, or use a JSON array. JSON input accepts one object or an array. A matching slug updates supplied fields. Blank cells preserve existing values. JSON null clears nullable fields.
- Browser imports can reference a local photo key returned by `POST /api/photos`. The CLI also accepts photo paths relative to the import file, inside its directory tree. Photos are re-encoded without EXIF, with a 2200 px main image and a 520 px thumbnail. Limits are 12 MiB and 36 megapixels per upload, 4 MiB and 5000 rows per import.
- Preview with `--preview`. An invalid row stops the whole batch. The browser always previews before offering **Import pieces**. A committed batch is validated again inside a write transaction.

## CLI

The checkout launcher `./hab` uses the project's virtual environment and current source. Installing the package also provides `hab` on the virtual environment's PATH. Commands print JSON. Examples assume the demo and the example register keys.

```sh
./hab list knit
./hab show merino-rollneck
./hab wear merino-rollneck work --note "Client meeting"
./hab home merino-rollneck
./hab at merino-rollneck storage
./hab import habitus/static/template.csv --preview
./hab import habitus/static/template.csv
./hab add garments.json
./hab update merino-rollneck changes.json
./hab photo merino-rollneck jumper.jpg
./hab delete unused-slug
./hab proposals
./hab wear-outfit work merino-rollneck pleated-trousers
./hab save-look "Friday" work merino-rollneck pleated-trousers
./hab looks
./hab render 1
./hab render all --enqueue-only
./hab renders
./hab care-due
./hab care-add event.json
./hab care-update 1 changes.json
./hab care-done 1
./hab care-cancel 2
./hab shopping
./hab shop-add purchase.json
./hab shop-update 1 changes.json
./hab shop-drop 1
./hab stats
./hab refresh
```

A garment patch can be as small as `{"state":"retired"}`. Only unreferenced garments can be deleted. Use `wear --day YYYY-MM-DD --weather "..."` with a slug for history. An event file might contain `{"item":"merino-rollneck","kind":"inspect","due_date":"2027-02-01","detail":"Check cuffs"}`. A shopping entry might contain `{"item":"Felt slippers","category":"shoes","register":"home","price":72,"status":"pending"}`. Set the category and optionally the register to link an entry to a gap. Dropped entries stay in the archive.

## How the snapshot is built

[Versioned migrations](habitus/migrations) run in order at startup with foreign keys and WAL enabled. SQLite is authoritative. `generate.py`, `hab refresh`, the refresh button, successful writes and the service timer rebuild the snapshot. A file lock serialises publishers across the service and CLI. Forecast requests run outside the DB transaction. Publication uses a same-directory temporary file, fsync and atomic replacement. If storage fails after a committed write, refresh before retrying.

- Each wear counts once per garment and local date. Today's wear sets worn and in-transit. After two calendar days the next recompute returns still-worn items home. Backdated entries only add history.
- [Recommendations](habitus/proposals.py) use the daily high. Below 10 °C calls for a long coat, 10–18 °C a mid coat, and warmer days a standalone top. A knit is preferred below 15 °C. At 50% rain or above, suede is excluded and wool coats are preferred. Without a forecast the app uses neutral layers and displays the error. A suit can fill the lower-body slot. Only one shirt or knit is chosen.
- The engine filters by register, availability and repair state, then ranks rest, weather suitability, preferred style, longest rest and slug. Default rest is one calendar day with overrides in the rotation section. Forced reuse is stated. Missing slots become gaps linked to pending or approved purchases.
- [Care rules](habitus/care.py) use wear counts since the last clean or cancellation, six wears for wool knits and five for cashmere. Leather conditioning recurs after 90 days. After-wear reminders cover wiping leather, dry brushing suede and airing wool coats. Off-season wool coats get a cleaning reminder. Unique rule keys prevent duplicate reminders. Follow the garment label.
- The dashboard counts item-days, including today, across 14 and 30 local dates. Cost per wear uses lifetime wears and excludes missing prices and unworn items. Totals are split by currency without FX estimates. The needs-data list requires a missing photo plus missing fibre or colours.

## Local rendering

Start a private ComfyUI instance with a compatible checkpoint already installed. Set `comfy_url` and `checkpoint` to its base address and exact model filename. The default is `http://127.0.0.1:8189`. Use a plain SDXL-compatible checkpoint with integrated CLIP and VAE. An optional `diffusers_model` selects a local Diffusers folder on installations that provide DiffusersLoader. For SDXL Turbo try 4 steps, guidance 1.0 and a 640 × 768 sample. No models are bundled or downloaded.

[The adapter](habitus/render.py) submits a local graph of loader, positive and negative CLIP encoders, empty latent, KSampler, VAE decode and SaveImage. The prompt includes the actual colours, names, fibres and register scene. The seed is `base_seed + 7919 × outfit_id`. Keep the model, settings, garment descriptions and backend fixed for repeatable results. The seed fixes the starting noise. Different hardware, precision or model loading can still change individual pixels. The model can simplify garment details or vary the crop. A fully black frame fails the job and leaves any previous portrait on disk.

The worker polls history, retrieves the PNG and centre-crops an 832 × 1216 portrait. `data/renders/outfit-1.original.png` retains the source. If cropping fails, the original also serves as the finished image. The queue survives restart and failed jobs can be retried. The UI polls status. `hab render` drains jobs itself unless given `--enqueue-only`. Inspect `render.log` and `renders.json` for errors. A replacement adapter implements `generate(job) -> bytes`.

## HTTP and operations

All write bodies use JSON except the multipart photo field `file`. The frontend reads `GET /api/snapshot`. `GET /api/items` accepts register, category, colour, fibre and q. CRUD routes use `/api/items/{slug}`, `/api/care/{id}` and `/api/shopping/{id}`, with POST to the collection. Care DELETE cancels. Shopping DELETE archives. `POST /api/import` accepts text, format and commit. `POST /api/wear-outfit` and `POST /api/save-outfit` accept an items array of slugs, register and, for saved looks, name. `POST /api/render` takes outfit_id or the string all. `GET /api/renders` reports status. `POST /api/refresh` returns the rebuilt snapshot.

For systemd, install the checkout and virtual environment under `/opt/habitus`, create a dedicated habitus system user and group, and copy the example configuration to `/etc/habitus.toml`. Install [the service](deploy/habitus.service) in `/etc/systemd/system/` and run `sudo systemctl daemon-reload` followed by `sudo systemctl enable --now habitus`. Use the same config and data environment variables when running CLI commands as that user.

For Docker on Linux, use host networking to preserve loopback and the private bind. Mount a named volume for storage and a read-only config. On platforms without host networking use the plain process or systemd. Avoid wildcard port publishing.

```sh
docker build -t habitus .
docker run --rm --network host -v habitus-data:/var/lib/habitus \
  -v "$PWD/habitus.local.toml:/app/habitus.local.toml:ro" habitus
```

Stop writers before backing up the whole data directory, any separate render folder and local config. Keep backups private. Never commit runtime data. To restore, replace those folders while stopped, then refresh. The app does not encrypt local storage. Use operating system access controls and disk encryption.

## Checks

```sh
.venv/bin/python -m pytest -q
.venv/bin/ruff check .
.venv/bin/ruff format --check .
```

Tests use temporary databases, frozen dates, mocked HTTP and offline fixtures. [CI](.github/workflows/checks.yml) runs Python 3.11 and 3.13 checks plus a network-disabled container smoke test. Refresh the dependency constraints with `uv pip compile pyproject.toml --extra dev --universal --output-file requirements.lock --no-header`.
