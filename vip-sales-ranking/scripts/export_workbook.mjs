import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { Workbook, SpreadsheetFile } from "@oai/artifact-tool";

const [workDir, outputPath] = process.argv.slice(2);
assert.ok(workDir && outputPath, "Usage: node export_workbook.mjs RUN_DIR OUTPUT.xlsx");
const config = JSON.parse(await fs.readFile(path.join(workDir, "run.json"), "utf8"));
const sheetNames = {
  "银吊坠/项链": "银项链",
  "银耳饰": "银耳饰",
  "银手镯": "银手镯",
  "银手链/脚链": "银手链-脚链",
  "银戒指": "银戒指",
};
const sources = config.categories.map(({key, category}) => {
  assert.match(key, /^silver-[a-z]+$/);
  assert.ok(sheetNames[category], "Unknown ranking category: " + category);
  return [sheetNames[category], key, category];
});
assert.ok(sources.length && new Set(sources.map(([name]) => name)).size === sources.length);
const widths = {
  A: 56, B: 92, C: 330, D: 185, E: 158, F: 128, G: 85, H: 100, I: 100,
  J: 126, K: 112, L: 88, M: 118, N: 95, O: 88, P: 88, Q: 102, R: 88, S: 182,
};
const font = "宋体";
const workbook = Workbook.create();

async function loadSheetData(key, category) {
  const directory = path.join(workDir, key);
  const name = path.join(directory, "workbook-original-images-input.json");
  const data = JSON.parse(await fs.readFile(name, "utf8"));
  assert.equal(data.category, "珠宝首饰 / 珠宝首饰 / " + category);
  assert.equal(data.dateRange, config.dateRange);
  assert.equal(data.headers.length, 19);
  assert.equal(data.values.length, data.images.length);
  assert.ok(Number.isInteger(data.pageCount) && data.pageCount > 0);
  assert.ok(data.values.length > 0);
  assert.ok(data.values.every((row, i) => row[0] === i + 1 && row.length === 19));
  return {directory, data};
}

function setCells(sheet, data) {
  const last = data.values.length + 1;
  const header = sheet.getRange("A1:S1");
  header.values = [data.headers];
  const body = sheet.getRange("A2:S" + last);
  body.values = data.values;
  sheet.showGridLines = false;
  sheet.freezePanes.freezeRows(1);
  const area = sheet.getRange("A1:S" + last);
  area.format.font = { name: font, size: 10, color: "#222222" };
  area.format.verticalAlignment = "center";
  header.format.font = { name: font, size: 11, bold: true, color: "#202020" };
  header.format.fill = "#F2F2F2";
  header.format.horizontalAlignment = "center";
  header.format.wrapText = true;
  header.format.rowHeightPx = 40;
  header.format.borders = { bottom: { style: "thin", color: "#B6B6B6" } };
  sheet.getRange("O1:R1").format.fill = "#FFFF00";
  for (const [col, width] of Object.entries(widths)) {
    sheet.getRange(col + "1:" + col + last).format.columnWidthPx = width;
  }
  body.format.rowHeightPx = 88;
  body.format.borders = { insideHorizontal: { style: "thin", color: "#E7E7E7" } };
  sheet.getRange("A2:A" + last).format.horizontalAlignment = "center";
  sheet.getRange("C2:F" + last).format.horizontalAlignment = "left";
  sheet.getRange("C2:C" + last).format.wrapText = true;
  sheet.getRange("E2:F" + last).format.wrapText = true;
  sheet.getRange("D2:D" + last).setNumberFormat("@");
  sheet.getRange("S2:S" + last).setNumberFormat("@");
  sheet.getRange("G2:R" + last).format.horizontalAlignment = "right";
  sheet.getRange("G2:G" + last).setNumberFormat("#,##0.00");
  for (const col of "HIJKLMN") {
    const idx = col.charCodeAt(0) - 65;
    const fractional = data.values.some(row => typeof row[idx] === "number" && !Number.isInteger(row[idx]));
    sheet.getRange(col + "2:" + col + last).setNumberFormat(fractional ? "#,##0.00" : "#,##0");
  }
  sheet.getRange("O2:P" + last).setNumberFormat("0");
  sheet.getRange("Q2:R" + last).setNumberFormat("#,##0.00");
  assert.deepEqual(header.values[0], data.headers);
  assert.equal(sheet.getRange("A" + last).values[0][0], data.values.length);
}

async function addOriginals(sheet, directory, data) {
  for (const [i, photo] of data.images.entries()) {
    const raw = await fs.readFile(path.join(directory, data.imageFolder, photo.file));
    const display = Math.min(76 / photo.width, 76 / photo.height);
    const width = Math.round(photo.width * display);
    const height = Math.round(photo.height * display);
    sheet.images.add({
      dataUrl: "data:" + photo.mime + ";base64," + raw.toString("base64"),
      anchor: {
        from: { row: i + 1, col: 1, rowOffsetPx: Math.round((88 - height) / 2), colOffsetPx: Math.round((92 - width) / 2) },
        extent: { widthPx: width, heightPx: height },
      },
    });
  }
}

for (const [name, key, category] of sources) {
  const {directory,data}=await loadSheetData(key,category);
  const sheet=workbook.worksheets.add(name);
  setCells(sheet,data);
  await addOriginals(sheet,directory,data);
  const preview=await workbook.render({sheetName:name,range:"A1:H5",scale:0.8,format:"png"});
  await fs.writeFile(path.join(workDir, "five-category-preview-" + (key || "necklace") + ".png"),
    new Uint8Array(await preview.arrayBuffer()));
  console.log(JSON.stringify({sheet:name,rows:data.values.length,images:data.images.length,pages:data.pageCount}));
}

workbook.recalculate();
await fs.mkdir(path.dirname(path.resolve(outputPath)), { recursive: true });
const out=await SpreadsheetFile.exportXlsx(workbook);
await out.save(outputPath);
console.log(JSON.stringify({output:outputPath,sheets:sources.length}));
