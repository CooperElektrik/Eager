import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const extRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("package.json declares expected commands and language", () => {
  const pkg = JSON.parse(fs.readFileSync(path.join(extRoot, "package.json"), "utf8"));
  assert.equal(pkg.name, "eager-script-vscode");
  const cmds = pkg.contributes.commands.map((c) => c.command);
  assert.ok(cmds.includes("eager.warpAndPlay"));
  assert.ok(cmds.includes("eager.showReferences"));
  assert.ok(cmds.includes("eager.restartServer"));
  assert.equal(pkg.contributes.languages[0].id, "eager-script");
});

test("grammar and language configuration files are valid JSON", () => {
  const grammar = JSON.parse(
    fs.readFileSync(path.join(extRoot, "syntaxes", "eager-script.tmLanguage.json"), "utf8"),
  );
  assert.equal(grammar.scopeName, "source.eager-script");

  const langCfg = JSON.parse(
    fs.readFileSync(path.join(extRoot, "language-configuration.json"), "utf8"),
  );
  assert.ok(Array.isArray(langCfg.autoClosingPairs));
});

test("compiled extension bundle exists and is non-empty", () => {
  const bundlePath = path.join(extRoot, "out", "extension.js");
  const stat = fs.statSync(bundlePath);
  assert.ok(stat.isFile() && stat.size > 1024);
});
