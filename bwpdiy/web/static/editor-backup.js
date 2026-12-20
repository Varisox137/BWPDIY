// ================= 当前作品 / 完整卡库备份 =================
function backupStatus(text, isError = false) {
  const element = document.getElementById('c-backup-status');
  element.textContent = text;
  element.classList.toggle('error', isError);
}

function backupImportError(message) {
  backupStatus(message, true);
  alert(message);
}

function backupFilename(kind) {
  return `bwpdiy-${kind}-${new Date().toISOString().slice(0, 10)}.json`;
}

async function downloadBackupResponse(response, filename) {
  const url = URL.createObjectURL(await response.blob());
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

function missingImageNote(response) {
  const count = Number(response.headers.get('X-BWPDIY-Missing-Images') || 0);
  return count > 0 ? `；${count} 个卡图文件缺失，未包含在备份中` : '';
}

async function refreshLayoutsAfterBackupImport() {
  if (cardLayoutMode) exitCardLayout();
  const response = await fetch('/api/layout', {cache: 'reload'});
  if (!response.ok) throw new Error((await parseErrorDetail(response)).join('；'));
  layouts = await response.json();
  dirty = false;
  singleDirty = false;
  captureLayoutSnapshot();
  if (layoutInited) {
    buildTypes();
    selectType(curType);
  }
}

function backupEditContext() {
  return {contentRev, projectContentRev, layoutRevision, curProject, curCard, curMech, dirty, singleDirty};
}

function backupContextChanged(context) {
  return contentRev !== context.contentRev || projectContentRev !== context.projectContentRev ||
    layoutRevision !== context.layoutRevision ||
    curProject !== context.curProject || curCard !== context.curCard || curMech !== context.curMech ||
    dirty !== context.dirty || singleDirty !== context.singleDirty;
}

function backupImportSummary(result, suffix = '') {
  const notes = [`已导入 ${result.projects} 个项目、${result.cards} 个卡牌版本、${result.mechanisms} 个机制版本`];
  if (result.renamed_projects) notes.push(`重命名项目 ${result.renamed_projects} 个`);
  if (result.reassigned_ids) notes.push(`重编号卡牌组 ${result.reassigned_ids} 个`);
  if (result.renamed_mechanisms) notes.push(`重命名机制组 ${result.renamed_mechanisms} 个`);
  if (result.dropped_mech_shikigami) notes.push(`单作品机制转为项目归属 ${result.dropped_mech_shikigami} 个`);
  if (suffix) notes.push(suffix);
  return notes.join('；');
}

async function exportCurrentWorkBackup() {
  if (tutorialMode || askBusy() || storageBusy()) return;
  let body;
  if (curMech && mechForm) {
    body = {kind: 'mechanism', stem: curMech, data: mechForm,
      project: curProject || mechForm.project || '默认项目'};
  } else if (curProject && curCard && formData) {
    body = {kind: 'card', project: curProject, stem: curCard, data: formData};
  } else {
    backupStatus('请先选择要导出的卡牌或机制。', true);
    return;
  }
  backupStatus('正在导出当前作品…');
  pendingStorageWrites++;
  try {
    const response = await fetch('/api/backup/work', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    if (!response.ok) throw new Error((await parseErrorDetail(response)).join('；'));
    await downloadBackupResponse(response, backupFilename('work'));
    backupStatus('当前作品已导出（包含未保存修改）' + missingImageNote(response));
  } catch (error) {
    backupStatus(`当前作品导出失败：${error.message}`, true);
  } finally {
    pendingStorageWrites--;
  }
}

async function exportFullLibraryBackup() {
  if (tutorialMode || askBusy() || storageBusy()) return;
  if (hasUnsavedChanges()) {
    backupStatus('完整卡库只包含已保存内容，请先保存当前卡牌、机制、项目与布局修改。', true);
    return;
  }
  backupStatus('正在导出完整卡库…');
  pendingStorageWrites++;
  try {
    const response = await fetch('/api/backup/library');
    if (!response.ok) throw new Error((await parseErrorDetail(response)).join('；'));
    await downloadBackupResponse(response, backupFilename('library'));
    backupStatus('完整卡库已导出' + missingImageNote(response));
  } catch (error) {
    backupStatus('完整卡库导出失败：' + error.message, true);
  } finally {
    pendingStorageWrites--;
  }
}

async function importDesktopBackupFile(file) {
  if (tutorialMode || askBusy() || storageBusy() || !file) return;
  if (hasUnsavedChanges()) {
    backupImportError('当前有未保存修改，未进行导入。请先保存当前作品、项目与布局修改。');
    return;
  }
  if (file.size > 200 * 1024 * 1024) {
    backupImportError('导入失败：备份文件超过 200 MiB。');
    return;
  }
  let text, source;
  try {
    text = await file.text();
    source = JSON.parse(text);
  } catch (error) {
    backupImportError(`备份 JSON 解析失败：${error.message}`);
    return;
  }
  const hasLayout = source && source.schema !== 1 && source.layouts;
  if (!await confirmBackupDiscard(!!hasLayout)) return;
  const message = hasLayout
    ? '导入将合并作品，不会覆盖或删除既有项目；备份中的全局布局会覆盖当前全局布局。是否继续？'
    : '导入将合并作品，不会覆盖或删除既有项目。是否继续？';
  if (!confirm(message)) return;
  backupStatus('正在导入备份…');
  pendingStorageWrites++;
  const context = backupEditContext();
  try {
    const response = await fetch(`/api/backup/import?apply_layout=${hasLayout ? 1 : 0}`, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: text});
    if (!response.ok) throw new Error((await parseErrorDetail(response)).join('；'));
    const result = await response.json();
    const contextChanged = backupContextChanged(context);
    let layoutWarning = '';
    if (hasLayout && layoutRevision === context.layoutRevision &&
        dirty === context.dirty && singleDirty === context.singleDirty) {
      try { await refreshLayoutsAfterBackupImport(); }
      catch (error) { layoutWarning = `布局已写入，但界面刷新失败：${error.message}`; }
    } else if (hasLayout && contextChanged) {
      layoutWarning = '当前布局也有新修改，未用导入布局覆盖内存；请手动处理后再保存';
    }
    if (contextChanged) {
      backupStatus(backupImportSummary(result,
        ['检测到当前编辑已变化，未清空表单或切换选择', layoutWarning].filter(Boolean).join('；')));
      return;
    }
    const selected = result.selection || {};
    curProject = selected.project || null;
    curCard = null;
    if (curMech) exitMech();
    clearCard();
    await loadProjects(selected.stem || null);
    await loadMechs(selected.stem ? null : (selected.mechanism || null));
    backupStatus(backupImportSummary(result, layoutWarning));
  } catch (error) {
    backupImportError(`导入失败：${error.message}`);
  } finally {
    pendingStorageWrites--;
  }
}

document.getElementById('c-export-work').onclick = exportCurrentWorkBackup;
document.getElementById('c-export-library').onclick = exportFullLibraryBackup;
document.getElementById('c-import-backup').onclick = () => {
  if (!tutorialMode && !askBusy() && !storageBusy()) document.getElementById('c-backup-file').click();
};
document.getElementById('c-backup-file').onchange = async event => {
  try {
    const file = event.target.files && event.target.files[0];
    if (file) await importDesktopBackupFile(file);
  } finally {
    event.target.value = '';
  }
};

function isBackupFileDrag(event) {
  const types = event.dataTransfer && event.dataTransfer.types;
  return types && Array.from(types).includes('Files');
}

window.addEventListener('dragover', event => {
  if (!isBackupFileDrag(event)) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = 'copy';
});
window.addEventListener('drop', async event => {
  if (!isBackupFileDrag(event)) return;
  event.preventDefault();
  const files = Array.from(event.dataTransfer.files || []);
  if (!files.length) return;
  if (files.length !== 1) {
    backupImportError('导入失败：一次只能导入一个备份文件。');
    return;
  }
  await importDesktopBackupFile(files[0]);
});
