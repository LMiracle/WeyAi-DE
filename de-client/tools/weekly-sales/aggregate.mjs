// Fixed whole-CNY weekly export dialect. Unsupported columns/values are not silently ignored.
const regions = new Set(['华东', '华南']);
function valid(ok) { if (!ok) throw new Error('INVALID'); }
const zero = () => ({ sales: 0, refunds: 0, net: 0 });

export function monday(start) {
  if (typeof start !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(start)) return false;
  const d = new Date(start + 'T00:00:00Z');
  return !isNaN(d) && d.toISOString().slice(0, 10) === start && d.getUTCDay() === 1;
}
function timestamp(s) {
  valid(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+08:00$/.test(s));
  // Reject normalizing invalid calendar days and 24:00 timestamps.
  const wall = s.slice(0, 19), asUTC = new Date(wall + 'Z');
  valid(!isNaN(asUTC) && asUTC.toISOString().slice(0,19) === wall);
  return Date.parse(s);
}
function rows(csv, header) {
  const lines = csv.replace(/^\uFEFF/, '').replace(/\r\n/g, '\n').replace(/\n$/, '').split('\n');
  valid(lines.shift() === header && lines.length <= 10000);
  return lines.map(line => { const c = line.split(','); valid(c.length === 4 && c.every(x => x.length)); return c; });
}
function cny(s) { valid(/^(?:0|[1-9]\d{0,8})$/.test(s)); return Number(s); }

export function aggregate(sales, refunds, weekStart, view) {
  valid(monday(weekStart));
  const start = timestamp(weekStart + 'T00:00:00+08:00'), end = start + 7 * 86400000;
  const inWeek = t => start <= t && t < end;
  const orders = new Map(), seen = new Set(), totals = zero(), groups = new Map();
  function add(region, slot, value) {
    if (!groups.has(region)) groups.set(region, zero());
    for (const line of [totals, groups.get(region)]) {
      line[slot] += value; line.net = line.sales - line.refunds;
    }
  }
  for (const [id, time, region, value] of rows(sales, 'order,sold_at,region,cny')) {
    valid(/^O\d+$/.test(id) && !orders.has(id) && regions.has(region));
    orders.set(id, region);
    const amount = cny(value); if (inWeek(timestamp(time))) add(region, 'sales', amount);
  }
  for (const [id, order, time, value] of rows(refunds, 'refund,order,refunded_at,cny')) {
    valid(/^R\d+$/.test(id) && !seen.has(id) && orders.has(order)); seen.add(id);
    const amount = cny(value); if (inWeek(timestamp(time))) add(orders.get(order), 'refunds', amount);
  }
  return view === 'total' ? totals : Object.fromEntries([...groups].sort(([a],[b]) => a < b ? -1 : a > b ? 1 : 0));
}
