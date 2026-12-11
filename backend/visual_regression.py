import asyncio
import json
import uuid
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops
from backend.paths import data_root, artifact_paths


VISUAL_DIR = data_root() / 'visual'


def compare_png(baseline, current):
    with Image.open(BytesIO(baseline)) as base_image, Image.open(BytesIO(current)) as current_image:
        base = base_image.convert("RGBA")
        now = current_image.convert("RGBA")
        if base.size != now.size:
            return {"status": "incompatible", "changedPixels": None, "changedPercent": None, "diff": None}
        difference = ImageChops.difference(base, now).convert("RGB")
        red, green, blue = difference.split()
        maximum = ImageChops.lighter(ImageChops.lighter(red, green), blue)
        pixels = sum(maximum.histogram()[26:])
        percent = round(100 * pixels / (base.width * base.height), 2)
        output = BytesIO()
        difference.save(output, format="PNG")
        return {"status": "changed" if percent > 0.5 else "matched", "changedPixels": pixels,
                "changedPercent": percent, "diff": output.getvalue()}


async def check_visual(page, *, test_id, target_url, variant="original", directory=None):
    try:
        uuid.UUID(test_id)
    except ValueError as error:
        raise ValueError("A saved test ID is required for visual comparison.") from error
    if variant not in ("original", "changed", "flaky"):
        raise ValueError("Invalid visual baseline key.")
    use_legacy = directory is None
    directory = Path(directory or VISUAL_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    key = f"{test_id}-{variant}"
    baseline = directory / f"{key}-baseline.png"
    metadata_path = directory / f"{key}.json"
    if use_legacy and not metadata_path.is_file():
        for candidate in artifact_paths('visual', f'{key}.json'):
            if candidate.is_file():
                metadata_path = candidate
                baseline = candidate.parent / f'{key}-baseline.png'
                break
    current_name = f"{key}-{uuid.uuid4()}-current.png"
    current = await page.screenshot(animations="disabled", caret="hide")
    (directory / current_name).write_bytes(current)
    urls = {"baselineUrl": f"/visual/{baseline.name}", "currentUrl": f"/visual/{current_name}"}
    if not metadata_path.is_file():
        baseline.write_bytes(current)
        metadata_path.write_text(json.dumps({"targetUrl": target_url, "variant": variant,
            "createdAt": datetime.now(timezone.utc).isoformat()}), encoding="utf-8")
        return {"status": "baseline_created", **urls, "changedPercent": 0}
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if metadata.get("targetUrl") != target_url or not baseline.is_file():
        return {"status": "incompatible", "reason": "The saved test URL or baseline changed. Create a new visual baseline.", **urls}
    comparison = await asyncio.to_thread(lambda: compare_png(baseline.read_bytes(), current))
    if comparison["status"] == "incompatible":
        return {"status": "incompatible", "reason": "The screenshot dimensions changed.", **urls}
    diff_name = f"{key}-{uuid.uuid4()}-diff.png"
    (directory / diff_name).write_bytes(comparison.pop("diff"))
    return {**comparison, **urls, "diffUrl": f"/visual/{diff_name}"}
