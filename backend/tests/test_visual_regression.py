from io import BytesIO

import pytest
from PIL import Image

from backend.visual_regression import check_visual, compare_png


def png(color):
    output = BytesIO()
    Image.new("RGB", (4, 4), color).save(output, format="PNG")
    return output.getvalue()


def test_compare_png_detects_changed_and_incompatible_screens():
    assert compare_png(png("red"), png("red"))["status"] == "matched"
    assert compare_png(png("red"), png("blue"))["status"] == "changed"
    output = BytesIO()
    Image.new("RGB", (2, 2), "red").save(output, format="PNG")
    assert compare_png(png("red"), output.getvalue())["status"] == "incompatible"


@pytest.mark.asyncio
async def test_visual_baseline_is_created_then_compared(tmp_path):
    class Page:
        async def screenshot(self, **_):
            return png("green")
    test_id = "00000000-0000-0000-0000-000000000001"
    first = await check_visual(Page(), test_id=test_id, target_url="https://example.com/", directory=tmp_path)
    second = await check_visual(Page(), test_id=test_id, target_url="https://example.com/", directory=tmp_path)
    assert first["status"] == "baseline_created"
    assert second["status"] == "matched"
    assert (tmp_path / second["diffUrl"].split("/")[-1]).is_file()
