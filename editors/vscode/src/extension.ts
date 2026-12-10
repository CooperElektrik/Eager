import * as vscode from "vscode";
import {
  LanguageClient,
  LanguageClientOptions,
  ServerOptions,
} from "vscode-languageclient/node";

let client: LanguageClient | undefined;

/**
 * Split a command line into argv tokens, honouring single/double quotes and
 * backslash escapes (a simple shell-style tokenizer). Quoted segments may be
 * concatenated with unquoted text (e.g. `foo"bar baz"qux` -> `foobar bazqux`).
 */
function splitCommandLine(commandLine: string): string[] {
  const tokens: string[] = [];
  let current = "";
  let hasToken = false;
  let inSingle = false;
  let inDouble = false;
  let escaped = false;

  for (const ch of commandLine) {
    if (escaped) {
      current += ch;
      hasToken = true;
      escaped = false;
      continue;
    }
    if (ch === "\\" && !inSingle) {
      escaped = true;
      hasToken = true;
      continue;
    }
    if (ch === '"' && !inSingle) {
      inDouble = !inDouble;
      hasToken = true;
      continue;
    }
    if (ch === "'" && !inDouble) {
      inSingle = !inSingle;
      hasToken = true;
      continue;
    }
    if (!inSingle && !inDouble && /\s/.test(ch)) {
      if (hasToken) {
        tokens.push(current);
      }
      current = "";
      hasToken = false;
      continue;
    }
    current += ch;
    hasToken = true;
  }
  if (escaped) {
    current += "\\";
  }
  if (hasToken) {
    tokens.push(current);
  }
  return tokens;
}

/** Read the eager.* configuration fresh (never cache it at activation time). */
function freshConfig(): vscode.WorkspaceConfiguration {
  return vscode.workspace.getConfiguration("eager");
}

function buildServerOptions(workspaceFolder: string): ServerOptions {
  // Re-read config here, at client-creation time, so a restart picks up edits.
  const customServerPath = freshConfig().get<string>("server.path", "").trim();

  if (customServerPath) {
    const parts = splitCommandLine(customServerPath);
    if (parts.length > 0) {
      return {
        command: parts[0],
        args: [...parts.slice(1), "--stdio"],
        options: { cwd: workspaceFolder },
      };
    }
  }
  // Default: use uv run eager-script-lsp --stdio
  return {
    command: "uv",
    args: ["run", "--directory", workspaceFolder, "eager-script-lsp", "--stdio"],
    options: { cwd: workspaceFolder },
  };
}

function normalizeStringArg(value: unknown): string | undefined {
  if (typeof value !== "string") {
    return undefined;
  }
  const trimmed = value.trim();
  // Guard against the literal "undefined" a Command Palette invocation (or a
  // mis-wired caller) can otherwise smuggle into a request.
  if (!trimmed || trimmed === "undefined") {
    return undefined;
  }
  return trimmed;
}

function normalizeUriArg(value: unknown): vscode.Uri | undefined {
  if (value && typeof value === "object") {
    const candidate = value as { fsPath?: unknown; scheme?: unknown; toString?: unknown };
    if (typeof candidate.fsPath === "string" && typeof candidate.scheme === "string") {
      return value as vscode.Uri;
    }
  }
  const text = normalizeStringArg(value);
  if (!text) {
    return undefined;
  }
  try {
    return vscode.Uri.parse(text);
  } catch {
    return vscode.Uri.file(text);
  }
}

interface SceneLocation {
  line: number;
  character: number;
  sceneId: string;
}

const LABEL_LINE_RE = /^\s*##\s+(.*)$/;

/** Parse a `## Display --- scene_id` (or bare `## scene`) line. */
function parseLabelLine(lineText: string): { sceneId: string; character: number } | undefined {
  const match = LABEL_LINE_RE.exec(lineText);
  if (!match) {
    return undefined;
  }
  const rest = match[1];
  const separator = rest.indexOf("---");
  if (separator >= 0) {
    const sceneId = rest.slice(separator + 3).trim();
    if (!sceneId) {
      return undefined;
    }
    const character = lineText.indexOf(sceneId, lineText.indexOf("---"));
    return { sceneId, character: character >= 0 ? character : 0 };
  }
  const sceneId = rest.trim();
  if (!sceneId) {
    return undefined;
  }
  const character = lineText.indexOf(sceneId);
  return { sceneId, character: character >= 0 ? character : 0 };
}

