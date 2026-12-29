// Optional workbook renderer for hosts with the spreadsheet runtime.
// Receives the same normalized, local report as the HTML view over stdin.
import { FileBlob, SpreadsheetFile, Workbook } from "@oai/artifact-tool";
import fs from "node:fs/promises";
import path from "node:path";
import assert from "node:assert/strict";

const output = process.argv[2];
const chunks = [];
for await (const part of process.stdin) chunks.push(part);
const data = JSON.parse(Buffer.concat(chunks).toString("utf8"));
const workbook = Workbook.create({ defaultFont: "Helvetica Neue" });
const literal = (v) =>
  typeof v === "string" && /^\s*[=+@-]/.test(v) ? "'" + v : v;
const safeDate = (v) =>
  /^\d{4}-\d\d-\d\d$/.test(v) ? new Date(v + "T00:00:00Z") : null;
const tag = (v) => String(v || "").replaceAll("_", " ");
const titles = [],
  rows = [],
  links = [];
const baseline = data.items.some((i) => i.baseline != null);

for (const [idx, i] of data.items.entries()) {
  const key = String(idx + 1);
  const good = i.checks.some((o) => o.quality === "matched" && o.price);
  const source = /^\d+$/.test(i.id)
    ? "https://myfigurecollection.net/item/" + i.id
    : null;
  const item = [
    key,
    i.title,
    i.status,
    i.count,
    good
      ? "GTIN offer"
      : i.checks.some((o) => o.price)
        ? "Other prices"
        : "No price",
    tag(i.route),
    i.jan || null,
    i.id || null,
    i.category || null,
    i.note || null,
  ];
  if (baseline) item.push(i.baseline);
  titles.push(item);
  if (source) links.push(["Entries", titles.length + 1, 8, source, i.id]);
  for (const o of i.checks) {
    rows.push([
      key,
      i.id || null,
      o.store,
      tag(o.stock),
      tag(o.condition),
      o.price,
      o.currency || null,
      tag(o.quality),
      safeDate(o.date),
      o.title || null,
      o.note || null,
      o.url || null,
    ]);
    if (o.url && o.url.length < 255)
      links.push(["Evidence", rows.length + 1, 3, o.url, o.store]);
  }
}
function records(name, headers, values, widths) {
  const sheet = workbook.worksheets.add(name);
  const body = sheet.getRangeByIndexes(0, 0, values.length + 1, headers.length);
  body.values = [headers, ...values.map((row) => row.map(literal))];
  body.format.font = { name: "Helvetica Neue", size: 10, color: "#17233B" };
  body.format.verticalAlignment = "center";
  sheet.showGridLines = true;
  sheet.freezePanes.freezeRows(1);
  if (values.length) {
    const table = sheet.tables.add(body, true, "Price" + name);
    table.style = "TableStyleLight1";
    table.showFilterButton = true;
  }
  const head = sheet.getRangeByIndexes(0, 0, 1, headers.length);
  head.format.font = {
    name: "Helvetica Neue",
    size: 10,
    color: "#152541",
    bold: true,
  };
  head.format.fill = "#D9E9F3";
  head.format.horizontalAlignment = "center";
  head.format.rowHeight = 27;
  widths.slice(0, headers.length).forEach((w, i) => {
    const col = sheet.getRangeByIndexes(0, i, values.length + 1, 1);
    col.format.columnWidth = w;
    if (w > 35) col.format.wrapText = true;
  });
  for (const [idx, row] of values.entries()) {
    const lines = Math.max(
      1,
      ...row.map((v, j) =>
        widths[j] > 35 && typeof v === "string"
          ? Math.ceil(v.length / (widths[j] * 0.77))
          : 1,
      ),
    );
    sheet.getCell(idx + 1, 0).format.rowHeight = Math.min(400, lines * 15 + 9);
  }
  return sheet;
}
const entries = records(
  "Entries",
  [
    "Key",
    "Release",
    "Collection",
    "Units",
    "Evidence",
    "Lookup",
    "Barcode",
    "MFC ID",
    "Category",
    "Review notes",
    ...(baseline ? ["MFC USD"] : []),
  ],
  titles,
  [11, 65, 17, 12, 20, 19, 21, 16, 22, 55, 17],
);
entries.getRange("D2:D" + (titles.length + 1)).setNumberFormat("#,##0");
if (baseline)
  entries.getRange("K2:K" + (titles.length + 1)).setNumberFormat("#,##0.00");
const evidence = records(
  "Evidence",
  [
    "Key",
    "MFC ID",
    "Source",
    "Availability",
    "Condition",
    "Unit price",
    "Currency",
    "Basis",
    "Date (UTC)",
    "Listing",
    "Evidence notes",
    "Source URL",
  ],
  rows,
  [11, 17, 23, 24, 20, 16, 16, 18, 18, 60, 55, 75],
);
if (rows.length) {
  evidence.getRange("F2:F" + (rows.length + 1)).setNumberFormat("#,##0.00");
  evidence.getRange("I2:I" + (rows.length + 1)).setNumberFormat("yyyy-mm-dd");
}
for (const [name, r, c, url, text] of links) {
  if (!/^https:\/\/[^\s"<>]+$/.test(url)) throw Error("Invalid citation");
  const cell = workbook.worksheets.getItem(name).getCell(r - 1, c - 1);
  cell.formulas = [
    ['=HYPERLINK("' + url + '","' + String(text).replaceAll('"', '""') + '")'],
  ];
  cell.format.font = {
    color: "#254EB0",
    underline: "single",
    name: "Helvetica Neue",
    size: 10,
  };
}
workbook.recalculate();
const issues = await workbook.inspect({
  kind: "match",
  searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!",
  options: { useRegex: true, maxResults: 5 },
});
if (
  /#(REF!|DIV\/0!|VALUE!|NAME\?|N\/A|NUM!|NULL!|SPILL!|CALC!)/.test(
    issues.ndjson,
  )
)
  throw Error("Workbook check failed");
const xlsx = await SpreadsheetFile.exportXlsx(workbook);
await xlsx.save(output);
const reopened = await SpreadsheetFile.importXlsx(await FileBlob.load(output));
for (const [name, vals, range] of [
  ["Entries", titles, "A1:H6"],
  ["Evidence", rows, "A1:I7"],
]) {
  const sheet = reopened.worksheets.getItem(name);
  assert.equal(sheet.getRange("A1").values[0][0], "Key");
  if (vals.length) {
    assert.equal(
      String(sheet.getCell(vals.length, 0).values[0][0]),
      vals[vals.length - 1][0],
    );
    const sample = await reopened.inspect({
      kind: "table",
      range: name + "!" + range,
      include: "values,formulas",
      tableMaxRows: 4,
      tableMaxCols: 8,
    });
    assert.ok(sample.ndjson.length);
  }
  if (process.env.FIGURE_PREVIEW_DIR) {
    const img = await reopened.render({
      sheetName: name,
      range,
      scale: 1,
      format: "png",
    });
    await fs.writeFile(
      path.join(process.env.FIGURE_PREVIEW_DIR, name + ".png"),
      new Uint8Array(await img.arrayBuffer()),
    );
  }
}
