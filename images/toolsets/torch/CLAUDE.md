- PyTorch's CUDA build is in `/opt/torch`, a locked uv environment first on PATH
  (`python3`, ahead of Homebrew's), with transformers and pillow-heif (HEIC photos:
  `pillow_heif.register_heif_opener()`). A project environment can't see it; you own
  `/opt/torch`, so add packages with
  `uv pip install --python /opt/torch/.venv <package>`. `pip3` is Homebrew's Python's.
- SAM weights, for transformers' `from_pretrained`: `/opt/torch/models/sam2.1`
  (`Sam2Model`, `Sam2VideoModel`: points and boxes, images and video) and
  `/opt/torch/models/sam3.1` (`Sam3Model`: text prompts, images only; load it with
  `dtype=torch.bfloat16`). To follow a text prompt through a video, give SAM 3.1's
  boxes to SAM 2.1.
