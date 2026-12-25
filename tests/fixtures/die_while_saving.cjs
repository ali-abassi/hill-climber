// Preloaded into the controller. HILL_CLIMBER_FAKE_DEATH is `<how>:<event type>`: what
// happens when the ledger line of that event is about to be written. `full` is a disk that
// stays full: half of the line is written, and nothing after it.
const fs = require("node:fs");

const [how, type] = process.env.HILL_CLIMBER_FAKE_DEATH.split(":");
const write = fs.writeFileSync;
const noSpace = () => Object.assign(new Error("ENOSPC: no space left on device, write"), { code: "ENOSPC" });
let full = false;
fs.writeFileSync = (target, data, ...rest) => {
  if (full) throw noSpace();
  if (!Buffer.isBuffer(data) || !data.includes(`"type":"${type}"`)) return write(target, data, ...rest);
  if (how === "after") write(target, data, ...rest);
  if (how === "torn" || how === "full") write(target, data.subarray(0, data.length / 2), ...rest);
  if (how !== "full") process.kill(process.pid, "SIGKILL");
  full = true;
  throw noSpace();
};
require("node:module").syncBuiltinESMExports();
