/** Read the complete native collection in its original order, including exact page boundaries. */
export async function allRows(entity, order) {
  const pageSize = 500;
  const rows = [];
  const seen = new Set();
  for (;;) {
    const page = await entity.list(order,pageSize,rows.length);
    for (const row of page) {
      if (!row.id || seen.has(row.id)) throw new Error('The source list changed during export. Refresh it.');
      seen.add(row.id);
      rows.push(row);
    }
    if (page.length < pageSize) return rows;
  }
}
