/** Read the complete native collection in its original order, including exact page boundaries. */
async function readPages(read) {
  const pageSize = 500;
  const rows = [];
  const seen = new Set();
  for (;;) {
    const page = await read(pageSize,rows.length);
    for (const row of page) {
      if (!row.id || seen.has(row.id)) throw new Error('The source list changed during export. Refresh it.');
      seen.add(row.id);
      rows.push(row);
    }
    if (page.length < pageSize) return rows;
  }
}
export const allRows=(entity,order)=>readPages((limit,offset)=>entity.list(order,limit,offset));
export const allFiltered=(entity,filter)=>readPages((limit,offset)=>entity.filter(filter,'id',limit,offset));
