/**
 * Compute the SHA-256 hash of a File object using the Web Crypto API.
 * Returns a lowercase hex string (64 chars).
 */
export async function computeSHA256(file) {
  const buffer = await file.arrayBuffer();
  const hashBuffer = await crypto.subtle.digest("SHA-256", buffer);
  return Array.from(new Uint8Array(hashBuffer))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

/**
 * Given an array of File objects and a Set of known hashes, return
 * a Map<File, string | null> where the value is the SHA-256 hex string
 * or null if the file is a duplicate of an already-known hash.
 *
 * isDuplicate(file) = knownHashes.has(hashOf(file))
 */
export async function classifyFiles(files, knownHashes) {
  const results = await Promise.all(
    files.map(async (file) => {
      const hash = await computeSHA256(file);
      return { file, hash, isDuplicate: knownHashes.has(hash) };
    })
  );
  return results;
}
