#!/bin/bash
# smoke: live (needs a GPU)
# The torch toolset's smoke test (specs/gcp.md, m4): SAM 2.1 from a point and SAM
# 3.1 from text each segment a disc of known area on the GPU, from the image's own
# weights.
set -euo pipefail

HF_HUB_OFFLINE=1 python3 - <<'PY'
import torch
from PIL import Image, ImageDraw
from transformers import Sam2Model, Sam2Processor, Sam3Model, Sam3Processor

MODELS = "/opt/torch/models"
assert torch.cuda.is_available(), "PyTorch sees no GPU"
gpu = torch.cuda.get_device_name()

# A red disc of radius 100 on green.
image = Image.new("RGB", (512, 384), (90, 140, 90))
ImageDraw.Draw(image).ellipse((156, 92, 356, 292), fill=(220, 40, 30))


def check(name, masks):
    assert len(masks) == 1, f"{name} found {len(masks)} discs, expected 1"
    area = int(masks[0].sum())
    assert abs(area - 31416) < 31416 * 0.05, f"{name}'s mask is {area} pixels, expected about 31416"


with torch.inference_mode():
    processor = Sam2Processor.from_pretrained(f"{MODELS}/sam2.1")
    model = Sam2Model.from_pretrained(f"{MODELS}/sam2.1").to("cuda")
    inputs = processor(images=image, input_points=[[[[256, 192]]]], input_labels=[[[1]]], return_tensors="pt").to("cuda")
    outputs = model(**inputs, multimask_output=False)
    check("SAM 2.1", processor.post_process_masks(outputs.pred_masks.cpu(), inputs["original_sizes"].cpu())[0][0])

    processor = Sam3Processor.from_pretrained(f"{MODELS}/sam3.1")
    model = Sam3Model.from_pretrained(f"{MODELS}/sam3.1", dtype=torch.bfloat16).to("cuda")
    inputs = processor(images=image, text="red circle", return_tensors="pt").to("cuda", torch.bfloat16)
    outputs = model(**inputs)
    check("SAM 3.1", processor.post_process_instance_segmentation(
        outputs, threshold=0.5, mask_threshold=0.5, target_sizes=inputs["original_sizes"].tolist())[0]["masks"])

print(f"torch: SAM 2.1 and SAM 3.1 segmented on {gpu} with PyTorch {torch.__version__}")
PY
