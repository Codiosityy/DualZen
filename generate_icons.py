"""Generate extension icons at required sizes."""
from PIL import Image, ImageDraw
import math

SIZES = [16, 32, 48, 96]

def create_icon(size):
    """Create a sync icon at the given size."""
    img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    
    # Colors
    purple = (139, 92, 246)  # #8b5cf6
    cyan = (6, 182, 212)     # #06b6d4
    
    center = size / 2
    radius = size * 0.35
    arrow_width = max(2, size // 12)
    
    # Draw two circular arc segments (sync arrows)
    bbox = [
        center - radius, center - radius,
        center + radius, center + radius
    ]
    
    # Top arc (purple)
    draw.arc(bbox, start=210, end=330, fill=purple, width=arrow_width)
    
    # Bottom arc (cyan)
    draw.arc(bbox, start=30, end=150, fill=cyan, width=arrow_width)
    
    # Arrow tips
    tip_size = max(3, size // 8)
    
    # Top right arrow tip
    angle_top = math.radians(330)
    tx = center + radius * math.cos(angle_top)
    ty = center + radius * math.sin(angle_top)
    draw.polygon([
        (tx, ty),
        (tx - tip_size, ty - tip_size//2),
        (tx - tip_size//2, ty + tip_size),
    ], fill=purple)
    
    # Bottom left arrow tip
    angle_bot = math.radians(150)
    bx = center + radius * math.cos(angle_bot)
    by = center + radius * math.sin(angle_bot)
    draw.polygon([
        (bx, by),
        (bx + tip_size, by + tip_size//2),
        (bx + tip_size//2, by - tip_size),
    ], fill=cyan)
    
    # Center dot
    dot_r = max(2, size // 10)
    draw.ellipse([
        center - dot_r, center - dot_r,
        center + dot_r, center + dot_r
    ], fill=(16, 185, 129))  # green #10b981
    
    return img

for s in SIZES:
    icon = create_icon(s)
    icon.save(f'extension/icons/icon-{s}.png')
    print(f'Created icon-{s}.png')

print('Done!')
