#!/usr/bin/env python3
"""
Canvas render helper for Tom Dix — draw to-scale technical diagrams.

Usage:
    python3 canvas_render.py --slug my-diagram --caption 'Description' --out output.png

Or import and use:
    from canvas_render import render_variants
    render_variants(slug='my-diagram', caption='Description', diagram_data=...)
"""

import argparse
import sys
from pathlib import Path
from datetime import datetime


def render_variants(slug, caption, diagram_data=None, measurements=None):
    """
    Render a to-scale technical diagram and save to canvas.
    
    Args:
        slug: filename-safe identifier
        caption: human-readable description
        diagram_data: optional dict with drawing instructions
        measurements: optional dict with dimensions in mm
        
    Returns:
        Path to the created PNG/SVG file
    """
    try:
        import matplotlib
        matplotlib.use('Agg')  # Non-interactive backend
        import matplotlib.pyplot as plt
        import matplotlib.patches as patches
        use_matplotlib = True
    except ImportError:
        use_matplotlib = False
    
    # Generate timestamp
    timestamp = datetime.now().strftime('%Y-%m-%dT%H-%M-%S')
    filename = f"{timestamp}__{slug}"
    
    canvas_dir = Path(__file__).parent.parent / "canvas"
    items_dir = canvas_dir / "items"
    items_dir.mkdir(parents=True, exist_ok=True)
    
    if use_matplotlib:
        # Matplotlib rendering
        fig, ax = plt.subplots(figsize=(10, 8))
        ax.set_aspect('equal')
        ax.grid(True, alpha=0.3)
        ax.set_xlabel('mm')
        ax.set_ylabel('mm')
        ax.set_title(caption)
        
        if diagram_data:
            # Draw custom data
            for item in diagram_data.get('lines', []):
                ax.plot(item['x'], item['y'], label=item.get('label'), 
                       linewidth=2, marker='o', markersize=4)
            
            for poly in diagram_data.get('polygons', []):
                polygon = patches.Polygon(poly['points'], closed=True, 
                                         fill=False, edgecolor='blue', linewidth=2)
                ax.add_patch(polygon)
        elif measurements:
            # Simple dimension diagram from measurements
            width = measurements.get('width', 100)
            height = measurements.get('height', 100)
            ax.plot([0, width, width, 0, 0], [0, 0, height, height, 0], 
                   'b-', linewidth=2, marker='o')
            ax.text(width/2, -10, f'{width}mm', ha='center', fontsize=10)
            ax.text(-10, height/2, f'{height}mm', ha='right', va='center', 
                   rotation=90, fontsize=10)
        else:
            # Default demo: simple rectangle
            ax.plot([0, 100, 100, 0, 0], [0, 0, 50, 50, 0], 
                   'b-', linewidth=2, marker='o')
            ax.text(50, -5, '100mm', ha='center', fontsize=10)
            ax.text(-5, 25, '50mm', ha='right', va='center', rotation=90, fontsize=10)
        
        if diagram_data and 'lines' in diagram_data:
            ax.legend()
        
        output_path = items_dir / f"{filename}.png"
        plt.tight_layout()
        plt.savefig(output_path, dpi=150, bbox_inches='tight')
        plt.close()
    else:
        # SVG fallback (lightweight, no dependencies)
        output_path = items_dir / f"{filename}.svg"
        
        width = 800
        height = 600
        
        svg_lines = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
            f'  <rect width="{width}" height="{height}" fill="#f9f9f9"/>',
            f'  <text x="{width/2}" y="30" text-anchor="middle" font-size="18" font-family="sans-serif">{caption}</text>',
        ]
        
        # Simple demo diagram (rectangle with dimensions)
        scale = 3  # 3px per mm
        ox, oy = 200, 150  # origin offset
        rect_w, rect_h = 100, 50
        
        if measurements:
            rect_w = measurements.get('width', 100)
            rect_h = measurements.get('height', 50)
        
        # Draw rectangle
        svg_lines.append(f'  <rect x="{ox}" y="{oy}" width="{rect_w*scale}" height="{rect_h*scale}" '
                        f'fill="none" stroke="blue" stroke-width="2"/>')
        
        # Dimension annotations
        svg_lines.append(f'  <line x1="{ox}" y1="{oy-20}" x2="{ox+rect_w*scale}" y2="{oy-20}" '
                        f'stroke="black" stroke-width="1" marker-end="url(#arrowhead)"/>')
        svg_lines.append(f'  <text x="{ox+rect_w*scale/2}" y="{oy-25}" text-anchor="middle" '
                        f'font-size="12" font-family="monospace">{rect_w}mm</text>')
        
        svg_lines.append(f'  <line x1="{ox-20}" y1="{oy}" x2="{ox-20}" y2="{oy+rect_h*scale}" '
                        f'stroke="black" stroke-width="1"/>')
        svg_lines.append(f'  <text x="{ox-30}" y="{oy+rect_h*scale/2}" text-anchor="middle" '
                        f'font-size="12" font-family="monospace" '
                        f'transform="rotate(-90 {ox-30} {oy+rect_h*scale/2})">{rect_h}mm</text>')
        
        # Grid
        for i in range(0, width, 50):
            svg_lines.append(f'  <line x1="{i}" y1="0" x2="{i}" y2="{height}" '
                           f'stroke="#ddd" stroke-width="1"/>')
        for i in range(0, height, 50):
            svg_lines.append(f'  <line x1="0" y1="{i}" x2="{width}" y2="{i}" '
                           f'stroke="#ddd" stroke-width="1"/>')
        
        svg_lines.append('</svg>')
        output_path.write_text('\n'.join(svg_lines))
    
    # Write caption sidecar
    caption_path = items_dir / f"{filename}.txt"
    caption_path.write_text(caption)
    
    # Rebuild index.html
    sys.path.insert(0, str(Path(__file__).parent))
    from build_canvas import build_canvas
    build_canvas()
    
    print(f"Rendered: {output_path}")
    print(f"Caption: {caption_path}")
    
    return output_path


def main():
    parser = argparse.ArgumentParser(description='Render diagram to canvas')
    parser.add_argument('--slug', required=True, help='Filename-safe identifier')
    parser.add_argument('--caption', required=True, help='Human-readable description')
    parser.add_argument('--out', help='Output path (optional, auto-generated if omitted)')
    parser.add_argument('--width', type=float, help='Width in mm')
    parser.add_argument('--height', type=float, help='Height in mm')
    
    args = parser.parse_args()
    
    measurements = {}
    if args.width:
        measurements['width'] = args.width
    if args.height:
        measurements['height'] = args.height
    
    output = render_variants(
        slug=args.slug,
        caption=args.caption,
        measurements=measurements if measurements else None
    )
    
    print(f"\nSaved to: {output}")


if __name__ == '__main__':
    main()
