// Preloaded into the controller. HILL_CLIMBER_FAKE_DEATH is `<how>:<event type>`: what
// happens when the ledger line of that event is about to be written.
const fs = require("node:fs");

const [how, type] = process.env.HILL_CLIMBER_FAKE_DEATH.split(":");
const write = fs.writeFileSync;
let done = false;
fs.writeFileSync = (target, data, ...rest) => {
  if (done || !Buffer.isBuffer(data) || !data.includes(`"type":"${type}"`)) return write(target, data, ...rest);
  done = true;
  if (how === "after") write(target, data, ...rest);
  if (how === "torn" || how === "full") write(target, data.subarray(0, data.length / 2), ...rest);
  if (how === "full") throw Object.assign(new Error("ENOSPC: no space left on device, write"), { code: "ENOSPC" });
  process.kill(process.pid, "SIGKILL");
};
require("node:module").syncBuiltinESMExports();
