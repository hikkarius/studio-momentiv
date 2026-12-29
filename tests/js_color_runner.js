// Runs VxColor from frontend/js/vx/fx.js in Node (no browser) for tests/test_preview_render_parity.py.
// stdin: JSON list of [preset, strength]; stdout: JSON list of what the phone's SVG filter gets: {r, b, m}.
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const sandbox = { window: {}, Math, Number, Object, Array, String };
sandbox.VxParts = sandbox.window.VxParts = {};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "frontend", "js", "vx", "fx.js"), "utf8"), sandbox, { filename: "fx.js" });
process.stdout.write(JSON.stringify(JSON.parse(fs.readFileSync(0, "utf8")).map(([p, k]) => sandbox.window.VxColor.spec(p, k))));
