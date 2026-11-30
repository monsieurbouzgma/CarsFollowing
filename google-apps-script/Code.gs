const SPREADSHEET_ID = "1AQCnRZ7i5DSsNtNK81YSozfhu49GaDeSruZul-7_EBY";

const SHEETS = {
  vehicles: { name: "_GarageAppVehicles", headers: ["id", "model", "identifier", "vin"] },
  cases: {
    name: "_GarageAppCases",
    headers: ["id", "number", "vehicleId", "mileage", "entryDate", "complaint", "faultCodes", "status", "deliveryDate", "notes", "cause", "solution"]
  },
  tasks: { name: "_GarageAppTasks", headers: ["caseId", "id", "name", "result", "done", "completedAt"] },
  sync: { name: "_GarageAppSync", headers: ["revision", "initialized"] }
};

function doGet() {
  return HtmlService.createHtmlOutputFromFile("Index").setTitle("Garage Workshop");
}

function getSharedStore() {
  const lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    const sheets = getSheets_();
    const syncSheet = getSyncSheet_();
    const store = readStore_(sheets);
    const initialized = syncSheet.getRange(2, 2).getValue() === true;
    const hasRows = sheets.vehicles.getLastRow() > 1 || sheets.cases.getLastRow() > 1;
    return {
      revision: Number(syncSheet.getRange(2, 1).getValue()) || 0,
      data: initialized || hasRows ? JSON.stringify(store) : ""
    };
  } finally {
    lock.releaseLock();
  }
}

function saveSharedStore(serialized, expectedRevision) {
  const store = JSON.parse(serialized);
  if (!store || !Array.isArray(store.vehicles) || !Array.isArray(store.cases)) {
    throw new Error("Invalid garage data.");
  }

  const lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    const sheets = getSheets_();
    const syncSheet = getSyncSheet_();
    const revision = Number(syncSheet.getRange(2, 1).getValue()) || 0;
    if (revision !== Number(expectedRevision)) {
      return { ok: false, revision: revision, data: JSON.stringify(readStore_(sheets)) };
    }

    writeTable_(sheets.vehicles, SHEETS.vehicles.headers, store.vehicles.map(vehicle => [
      vehicle.id, vehicle.model, vehicle.identifier, vehicle.vin
    ]));
    writeTable_(sheets.cases, SHEETS.cases.headers, store.cases.map(item => [
      item.id, item.number, item.vehicleId, item.mileage, item.entryDate, item.complaint,
      Array.isArray(item.faultCodes) ? item.faultCodes.join("\n") : item.faultCodes,
      item.status, item.deliveryDate, item.notes, item.cause, item.solution
    ]));
    const tasks = [];
    store.cases.forEach(item => (item.tasks || []).forEach(task => tasks.push([
      item.id, task.id, task.name, task.result, task.done, task.completedAt
    ])));
    writeTable_(sheets.tasks, SHEETS.tasks.headers, tasks);

    const nextRevision = revision + 1;
    syncSheet.getRange(2, 1, 1, 2).setValues([[nextRevision, true]]);
    SpreadsheetApp.flush();
    return { ok: true, revision: nextRevision };
  } finally {
    lock.releaseLock();
  }
}

function getSheets_() {
  return {
    vehicles: ensureSheet_(SHEETS.vehicles),
    cases: ensureSheet_(SHEETS.cases),
    tasks: ensureSheet_(SHEETS.tasks)
  };
}

function getSyncSheet_() {
  const sheet = ensureSheet_(SHEETS.sync);
  if (sheet.getRange(2, 1).getValue() === "") sheet.getRange(2, 1, 1, 2).setValues([[0, false]]);
  return sheet;
}

function ensureSheet_(definition) {
  const spreadsheet = SpreadsheetApp.openById(SPREADSHEET_ID);
  let sheet = spreadsheet.getSheetByName(definition.name);
  if (!sheet) sheet = spreadsheet.insertSheet(definition.name);

  if (sheet.getLastRow() === 0) {
    sheet.getRange(1, 1, 1, definition.headers.length).setValues([definition.headers]);
  } else {
    const headers = sheet.getRange(1, 1, 1, definition.headers.length).getDisplayValues()[0];
    if (definition.headers.some((header, index) => headers[index] !== header)) {
      throw new Error(`The sheet tab "${definition.name}" already exists with unexpected headers.`);
    }
  }
  return sheet;
}

function writeTable_(sheet, headers, rows) {
  sheet.clearContents();
  sheet.getRange(1, 1, 1, headers.length).setValues([headers]);
  if (!rows.length) return;
  const values = rows.map(row => row.map(asCellText_));
  const range = sheet.getRange(2, 1, values.length, headers.length);
  range.setNumberFormat("@");
  range.setValues(values);
}

function asCellText_(value) {
  const text = value === null || value === undefined ? "" : String(value);
  return text.startsWith("=") ? `'${text}` : text;
}

function readRows_(sheet, columnCount) {
  if (sheet.getLastRow() < 2) return [];
  return sheet.getRange(2, 1, sheet.getLastRow() - 1, columnCount).getDisplayValues();
}

function readStore_(sheets) {
  const vehicles = readRows_(sheets.vehicles, SHEETS.vehicles.headers.length)
    .filter(row => row[0])
    .map(row => ({ id: row[0], model: row[1], identifier: row[2], vin: row[3] }));

  const tasksByCase = {};
  readRows_(sheets.tasks, SHEETS.tasks.headers.length).filter(row => row[0]).forEach(row => {
    if (!tasksByCase[row[0]]) tasksByCase[row[0]] = [];
    tasksByCase[row[0]].push({
      id: /^\d+$/.test(row[1]) ? Number(row[1]) : row[1],
      name: row[2],
      result: row[3],
      done: row[4].toLowerCase() === "true",
      completedAt: row[5]
    });
  });

  const cases = readRows_(sheets.cases, SHEETS.cases.headers.length)
    .filter(row => row[0])
    .map(row => ({
      id: row[0],
      number: Number(row[1]) || row[1],
      vehicleId: row[2],
      mileage: Number(row[3]) || 0,
      entryDate: row[4],
      complaint: row[5],
      faultCodes: row[6] ? row[6].split(/\r?\n/).filter(Boolean) : [],
      status: row[7] || "open",
      deliveryDate: row[8],
      notes: row[9],
      cause: row[10],
      solution: row[11],
      tasks: tasksByCase[row[0]] || []
    }));

  return { vehicles: vehicles, cases: cases };
}
