- Spirula Studio (`spirula`): Gaussian splat training, SfM, meshing and
  segmentation, on the GPU through Vulkan. `spirula train` never exits by default,
  since its web viewer stays up: pass `--disable-viewer 1 --keep-viewer-alive 0`.
  A device list that shows only `llvmpipe` means it fell back to the CPU.
- SAM 2.1 (points and boxes) and SAM 3 (those and text) run through it, with no
  PyTorch: `spirula sam segment` (an image) or `track` (a folder of frames), with
  `--model /opt/spirula/models/sam2.1_hiera_large_f16.ggml` or `sam3-q4_0.ggml`
  there. A box prompt is `--prompt-box`; `--box` is SAM 3's exemplar box. `track`
  paints the prompted objects black unless given `--keep-prompted`.
