// Runs frontend/js/vertical_geometry.js in Node (no browser) for tests/test_preview_render_parity.py.
// stdin: JSON list of [cam, face, W, H, look]; stdout: JSON list of streamPlan() results.
// Text width is not measured here (no fonts in Node): nickSize() gets a fixed fake width, and the tests
// compare the nickname box only where it does not depend on the font.
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const fakeCtx = { font: "", measureText: (t) => ({ width: 20 * t.length }) };
const sandbox = { window: {}, document: { createElement: () => ({ getContext: () => fakeCtx }) }, Math, Number, Object, String };
vm.createContext(sandbox);
const src = fs.readFileSync(path.join(__dirname, "..", "frontend", "js", "vertical_geometry.js"), "utf8");
vm.runInContext(src, sandbox, { filename: "vertical_geometry.js" });
const G = sandbox.window.VerticalGeometry;

const cases = JSON.parse(fs.readFileSync(0, "utf8"));
const out = cases.map(([cam, face, W, H, look]) => {
  const p = G.streamPlan(cam, face, W, H, look);
  return { ...p, look: G.cleanLook(look) };
});
process.stdout.write(JSON.stringify(out));