/**
 * Find a scene label in *document*: the label matching *sceneId* when given,
 * otherwise the nearest label at or before *cursorLine*.
 */
function findSceneLocation(
  document: vscode.TextDocument,
  sceneId: string | undefined,
  cursorLine: number
): SceneLocation | undefined {
  if (sceneId) {
    for (let line = 0; line < document.lineCount; line++) {
      const parsed = parseLabelLine(document.lineAt(line).text);
      if (parsed && parsed.sceneId === sceneId) {
        return { line, character: parsed.character, sceneId: parsed.sceneId };
      }
    }
    return undefined;
  }
  for (let line = Math.min(cursorLine, document.lineCount - 1); line >= 0; line--) {
    const parsed = parseLabelLine(document.lineAt(line).text);
    if (parsed) {
      return { line, character: parsed.character, sceneId: parsed.sceneId };
    }
  }
  return undefined;
}

export function activate(context: vscode.ExtensionContext) {
  const workspaceFolder =
    vscode.workspace.workspaceFolders?.[0]?.uri.fsPath || process.cwd();

  const watchers = [
    vscode.workspace.createFileSystemWatcher("**/*.es"),
    vscode.workspace.createFileSystemWatcher("**/game.toml"),
    vscode.workspace.createFileSystemWatcher("**/assets/**"),
    vscode.workspace.createFileSystemWatcher("**/locales/*.json"),
  ];
  context.subscriptions.push(...watchers);

  const clientOptions: LanguageClientOptions = {
    documentSelector: [{ scheme: "file", language: "eager-script" }],
    synchronize: {
      fileEvents: watchers,
    },
  };

  const createClient = (): LanguageClient =>
    new LanguageClient(
      "eager-script-lsp",
      "Eager Script Language Server",
      buildServerOptions(workspaceFolder),
      clientOptions
    );

  client = createClient();
  client.start();

  // Command: Play from here (Warp & Play)
  context.subscriptions.push(
    vscode.commands.registerCommand(
      "eager.warpAndPlay",
      (fileUriArg?: unknown, sceneIdArg?: unknown) => {
        // Re-read config in-handler; settings changed since activation apply.
        const config = freshConfig();
        const playerBackend = config.get<string>("player.backend", "pyglet");
        const watchFlag = config.get<boolean>("player.watch", true) ? "--watch" : "";

        // Command Palette invocation passes no arguments: fall back to the
        // active editor and the scene at the cursor.
        const requestedUri = normalizeUriArg(fileUriArg);
        const requestedSceneId = normalizeStringArg(sceneIdArg);
        const editor = vscode.window.activeTextEditor;
        const document =
          requestedUri && editor && editor.document.uri.toString() !== requestedUri.toString()
            ? vscode.window.visibleTextEditors.find(
                (candidate) => candidate.document.uri.toString() === requestedUri.toString()
              )?.document
            : editor?.document;
        const scene = document
          ? findSceneLocation(document, requestedSceneId, editor?.selection.active.line ?? 0)
          : undefined;
        const fsPath = document?.fileName ?? requestedUri?.fsPath ?? "";
        const sceneId = scene?.sceneId ?? requestedSceneId ?? "";
        if (!fsPath || !sceneId) {
          vscode.window.showInformationMessage(
            "Eager: Open an Eager-Script (.es) file, place the cursor inside a scene, " +
              "then run 'Play from Here (Warp & Play)' again."
          );
          return;
        }

        let terminal = vscode.window.terminals.find((t) => t.name === "Eager Player");
        if (!terminal) {
          terminal = vscode.window.createTerminal("Eager Player");
        }
        terminal.show();

        const playCmd = `uv run eager play "${fsPath}" --backend ${playerBackend} --warp "${sceneId}" ${watchFlag}`.trim();
        terminal.sendText(playCmd);
      }
    )
  );

  // Command: Show scene references
  context.subscriptions.push(
    vscode.commands.registerCommand(
      "eager.showReferences",
      async (fileUriArg?: unknown, sceneIdArg?: unknown) => {
        // Re-read config inside the handler instead of closing over the
        // configuration object captured at activation time.
        void freshConfig();

        const requestedUri = normalizeUriArg(fileUriArg);
        const requestedSceneId = normalizeStringArg(sceneIdArg);

        // Fall back to the active editor when invoked from the Command
        // Palette (which passes no arguments) or with undefined arguments.
        let editor = vscode.window.activeTextEditor;
        if (requestedUri && editor && editor.document.uri.toString() !== requestedUri.toString()) {
          editor = vscode.window.visibleTextEditors.find(
            (candidate) => candidate.document.uri.toString() === requestedUri.toString()
          );
        }
        const document = editor?.document;
        if (!editor || !document || document.languageId !== "eager-script") {
          vscode.window.showInformationMessage(
            "Eager: Open an Eager-Script (.es) file, place the cursor inside a scene, " +
              "then run 'Show Scene References' again."
          );
          return;
        }

        const cursorLine = editor.selection.active.line;
        const scene = findSceneLocation(document, requestedSceneId, cursorLine);
        if (!scene) {
          vscode.window.showInformationMessage(
            requestedSceneId
              ? `Eager: Could not find scene '${requestedSceneId}' in ${document.fileName}.`
              : "Eager: Place the cursor inside a scene (below a '## ... --- scene_id' header), " +
                  "then run 'Show Scene References' again."
          );
          return;
        }

        const position = new vscode.Position(scene.line, scene.character);

        // Prefer a direct LSP references request at the scene location when
        // we were given (or detected) concrete arguments; degrade gracefully
        // to VS Code's built-in reference search at that spot otherwise.
        if (client) {
          try {
            const raw: unknown = await client.sendRequest("textDocument/references", {
              textDocument: { uri: document.uri.toString() },
              position: { line: scene.line, character: scene.character },
              context: { includeDeclaration: true },
            });
            const locations = toVscodeLocations(raw);
            if (locations.length > 0) {
              await vscode.commands.executeCommand(
                "vscode.showReferences",
                document.uri,
                position,
                locations
              );
              return;
            }
          } catch {
            // Fall through to the built-in reference search below.
          }
        }

        editor.selection = new vscode.Selection(position, position);
        editor.revealRange(new vscode.Range(position, position));
        await vscode.commands.executeCommand("editor.action.referenceSearch.trigger");
      }
    )
  );

  // Command: Restart Language Server (re-reads config via createClient)
  context.subscriptions.push(
    vscode.commands.registerCommand("eager.restartServer", async () => {
      if (client) {
        await client.stop();
        client = createClient();
        await client.start();
        vscode.window.showInformationMessage("Eager Script Language Server restarted.");
      }
    })
  );
}

function toVscodeLocations(raw: unknown): vscode.Location[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  const locations: vscode.Location[] = [];
  for (const entry of raw as Array<Record<string, any>>) {
    try {
      if (entry && typeof entry.uri === "string" && entry.range) {
        const { start, end } = entry.range;
        locations.push(
          new vscode.Location(
            vscode.Uri.parse(entry.uri),
            new vscode.Range(start.line, start.character, end.line, end.character)
          )
        );
      } else if (entry && typeof entry.targetUri === "string" && entry.targetSelectionRange) {
        const { start, end } = entry.targetSelectionRange;
        locations.push(
          new vscode.Location(
            vscode.Uri.parse(entry.targetUri),
            new vscode.Range(start.line, start.character, end.line, end.character)
          )
        );
      }
    } catch {
      // Skip malformed entries rather than failing the whole lookup.
    }
  }
  return locations;
}

export function deactivate(): Thenable<void> | undefined {
  if (!client) {
    return undefined;
  }
  return client.stop();
}
