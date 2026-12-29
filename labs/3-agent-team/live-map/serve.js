// Serves this folder to your own computer, so the browser can open the map.
import { readFile, realpath } from "node:fs/promises";
import { createServer } from "node:http";
import { extname, join, sep } from "node:path";
import { fileURLToPath } from "node:url";

const root = await realpath(fileURLToPath(new URL(".", import.meta.url)));
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json" };

export const server = createServer(async (request, response) => {
  try {
    // Only answer to this computer's own name, so another website can't point its address here and read your files.
    if (!/^(localhost|127\.0\.0\.1)(:\d+)?$/.test(request.headers.host ?? "")) throw new Error("wrong address");
    const path = decodeURIComponent(request.url.split("?")[0]);
    const file = await realpath(join(root, path === "/" ? "index.html" : path));
    const hidden = file.slice(root.length).split(sep).some((part) => part.startsWith("."));
    if (!file.startsWith(root + sep) || hidden) throw new Error("not in this folder");
    const body = await readFile(file);
    response.writeHead(200, { "Content-Type": `${types[extname(file)] ?? "text/plain"}; charset=utf-8` });
    response.end(body);
  } catch {
    response.writeHead(404).end("Not found");
  }
});

if (process.argv[1] && (await realpath(process.argv[1])) === (await realpath(fileURLToPath(import.meta.url)))) {
  const port = Number(process.env.PORT ?? 8000);
  server.listen(port, "127.0.0.1", () => console.log(`Open http://localhost:${port}`));
}
