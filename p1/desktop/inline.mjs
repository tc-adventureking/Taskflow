import fs from "node:fs";
import path from "node:path";
const html = fs.readFileSync("dist/index.html", "utf8");
const data = (f) => fs.readFileSync(path.join("dist", f), "utf8");
const standalone = html
  .replace(
    /<script type="module" crossorigin src="([^"]+)"><\/script>/g,
    (_, p) => '<script type="module">' + data(p).replace(/<\/script/gi, "<\\/script") + "</script>",
  )
  .replace(
    /<link rel="stylesheet" crossorigin href="([^"]+)">/g,
    (_, p) => "<style>" + data(p) + "</style>",
  );
if (standalone.includes('crossorigin src="./assets') || standalone.length < 250000)
  throw new Error("inlining failed");
const out = path.resolve(process.argv[2] || "../view/board.html");
fs.mkdirSync(path.dirname(out), { recursive: true });
fs.writeFileSync(out, standalone);
console.log("inline", out, standalone.length);
