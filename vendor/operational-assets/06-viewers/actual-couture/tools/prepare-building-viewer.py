#!/usr/bin/env python3
"""Stage only public model/evidence assets for the static browser viewer.

Run from anywhere: python tools/prepare-building-viewer.py
This does not publish or expose the project folder. Publish viewer/ only with oopuo.
"""
import hashlib
import json
import shutil
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / 'viewer'
OUT = ROOT / 'design/amersfoort-building-reference-v01'
INPUT = ROOT / 'inputs/amersfoort-research'


def bag_url(layer, identifier):
    xml = '<fes:Filter xmlns:fes="http://www.opengis.net/fes/2.0"><fes:PropertyIsEqualTo><fes:ValueReference>identificatie</fes:ValueReference><fes:Literal>' + identifier + '</fes:Literal></fes:PropertyIsEqualTo></fes:Filter>'
    params = {'service': 'WFS', 'version': '2.0.0', 'request': 'GetFeature', 'typeNames': 'bag:' + layer, 'count': 2, 'outputFormat': 'application/json', 'FILTER': xml}
    return 'https://service.pdok.nl/lv/bag/wfs/v2_0?' + urllib.parse.urlencode(params)


def main():
    (SITE / 'assets').mkdir(exist_ok=True)
    (SITE / 'evidence').mkdir(exist_ok=True)
    (SITE / 'downloads').mkdir(exist_ok=True)
    provenance = []

    def copy(source, folder, stem=None, hashed=True):
        content = source.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        name = (stem or source.stem) + ('.' + digest[:12] if hashed else '') + source.suffix
        target = SITE / folder / name
        shutil.copy2(source, target)
        assert target.read_bytes() == content
        relative = str(target.relative_to(SITE))
        provenance.append({'public_file': relative, 'source_file': str(source.relative_to(ROOT)), 'sha256': digest, 'bytes': len(content)})
        return relative

    building = json.loads((INPUT / 'BAG-Langestraat-14-building.json').read_text())
    address = json.loads((INPUT / 'BAG-Langestraat-14-address-object.json').read_text())
    three = json.loads((INPUT / '3DBAG-Langestraat-14-building.json').read_text())
    assert len(building['features']) == len(address['features']) == 1
    assert building['features'][0]['properties']['identificatie'] == '0307100000334058'
    assert address['features'][0]['properties']['identificatie'] == '0307010000446836'
    assert three['id'] == 'NL.IMBAG.Pand.0307100000334058'
    verified = json.loads((OUT / 'verification.json').read_text())
    assert verified['status'] == 'PASS' and verified['native_blend_reopened'] and verified['glb_reopened_in_trimesh']
    manifest = {
        'title': 'Langestraat 14, Amersfoort — public exterior building model',
        'prepared_at_utc': datetime.now(timezone.utc).isoformat(),
        'model': copy(OUT / 'Amersfoort-Langestraat-14-building-reference.glb', 'assets', 'building'),
        'blend': copy(OUT / 'Amersfoort-Langestraat-14-building-reference.blend', 'downloads', 'building-source'),
        'poster': copy(OUT / 'Amersfoort-building-exterior.png', 'assets', 'exterior-poster'),
        'aerial': copy(OUT / 'Amersfoort-building-orthophoto-overlay.png', 'assets', 'bag-aerial-overlay'),
        'reference_pdf': copy(OUT / 'Amersfoort-Langestraat-14-building-research.pdf', 'downloads', 'building-evidence'),
        'point_cloud_source_year': three['feature']['CityObjects'][three['id']]['attributes']['b3_pw_datum'],
        'footprint_area_display': f"{verified['BAG_building_footprint_m2']:.1f}",
        'registered_address_area_m2': address['features'][0]['properties']['oppervlakte'],
        'registered_uses': address['features'][0]['properties']['gebruiksdoel'],
        'sources': {
            'three_d_bag': 'https://api.3dbag.nl/collections/pand/items/NL.IMBAG.Pand.0307100000334058',
            'bag_building': bag_url('pand', '0307100000334058'),
            'bag_address': bag_url('verblijfsobject', '0307010000446836'),
            'three_d_bag_license': 'https://creativecommons.org/licenses/by/4.0/',
        },
        'approved_interior_plan_obtained': False,
        'shop_interior_modelled': False,
        'limitations': ['Exterior reconstruction, not a measured interior or municipality-approved as-built plan.', '2023 point-cloud source; current alterations unverified.', 'Building outline is not a confirmed shop tenancy boundary.', 'Registered 289 m² includes both retail and residential use.'],
    }
    copy(INPUT / '3DBAG-Langestraat-14-building.json', 'evidence', '3dbag-building', hashed=False)
    copy(INPUT / 'BAG-Langestraat-14-building.json', 'evidence', 'bag-building', hashed=False)
    copy(INPUT / 'BAG-Langestraat-14-address-object.json', 'evidence', 'bag-address', hashed=False)
    (SITE / 'model.json').write_text(json.dumps(manifest, indent=2) + '\n')
    (SITE / 'evidence/provenance.json').write_text(json.dumps({'manifest': manifest, 'files': provenance, 'attribution': '3DBAG / 3D Geoinformation Research Group, TU Delft; CC BY 4.0. BAG via PDOK. Model presentation by CuttingEdge.'}, indent=2) + '\n')
    (SITE / 'robots.txt').write_text('User-agent: *\nDisallow: /\n')
    print(json.dumps({'status': 'PASS', 'site': str(SITE), 'staged_files': len(provenance), 'model': manifest['model'], 'sources': manifest['sources']}, indent=2))


if __name__ == '__main__':
    main()
