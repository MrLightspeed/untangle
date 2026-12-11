import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { lstatSync, readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { decodeNamedCharacterReference } from "decode-named-character-reference";
import { parse, postprocess, preprocess } from "micromark";

const excludedFiles = new Set([".DS_Store", "Desktop.ini", "Thumbs.db"]);
const excludedDirectories = new Set([
  ".git",
  "node_modules",
  "__pycache__",
  ".venv",
]);
const rootScratchDirectories = new Set([
  ".serena",
  "docs",
  "work",
  "agent_ergonomics_audit",
]);
const isolatedGitVariables = [
  "GIT_DIR",
  "GIT_WORK_TREE",
  "GIT_COMMON_DIR",
  "GIT_INDEX_FILE",
  "GIT_OBJECT_DIRECTORY",
  "GIT_ALTERNATE_OBJECT_DIRECTORIES",
];

function checkRegularFile(root, relative) {
  const segments = relative.split("/");
  let current = root;
  for (let index = 0; index < segments.length; index += 1) {
    current = path.join(current, segments[index]);
    const info = lstatSync(current);
    assert(
      !info.isSymbolicLink(),
      `Unexpected symlink or reparse point: ${relative}`,
    );
    // An unstaged move can turn an indexed file into a directory or
    // replace an indexed parent directory with an ordinary file.
    const leaf = index === segments.length - 1;
    if (leaf ? info.isDirectory() : info.isFile()) return false;
    assert(
      leaf ? info.isFile() : info.isDirectory(),
      `Invalid repository path: ${relative}`,
    );
  }
  return true;
}

function fallbackFiles(root) {
  const found = [];
  function visit(directory, relativeDirectory = "") {
    for (const entry of readdirSync(directory, { withFileTypes: true })) {
      const relative = relativeDirectory
        ? `${relativeDirectory}/${entry.name}`
        : entry.name;
      if (
        excludedDirectories.has(entry.name) ||
        (!relativeDirectory && rootScratchDirectories.has(entry.name))
      ) {
        continue;
      }
      const target = path.join(directory, entry.name);
      assert(!entry.isSymbolicLink(), `Unexpected symlink: ${relative}`);
      if (entry.isDirectory()) visit(target, relative);
      else if (
        !excludedFiles.has(entry.name) &&
        !/^\.env(?:\..*)?$/.test(entry.name) &&
        !/\.zip$/i.test(entry.name) &&
        !/\.py[cod]$/.test(entry.name)
      ) {
        found.push(relative);
      }
    }
  }
  visit(root);
  return found;
}

function repositoryFiles(root) {
  const gitDirectory = path.join(root, ".git");
  try {
    lstatSync(gitDirectory);
  } catch (error) {
    if (error?.code === "ENOENT") return fallbackFiles(root);
    throw error;
  }

  const env = { ...process.env };
  for (const variable of isolatedGitVariables) delete env[variable];
  const output = execFileSync(
    "git",
    ["ls-files", "--cached", "--others", "--exclude-standard", "-z"],
    { cwd: root, env, encoding: "buffer", windowsHide: true, timeout: 30_000 },
  );
  const files = output
    .toString("utf8")
    .split("\0")
    .filter(Boolean)
    .map((relative) => relative.split(path.sep).join("/"));
  return files.filter((relative) => {
    try {
      return checkRegularFile(root, relative);
    } catch (error) {
      // The Git index still lists paths deleted or renamed before staging.
      if (error?.code === "ENOENT") return false;
      throw error;
    }
  });
}

function decodeDestination(value) {
  const unescaped = value.replace(
    /\\([!"#$%&'()*+,./:;<=>?@[\\\]^_`{|}~-])/g,
    "$1",
  );
  return unescaped.replace(
    /&(#(?:x[\da-f]+|\d+)|[a-z][\da-z]+);/gi,
    (match, entity) => {
      if (entity[0] !== "#")
        return decodeNamedCharacterReference(entity) || match;
      const hexadecimal = entity[1]?.toLowerCase() === "x";
      const number = Number.parseInt(
        entity.slice(hexadecimal ? 2 : 1),
        hexadecimal ? 16 : 10,
      );
      if (!Number.isInteger(number) || number < 0 || number > 0x10ffff)
        return "\ufffd";
      try {
        return String.fromCodePoint(number);
      } catch {
        return "\ufffd";
      }
    },
  );
}

function headingSlug(text) {
  return text
    .toLowerCase()
    .replace(/[^\p{L}\p{M}\p{N}\s_-]/gu, "")
    .replace(/\s/g, "-");
}

function markdownIndex(root, files) {
  const headings = new Map();
  const links = [];
  for (const relative of files.filter((file) =>
    file.toLowerCase().endsWith(".md"),
  )) {
    const source = readFileSync(
      path.join(root, ...relative.split("/")),
      "utf8",
    );
    const anchors = new Set();
    const duplicates = new Map();
    const events = postprocess(
      parse()
        .document()
        .write(preprocess()(source, undefined, true)),
    );
    let heading = null;
    let hidden = 0;
    for (const [kind, token] of events) {
      if (["atxHeadingText", "setextHeadingText"].includes(token.type)) {
        if (kind === "enter") {
          heading = "";
        } else {
          const slug = headingSlug(heading);
          let count = duplicates.get(slug) ?? 0;
          let anchor = slug;
          while (anchors.has(anchor)) anchor = `${slug}-${++count}`;
          duplicates.set(slug, count);
          anchors.add(anchor);
          heading = null;
        }
      }
      // Use the displayed heading text, excluding link destinations and
      // reference labels. Literal underscores in code and names survive.
      if (heading !== null && ["resource", "reference"].includes(token.type)) {
        hidden += kind === "enter" ? 1 : -1;
      }
      if (kind !== "enter") continue;
      if (heading !== null && !hidden) {
        const value = source.slice(token.start.offset, token.end.offset);
        if (
          [
            "data",
            "codeTextData",
            "characterEscapeValue",
            "autolinkProtocol",
            "autolinkEmail",
          ].includes(token.type)
        )
          heading += value;
        if (token.type === "characterReference")
          heading += decodeDestination(value);
        if (token.type === "lineEnding") heading += " ";
      }
      if (
        ["resourceDestinationString", "definitionDestinationString"].includes(
          token.type,
        )
      ) {
        links.push({
          source: relative,
          destination: source.slice(token.start.offset, token.end.offset),
        });
      }
    }
    headings.set(relative, anchors);
  }
  return { headings, links };
}

function decodePathPart(value, source, destination) {
  try {
    return decodeURIComponent(value);
  } catch {
    throw new Error(
      `Invalid URL encoding in Markdown link in ${source}: ${destination}`,
    );
  }
}

export function discoverRepositoryFiles(rootDirectory) {
  const root = path.resolve(rootDirectory);
  return repositoryFiles(root);
}

export function validateLocalMarkdownLinks(rootDirectory, fileInventory) {
  const root = path.resolve(rootDirectory);
  const inventory = new Set(fileInventory);
  const { headings, links } = markdownIndex(root, [...inventory]);
  for (const { source, destination: rawDestination } of links) {
    const destination = decodeDestination(rawDestination);
    if (!destination || /^(?:[a-z][a-z\d+.-]*:|\/\/)/i.test(destination))
      continue;
    const hashIndex = destination.indexOf("#");
    const queryIndex = destination.indexOf("?");
    const pathEnd = [hashIndex, queryIndex]
      .filter((index) => index >= 0)
      .reduce((minimum, index) => Math.min(minimum, index), destination.length);
    const rawPath = destination.slice(0, pathEnd);
    const rawFragment =
      hashIndex < 0 ? "" : destination.slice(hashIndex + 1).split("?", 1)[0];
    const target = rawPath
      ? path.resolve(
          root,
          path.dirname(source),
          decodePathPart(rawPath, source, destination),
        )
      : path.resolve(root, ...source.split("/"));
    const relativeTarget = path.relative(root, target);
    assert(
      relativeTarget !== ".." &&
        !relativeTarget.startsWith(`..${path.sep}`) &&
        !path.isAbsolute(relativeTarget),
      `Link escapes repository: ${source} -> ${destination}`,
    );
    const normalizedTarget = relativeTarget.split(path.sep).join("/");
    assert(
      inventory.has(normalizedTarget),
      `Local Markdown link target is not in the repository file inventory: ${source} -> ${destination}`,
    );
    if (source.startsWith("skills/untangle/")) {
      assert(
        normalizedTarget.startsWith("skills/untangle/"),
        `Installed skill link escapes its package: ${source} -> ${destination}`,
      );
    }
    if (!rawFragment || !normalizedTarget.toLowerCase().endsWith(".md"))
      continue;
    const fragment = decodePathPart(rawFragment, source, destination);
    const targetHeadings = headings.get(normalizedTarget);
    assert(
      targetHeadings?.has(fragment),
      `Missing local Markdown heading anchor: ${source} -> ${destination}`,
    );
  }
}
