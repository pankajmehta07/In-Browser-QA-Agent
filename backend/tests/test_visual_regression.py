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


@pytest.mark.parametrize('color,changed', [((25, 25, 25), 0), ((26, 0, 0), 16), ((0, 26, 0), 16), ((0, 0, 26), 16)])
def test_pixel_threshold_is_strict_and_checks_every_rgb_channel(color, changed):
    result = compare_png(png('black'), png(color))
    assert result['changedPixels'] == changed


def test_alpha_only_changes_preserve_existing_rgb_comparison_semantics():
    def rgba(alpha):
        output = BytesIO()
        Image.new('RGBA', (4, 4), (100, 100, 100, alpha)).save(output, format='PNG')
        return output.getvalue()
    assert compare_png(rgba(0), rgba(255))['changedPixels'] == 0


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
