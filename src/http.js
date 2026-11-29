export async function readLimited(request, limit, missingBody = 'Missing body') {
  const reader = request.body?.getReader();
  if (!reader) throw new Error(missingBody);
  const chunks = [];
  let size = 0;
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    size += value.length;
    if (size > limit) { await reader.cancel(); throw new Error('Request too large'); }
    chunks.push(value);
  }
  return new Blob(chunks);
}

// Compares SHA-256 digests in constant time so the comparison leaks no prefix length.
export async function sameSecret(a, b) {
  const encoder = new TextEncoder();
  const [x, y] = await Promise.all([a, b].map(s => crypto.subtle.digest('SHA-256', encoder.encode(s))));
  const left = new Uint8Array(x), right = new Uint8Array(y);
  let difference = 0;
  left.forEach((n, i) => { difference |= n ^ right[i]; });
  return difference === 0;
}
