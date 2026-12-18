/** Replies may finish in a different order from requests, including a poll held across approval. */
export function acceptsConversion(current: { id: string; version: number; created_at: string }, incoming: typeof current): boolean {
  if (incoming.id === current.id) return incoming.version >= current.version;
  return incoming.created_at > current.created_at || (incoming.created_at === current.created_at && incoming.id > current.id);
}
