# Cloud GPU

- **A cloud GPU (Modal) renders the same stages, the laptop assembles.** What it took on the third presale film:
  Blender of the same version for Linux in the image; the inputs on a volume with every Windows path in a JSON turned
  into the container's; the project copied into the container (builders resolve their own path and refuse output
  outside ROOT/out, so a symlink farm fails); OpenImageDenoise on the GPU, because the containers lack OptiX's
  denoiser weights (`nvoptix.bin`) (as of 2026-12-04) and every render failed at the denoise step; frames downloaded to where the local
  pipeline looks for them, so it skips Blender and only publishes and assembles. Modal runs GPU functions only with a
  payment method on file, and raises the usage limit when one is added (as of 2026-12-04): set the usage limit to the free credit and
  the spend limit to 0 so nothing is charged (as of 2026-12-04). In Git Bash, `modal volume` remote paths need `MSYS_NO_PATHCONV=1` (as of 2026-12-04).
  The fourth film's Shorts (2026-12-09) found a shorter way, with builders that hold Windows paths: mirror the laptop's
  paths in the container instead of rewriting them (inputs at `/D:/tmp/...`, HOME at `/C:/Users/<name>`, `C:` and `D:`
  links in the builder's working folder so its own `"D:/tmp/..."` strings land on the same files, `/c` and `/d` links
  for the paths Blender turns them into). Take each stage's command, frames, size and samples from the local render
  script's own functions, so the two paths cannot differ. Add a startup script that prints every image, library, font
  or sound file the scene points at and the container lacks (Blender only warns), and expect none before `--final`. A
  builder that picks the OptiX denoiser while it builds fails a dry run in a container without a GPU: dry-run that one
  on the smallest GPU. A builder whose output path is a literal relative to the current folder fails there: derive it
  from the file (`HERE.parents[1] / "out/..."`). Measured: 1,340 upright 1080x1920 frames at 2.0-4.7 s a frame on L40S
  (4 cores, 16 GiB), 21 minutes wall clock, about $4.32 with the dry run and a four-frame measure per stage (as of 2026-12-09), against
  6.6 hours estimated on the laptop. Offer it for any final render longer than an hour.
- **OptiX can be missing altogether** (2026-12-27, driver 620.70.10: no `libnvoptix.so` in L40S, A10, L4 or H100
  containers; Cycles says "OptiX initialization failed with error code 7804" and finds no OPTIX device). Pick the
  device with a loop over OPTIX then CUDA instead of asserting OPTIX. Measured on CUDA: a 36,000-instance garden at
  1920x1080, 128 samples, motion blur, 6-8 s a frame on L40S; 519 frames on 8 containers took 9.4 minutes of wall
  clock and $2.33. Short retimed clips: pack the animated scene into one file (`pack_all`, no path mirroring needed),
  render fractional source frames with `frame_set(int, subframe=)` and scale the shutter by the speed-up.
- **EEVEE does not run on Modal** (2026-12-30). A film drawn with EEVEE (`BLENDER_EEVEE`, `--gpu-backend opengl`) needs EGL from the driver, and
  Modal says "GPU capability \"graphics\" isn't supported on Starter or Team plans": Blender finds no display or falls to the CPU (llvmpipe). Check the
  render engine before offering Modal; only Cycles goes there. `modal billing summary` shows how much of the monthly credit is left.
- **An EEVEE film can still go to Modal by switching the same scene to Cycles** (2027-01-02, 4,257 frames at 1920x1080): at 128 samples with GPU
  OpenImageDenoise on L40S the look matched the approved EEVEE preview (same materials, AgX, sun and HDRI), 4.4 s a frame. 48 samples smeared fine floor
  texture. Leave `use_persistent_data` OFF when objects are hidden and shown again through `hide_render`: with it on, materials whose objects came back
  rendered pure black (slides, posts, roofs), which a frame count, an open-every-file check and a one-frame flash scan all passed. Faces that coincide
  exactly (bars sliding through each other) are black in Cycles and only flicker in EEVEE: offset them by a centimetre. Check by comparing every sixth
  frame with the preview for spots that are dark now and bright there, and look at the crops.
- **EEVEE at 1920x1080 can overflow the shadow pool** that a 270p preview never fills: the log says "Shadow buffer full" and shadows drop out of the
  picture. Set `eevee.shadow_pool_size = "512"`, render a dozen frames over the film first, and grep the log for the words.
