import fs from 'node:fs';
import assert from 'node:assert/strict';
const manifest=JSON.parse(fs.readFileSync(new URL('../project-manifest.schema.json',import.meta.url)));
assert.equal(manifest.properties.schema.const,'lumo/project@1');
assert.equal(manifest.properties.model.pattern,'\\.(glb|gltf)$');
assert.deepEqual(Object.keys(manifest.properties.tools.properties),['walk','linear','surface','budget']);
console.log(JSON.stringify({status:'PASS',schema:manifest.$id,tools:Object.keys(manifest.properties.tools.properties)}));
