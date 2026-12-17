/**
 * Which Stitch Studio this build is. Dockerfile passes on what the builder was told, and a build that says
 * two different things about itself fails here. The app and the server both get the text that this returns.
 */
const VERSION = /^(?:(?:0|[1-9]\d*)\.){2}(?:0|[1-9]\d*)(?:-(?:dev|alpha|beta|rc)\.[1-9]\d*)?$/;

/** `file`: the content of VERSION. `told`: build argument PRODUCT_VERSION. `source`: a full commit, "modified" or "unknown". */
export function identityText({ file, packaged, locked, told, source }) {
  const version = file.replace(/\n$/, '');
  if (!VERSION.test(version)) throw new Error(`VERSION has ${JSON.stringify(file)}, which is not a version`);
  for (const [name, other] of Object.entries({ 'package.json': packaged, 'package-lock.json': locked, PRODUCT_VERSION: told ?? version })) {
    if (other !== version) throw new Error(`${name} says ${other}, and VERSION says ${version}. Run: python scripts/version.py sync`);
  }
  const commit = /^[0-9a-f]{40}$/.test(source);
  if (!commit && source !== 'modified' && source !== 'unknown') {
    throw new Error(`SOURCE_REVISION is ${JSON.stringify(source)}. It has to be a full commit, "modified" or "unknown"`);
  }
  return JSON.stringify({ version, revision: commit ? source : null, source: commit ? 'commit' : source });
}
