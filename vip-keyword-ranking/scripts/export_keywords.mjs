import fs from "node:fs/promises";
import path from "node:path";
import { FileBlob, SpreadsheetFile } from "@oai/artifact-tool";

const [templatePath, sourcePath, outputPath] = process.argv.slice(2);
const source = JSON.parse(await fs.readFile(sourcePath, "utf8"));
const expected = ["银项链", "银耳饰", "银手镯", "银手链", "银戒指"];
const headings = ["排名", "搜索词分类", "关键词", "搜索uv指数", "搜索uv指数涨幅", "搜索点击率指数", "机会指数", "成交金额指数", "销售量指数"];
const workbook = await SpreadsheetFile.importXlsx(await FileBlob.load(templatePath));
const previewDir = path.dirname(sourcePath);

function numberFrom(text) {
  if (text === "--") return text;
  if (text === "") return null;
  const plain = text.replaceAll(",", "");
  if (!/^[+-]?\d+(?:\.\d+)?%?$/.test(plain)) {
    throw new Error("Unrecognized value on the ranking: " + text);
  }
  return plain.endsWith("%") ? Number(plain.slice(0, -1)) / 100 : Number(plain);
}

function readRow(row, index, category) {
  if (row.length !== 9 || row[0] !== String(index + 1) || row[1] !== category || !row[2]) {
    throw new Error("Unexpected rank or category at rank " + (index + 1));
  }
  return [Number(row[0]), row[1], row[2], ...row.slice(3).map(numberFrom)];
}

async function render(sheetName, filename) {
  const png = await workbook.render({ sheetName, range: "A1:J9", scale: 1.2, format: "png" });
  await fs.writeFile(path.join(previewDir, filename), new Uint8Array(await png.arrayBuffer()));
}

if (JSON.stringify(source.sheets.map(sheet => sheet.name)) !== JSON.stringify(expected)) {
  throw new Error("Capture and reference category lists do not match");
}
await render(expected[0], "reference-preview.png");

for (const [index, entry] of source.sheets.entries()) {
  const {name, category, total, rows} = entry;
  if (rows.length !== total) throw new Error("Incomplete ranking: " + name);
  const sheet = workbook.worksheets.getItemAt(index);
  if (sheet.name !== name || JSON.stringify(sheet.getRange("A1:I1").values[0]) !== JSON.stringify(headings)) {
    throw new Error("Unexpected reference layout: " + name);
  }
  const templateLastRow = 501;
  const lastRow = total + 1;
  const values = rows.map((row, i) => readRow(row, i, category));
  if (lastRow > templateLastRow) {
    for (let row = templateLastRow + 1; row <= lastRow; row++) {
      sheet.getRange("A" + row + ":J" + row).copyFrom(sheet.getRange("A500:J500"), "all");
    }
  } else if (lastRow < templateLastRow) {
    sheet.getRange("A" + (lastRow + 1) + ":I" + templateLastRow).clear({applyTo:"contents"});
  }
  if (total) {
    sheet.getRange("A2:I" + lastRow).values = values;
    sheet.getRange("C1:C" + lastRow).format.columnWidthPx = 226;
    sheet.getRange("D2:D" + lastRow).setNumberFormat("#,##0");
    sheet.getRange("E2:E" + lastRow).setNumberFormat("0.00%");
    sheet.getRange("H2:H" + lastRow).setNumberFormat("#,##0");

    const color = value => typeof value !== "number" || value === 0
      ? "#333333" : value > 0 ? "#F75454" : "#76C84D";
    for (let first = 0; first < total;) {
      const fill = color(values[first][4]);
      let end = first + 1;
      while (end < total && color(values[end][4]) === fill) end++;
      sheet.getRange("E" + (first + 2) + ":E" + (end + 1)).format.font.color = fill;
      first = end;
    }

    const actual = sheet.getRange("A2:I" + lastRow).values;
    if (JSON.stringify(actual) !== JSON.stringify(values)) {
      throw new Error("Written values differ from the capture: " + name);
    }
  }
}

workbook.recalculate();
for (const [index, name] of expected.entries()) {
  const inspection = await workbook.inspect({
    kind: "region", sheetId: name, range: "A1:I3", maxChars: 1600,
    tableMaxRows: 3, tableMaxCols: 9,
  });
  console.log(inspection.ndjson);
  await render(name, "preview-" + (index + 1) + ".png");
}
await fs.mkdir(path.dirname(outputPath), {recursive:true});
const xlsx = await SpreadsheetFile.exportXlsx(workbook);
await xlsx.save(outputPath);
