// Makes the edits listed in HILL_CLIMBER_FAKE_EDITS, a JSON object such as
// {"r1c2": {"src/a.txt": "text", "photo.bin": {"base64": "/w=="}, "old.txt": null}}.
import { mkdirSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";

export class Codex {
  startThread({ workingDirectory }) {
    return {
      async runStreamed(prompt) {
        const candidate = `r${prompt.match(/round (\d+)/i)[1]}c${prompt.match(/candidate (\d+)\/\d+/i)[1]}`;
        const edits = JSON.parse(process.env.HILL_CLIMBER_FAKE_EDITS)[candidate] ?? {};
        for (const [name, content] of Object.entries(edits)) {
          const path = join(workingDirectory, name);
          mkdirSync(dirname(path), { recursive: true });
          rmSync(path, { force: true });
          if (content?.symlink) symlinkSync(content.symlink, path);
          else if (content !== null) writeFileSync(path, content.base64 ? Buffer.from(content.base64, "base64") : content);
        }
        async function* events() {
          yield { type: "thread.started", thread_id: `scripted-${candidate}` };
          yield { type: "item.completed", item: { type: "agent_message",
            text: JSON.stringify({ mechanism: candidate, hypothesis: "scripted edit", summary: "scripted edit" }) } };
          yield { type: "turn.completed",
            usage: { input_tokens: 20, cached_input_tokens: 0, output_tokens: 10, reasoning_output_tokens: 0 } };
        }
        return { events: events() };
      },
    };
  }
}
