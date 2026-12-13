#!/usr/bin/env python3
"""Generate static canvas/index.html from items/ directory."""

from pathlib import Path
from datetime import datetime

def build_canvas():
    canvas_dir = Path(__file__).parent.parent / "canvas"
    items_dir = canvas_dir / "items"
    items_dir.mkdir(exist_ok=True)
    
    # Find all images
    images = sorted(items_dir.glob("*.png"), reverse=True)
    images += sorted(items_dir.glob("*.svg"), reverse=True)
    images.sort(reverse=True)  # Newest first by filename
    
    # Build HTML
    html_parts = [
        '<!DOCTYPE html>',
        '<html lang="en">',
        '<head>',
        '  <meta charset="UTF-8">',
        '  <meta name="viewport" content="width=device-width, initial-scale=1.0">',
        '  <title>Canvas</title>',
        '  <style>',
        '    * { margin: 0; padding: 0; box-sizing: border-box; }',
        '    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;',
        '           background: #f5f5f5; padding: 1rem; }',
        '    .container { max-width: 900px; margin: 0 auto; }',
        '    h1 { margin-bottom: 1.5rem; color: #333; }',
        '    .item { background: white; margin-bottom: 2rem; padding: 1rem;',
        '            border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }',
        '    .item img { width: 100%; height: auto; border-radius: 4px; }',
        '    .caption { margin-top: 0.75rem; color: #555; font-size: 1rem; }',
        '    .date { margin-top: 0.25rem; color: #999; font-size: 0.875rem; }',
        '    @media (max-width: 600px) {',
        '      body { padding: 0.5rem; }',
        '      .item { padding: 0.75rem; }',
        '    }',
        '  </style>',
        '</head>',
        '<body>',
        '  <div class="container">',
        '    <h1>Canvas</h1>',
    ]
    
    for img in images:
        # Parse timestamp from filename: YYYY-MM-DDTHH-MM-SS__slug.ext
        stem = img.stem
        parts = stem.split('__', 1)
        timestamp_str = parts[0]
        slug = parts[1] if len(parts) > 1 else stem
        
        # Format date
        try:
            dt = datetime.strptime(timestamp_str, '%Y-%m-%dT%H-%M-%S')
            date_display = dt.strftime('%Y-%m-%d %H:%M:%S')
        except:
            date_display = timestamp_str
        
        # Read caption
        caption_file = items_dir / f"{stem}.txt"
        caption = caption_file.read_text().strip() if caption_file.exists() else slug
        
        html_parts.extend([
            '    <div class="item">',
            f'      <img src="items/{img.name}" alt="{caption}">',
            f'      <div class="caption">{caption}</div>',
            f'      <div class="date">{date_display}</div>',
            '    </div>',
        ])
    
    if not images:
        html_parts.append('    <p style="color: #999;">No items yet.</p>')
    
    html_parts.extend([
        '  </div>',
        '</body>',
        '</html>',
    ])
    
    output = canvas_dir / "index.html"
    output.write_text('\n'.join(html_parts))
    print(f"Built {output} with {len(images)} item(s)")

if __name__ == '__main__':
    build_canvas()
