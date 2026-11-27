"""Generate Windows .ico and .png icons for TollXpert Smart Audit Bot."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw


def generate_icons() -> None:
    root = Path(__file__).resolve().parents[2]
    icons_dir = root / "assets" / "icons"
    icons_dir.mkdir(parents=True, exist_ok=True)

    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Dark charcoal rounded badge with lime green border
    draw.rounded_rectangle(
        [(16, 16), (240, 240)],
        radius=48,
        fill=(27, 34, 44, 255),
        outline=(34, 197, 94, 255),
        width=12,
    )
    # Lime green checkmark
    draw.line([(68, 134), (110, 176), (190, 82)], fill=(34, 197, 94, 255), width=22, joint="curve")
    # Blue accent node
    draw.ellipse([(172, 168), (212, 208)], fill=(59, 130, 246, 255))

    png_path = icons_dir / "tollxpert_bot.png"
    ico_path = icons_dir / "tollxpert_bot.ico"
    img.save(png_path, format="PNG")
    img.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Generated {png_path} and {ico_path}")


if __name__ == "__main__":
    generate_icons()
