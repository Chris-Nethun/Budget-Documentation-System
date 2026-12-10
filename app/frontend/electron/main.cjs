const { app, BrowserWindow, dialog, ipcMain, shell } = require('electron');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const isPackaged = app.isPackaged;
const projectDir = path.resolve(__dirname, '..', '..');
const dataSourceDir = isPackaged
  ? path.join(process.resourcesPath, 'budget-data')
  : projectDir;

function resolveDataDir() {
  if (process.env.BUDGET_APP_DATA_DIR && process.env.BUDGET_APP_DATA_DIR.trim()) {
    return path.resolve(process.env.BUDGET_APP_DATA_DIR.trim());
  }
  const localAppData = process.env.LOCALAPPDATA || app.getPath('userData');
  return path.join(localAppData, 'BudgetDocSystem');
}

const dataDir = resolveDataDir();
const hasSingleInstanceLock = app.requestSingleInstanceLock();
let pythonRequestQueue = Promise.resolve();

function resolveBundledBackendExe() {
  const candidates = [];
  if (isPackaged) {
    candidates.push(path.join(process.resourcesPath, 'backend', 'desktop_api.exe'));
    candidates.push(path.join(path.dirname(process.execPath), 'backend', 'desktop_api.exe'));
  }
  candidates.push(path.join(projectDir, 'dist', 'backend', 'desktop_api.exe'));
  candidates.push(path.join(projectDir, 'backend', 'desktop_api.exe'));

  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) {
      return candidate;
    }
  }
  return null;
}

async function prepareDataDirectory() {
  fs.mkdirSync(dataDir, { recursive: true });
  fs.mkdirSync(path.join(dataDir, 'backups'), { recursive: true });
  fs.mkdirSync(path.join(dataDir, 'Output'), { recursive: true });

  // Seed initial editable files and templates without overwriting existing user data
  for (const file of [
    'budget.csv',
    'budgets_extracted.json',
    'VoucherTemplate.docx',
    'CoverLetterTemplate.docx',
    'database.xlsx',
  ]) {
    const source = path.join(dataSourceDir, file);
    const destination = path.join(dataDir, file);
    if (!fs.existsSync(destination) && fs.existsSync(source)) {
      fs.copyFileSync(source, destination);
    }
  }

  // Only copy Python scripts into dataDir when running without a bundled PyInstaller exe
  if (!resolveBundledBackendExe()) {
    for (const file of ['backend.py', 'budget_loader.py', 'desktop_api.py']) {
      const source = path.join(dataSourceDir, file);
      const destination = path.join(dataDir, file);
      if (fs.existsSync(source) && source !== destination) {
        fs.copyFileSync(source, destination);
      }
    }
  }

  const databasePath = path.join(dataDir, 'database.xlsx');
  if (!fs.existsSync(databasePath)) {
    const selection = await dialog.showOpenDialog({
      title: 'Select the budget database workbook',
      properties: ['openFile'],
      filters: [{ name: 'Excel workbooks', extensions: ['xlsx'] }],
    });
    if (selection.canceled || selection.filePaths.length === 0) {
      throw new Error('A database workbook is required to use the application.');
    }
    fs.copyFileSync(selection.filePaths[0], databasePath);
  }
}

function invokePython(request) {
  return new Promise((resolve, reject) => {
    const bundledExe = resolveBundledBackendExe();
    const command = bundledExe || process.env.BUDGET_PYTHON || 'python';
    const args = bundledExe ? [] : [path.join(dataSourceDir, 'desktop_api.py')];

    const child = spawn(command, args, {
      cwd: dataDir,
      windowsHide: true,
      stdio: ['pipe', 'pipe', 'pipe'],
      env: {
        ...process.env,
        BUDGET_APP_DATA_DIR: dataDir,
      },
    });
    let stdout = '';
    let stderr = '';

    child.stdout.setEncoding('utf8');
    child.stderr.setEncoding('utf8');
    child.stdout.on('data', (chunk) => { stdout += chunk; });
    child.stderr.on('data', (chunk) => { stderr += chunk; });
    child.on('error', (error) => reject(new Error(`Could not start backend: ${error.message}`)));
    child.on('close', (code) => {
      let result;
      try {
        result = JSON.parse(stdout);
      } catch {
        reject(new Error(code !== 0
          ? stderr.trim() || `Backend exited with code ${code}`
          : `Backend returned invalid output${stderr ? `: ${stderr.trim()}` : ''}`));
        return;
      }
      if (code !== 0 && result.status !== 'error') {
        reject(new Error(stderr.trim() || `Backend exited with code ${code}`));
        return;
      }
      resolve(result);
    });

    child.stdin.end(JSON.stringify(request));
  });
}

ipcMain.handle('budget:request', (_event, request) => {
  const operation = pythonRequestQueue.then(() => invokePython(request));
  pythonRequestQueue = operation.catch(() => {});
  return operation;
});

ipcMain.handle('budget:open-file', async (_event, name, reveal) => {
  if (typeof name !== 'string' || path.basename(name) !== name) {
    throw new Error('Invalid document name.');
  }
  const filePath = path.join(dataDir, 'Output', name);
  if (!fs.existsSync(filePath) || !fs.statSync(filePath).isFile()) {
    throw new Error('Document not found.');
  }
  if (reveal) {
    shell.showItemInFolder(filePath);
    return;
  }
  const error = await shell.openPath(filePath);
  if (error) throw new Error(error);
});

ipcMain.handle('budget:show-database', () => {
  const databasePath = path.join(dataDir, 'database.xlsx');
  if (!fs.existsSync(databasePath) || !fs.statSync(databasePath).isFile()) {
    throw new Error('Database workbook not found.');
  }
  shell.showItemInFolder(databasePath);
});

function createWindow() {
  const window = new BrowserWindow({
    width: 1440,
    height: 960,
    minWidth: 1024,
    minHeight: 720,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  window.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('https://')) shell.openExternal(url);
    return { action: 'deny' };
  });
  window.loadFile(path.join(__dirname, '..', 'dist', 'index.html'));
}

app.whenReady().then(async () => {
  if (!hasSingleInstanceLock) return;
  try {
    await prepareDataDirectory();
  } catch (error) {
    dialog.showErrorBox('Unable to start', error.message);
    app.quit();
    return;
  }
  createWindow();
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});
