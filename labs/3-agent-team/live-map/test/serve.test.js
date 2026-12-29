import assert from "node:assert/strict";
import { request } from "node:http";
import { after, before, test } from "node:test";
import { server } from "../serve.js";

// fetch() tidies up "../" before sending it, so this asks for the exact path.
const get = (path, headers = {}) =>
  new Promise((resolve, reject) => {
    const { port } = server.address();
    request({ host: "127.0.0.1", port, path, headers }, (response) => {
      let body = "";
      response.on("data", (part) => (body += part));
      response.on("end", () => resolve({ status: response.statusCode, body }));
    })
      .on("error", reject)
      .end();
  });

before(() => new Promise((resolve, reject) => server.on("error", reject).listen(0, "127.0.0.1", resolve)));
after(() => server.close());

test("opens the map page", async () => {
  const page = await get("/");
  assert.equal(page.status, 200);
  assert.match(page.body, /id="map"/);
});

test("only serves files from this folder", async () => {
  assert.equal((await get("/../README.md")).status, 404);
  assert.equal((await get("/%2e%2e/README.md")).status, 404);
  assert.equal((await get("/.gitignore")).status, 404);
});

test("only answers to this computer's own name", async () => {
  assert.equal((await get("/", { host: "localhost:8000" })).status, 200);
  assert.equal((await get("/", { host: "example.com:8000" })).status, 404);
});
