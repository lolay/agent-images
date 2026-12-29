# Test: `linux-gpu` runner

You're in a session on the `linux-gpu` runner type: a Linux container with an NVIDIA
GPU (an RTX PRO 6000, Blackwell, compute capability 12.0, on Cloud Run), thrown away
after the session. The point of this test is proof that work actually runs on that
GPU, through code compiled for it, and not quietly on the CPU or in software
rendering. If a check fails, record it and carry on. Time every step. Work in
`$AGENT_SCRATCH/runner-test` (`$HOME/runner-test` if that isn't set), and write outputs to
`tests/sessions/results/linux-gpu/<UTC timestamp>/` in the repo.

## 0. Watch the GPU the whole time

Before anything else, start logging in the background, every 100 ms, and keep it
running to the end:

```
nvidia-smi --query-gpu=timestamp,utilization.gpu,memory.used,power.draw,clocks.sm \
  --format=csv -lms 100 > gpu.csv &
```

For each step below, record the peak utilization and memory from `gpu.csv` during
that step's time window. A GPU step whose peak utilization stays under 20% fails,
whatever its own output says.

Much of this GPU work finishes in well under a second, too short to read in the
log. Where a measured run takes under 2 s on the GPU, run it again in a loop for at
least 5 s, synchronizing every iteration (`torch.cuda.synchronize()`,
`cudaDeviceSynchronize()`, `glFinish()`) so work doesn't queue up and outlive the
loop, and take the peak from that loop. Report times and rates from the measured
run, not the loop.

## 1. Facts

The shared facts (see [linux.md](linux.md), step 1), plus: `nvidia-smi` (GPU name,
memory, driver version, CUDA version the driver supports),
`nvidia-smi --query-gpu=compute_cap --format=csv`, `nvcc --version`, and where the
driver libraries come from (`agent-gpu-libs`, and `libcuda` under
`/usr/local/nvidia/lib64`, which Cloud Run mounts: it resolves through
`LD_LIBRARY_PATH`, not the `ldconfig` cache). Pass if the GPU is an RTX PRO 6000 with
compute capability 12.0 and the CUDA toolkit isn't newer than the driver supports.

## 2. CUDA compiled for this GPU

Write a small CUDA program: vector add plus a tiled matrix multiply in shared memory,
checked against a CPU result.

- Build it with `nvcc -arch=sm_120` and run it. Pass if the results match.
- Show what's inside with `cuobjdump --list-elf` (expect `sm_120`).
- Build it again for an older architecture only, without PTX
  (`-gencode arch=compute_80,code=sm_80`), and run it. It should fail with a "no
  kernel image" error: that's the failure an image gets when a package isn't built
  for Blackwell, and seeing it here proves the check above means something.
- Time the matrix multiply at 8192 by 8192 and report GFLOPS.

## 3. PyTorch on the GPU

Use the image's PyTorch (`python3`, in `/opt/torch`). Then, in a fresh `uv` virtual
environment, install PyTorch's CUDA build that matches the toolkit (look up the right
index URL; don't take the CPU wheel) and check that it passes the first check too: a
project with its own environment needs that.

- Pass if `torch.cuda.is_available()`, `torch.cuda.get_device_capability()` is
  `(12, 0)`, and `torch.cuda.get_arch_list()` includes `sm_120`.
- Benchmark an 8192 by 8192 matmul in bf16 and fp32 on the GPU (warm up first,
  synchronize, average 20 runs) against fp32 on the CPU, and report TFLOPS and the
  speedup.
- Train a small convolutional network on CIFAR-10 for one epoch on the GPU and
  record the time and final accuracy. Download it from Hugging Face's copy
  (`https://huggingface.co/api/datasets/uoft-cs/cifar10/parquet` lists its Parquet
  files), not cs.toronto.edu, which took 868 s at about 190 KB/s on 2026-11-13.
  Time the download separately from the step.

## 4. Graphics on the GPU, not in software

- `eglinfo -B` (or a minimal EGL program): on the device and surfaceless platforms
  the vendor and renderer must be NVIDIA, not Mesa or llvmpipe. The X11 platform
  on Xvfb is llvmpipe by design (no DRI3); record it, but it doesn't fail the check.
- `vulkaninfo --summary`: the device must be the RTX PRO 6000.
- Render offscreen with OpenGL through EGL (for example `moderngl` with
  `backend="egl"`): a lit, textured, spinning mesh, 300 frames at 1920 by 1080, saved
  as `spin.mp4` and one frame as `frame.png`. Record frames per second and the
  `GL_RENDERER` string. Encode `spin.mp4` with the image's `ffmpeg` on NVENC
  (`-c:v h264_nvenc`); if that fails, record the error, encode with `libx264`, and
  carry on. Record the encode time for each encoder you ran. Then force software rendering
  (`__EGL_VENDOR_LIBRARY_FILENAMES` pointing at Mesa, or `LIBGL_ALWAYS_SOFTWARE=1`)
  and render the same 300 frames for comparison.
- If `$DISPLAY` is set (Xvfb), run `vglrun glxinfo -B` and check the renderer is
  NVIDIA, then screenshot the display while the render runs to `display.png`.

## 5. An image off the GPU

Write a small path tracer in CUDA, compiled with `-arch=sm_120`: a few dozen spheres
of diffuse, metal and glass materials on a checkered ground plane under a sky, with
depth of field, 1920 by 1080, 256 samples per pixel, tone-mapped and written as
`cuda_render.png`. Run the same code compiled for the CPU (OpenMP is fine) at 16
samples per pixel and scale the time to 256. Record GPU and CPU seconds, rays per
second, and the speedup. Pass if the PNG shows the scene (not blank, not noise) and
the GPU's peak utilization during the render is above 90%.

## 6. Segmentation

With the image's own `python3` (`/opt/torch`), segment `cuda_render.png` through
transformers, from the weights in `/opt/torch/models`: SAM 2.1 with a point on one
sphere, SAM 3.1 with the text "ball". Record the seconds for each, once the model is
loaded, and save the masks over the render as `sam2.png` and `sam3.png`. Pass if both
ran on the GPU and each mask covers a sphere, not the whole frame. Then write a HEIC
with `pillow_heif` and read it back.

## 7. Git and report

Stop the logger. Commit the results directory (report, `gpu.csv`, PNGs, `spin.mp4`)
on the session's branch and push; no pull request. Write `report.md` in the format
from [README.md](README.md), with a GPU column in the check table (peak utilization
and memory per step). Embed `cuda_render.png` and `frame.png` at the top of the
report (`![...](cuda_render.png)`), so the branch shows them on GitHub. End the
session with the check table and a link to `cuda_render.png` on the branch.
