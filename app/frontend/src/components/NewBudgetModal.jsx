import { useState } from 'react';
import { AlertCircle, Loader2, Plus, Trash2, X } from 'lucide-react';
import { api } from '../api.js';

let nextUid = 1;
const uid = () => `id-${nextUid++}`;

const createSubRow = () => ({
  id: uid(),
  code: '',
  name: '',
  allocated: '',
});

const createMainSection = () => ({
  id: uid(),
  code: '',
  name: '',
  singleItem: false,
  allocated: '',
  subRows: [createSubRow()],
});

function parseAllocatedNumber(raw) {
  const cleaned = String(raw ?? '').replace(/,/g, '').trim();
  if (!cleaned) return { ok: false };
  if (!/^[+-]?(?:\d+\.?\d*|\.\d+)$/.test(cleaned)) return { ok: false };
  const num = Number(cleaned);
  if (!Number.isFinite(num) || num < 0) return { ok: false };
  return { ok: true, value: num };
}

export function buildValidatedBudgetPayload(sections) {
  if (!sections.length) {
    return { error: 'Please add at least one Main Budget category before saving.' };
  }

  const main = [];
  const sub = {};
  const seenMainCodes = new Set();
  const seenSubCodes = new Set();

  for (let i = 0; i < sections.length; i += 1) {
    const sec = sections[i];
    const mainCode = sec.code.trim();
    const mainName = sec.name.trim();

    if (!mainCode) {
      return { error: `Main Budget #${i + 1}: Main Budget Code is required.` };
    }
    if (!mainName) {
      return { error: `Main Budget "${mainCode}": Main Budget Name is required.` };
    }

    const mainCodeKey = mainCode.toLowerCase();
    if (seenMainCodes.has(mainCodeKey)) {
      return { error: `Duplicate Main Budget Code "${mainCode}". Each Main Budget Code must be unique.` };
    }
    seenMainCodes.add(mainCodeKey);

    main.push({ code: mainCode, name: mainName });
    const subKey = `${mainCode}. ${mainName}`;

    if (sec.singleItem) {
      if (seenSubCodes.has(mainCodeKey)) {
        return {
          error: `Duplicate Sub Budget Code "${mainCode}". Single-item main budget code collides with an existing sub-budget code.`,
        };
      }
      seenSubCodes.add(mainCodeKey);

      const parsed = parseAllocatedNumber(sec.allocated);
      if (!parsed.ok) {
        return {
          error: `Main Budget "${mainCode}": Allocated Value must be a valid non-negative number.`,
        };
      }

      sub[subKey] = [
        {
          code: mainCode,
          name: mainName,
          allocated: parsed.value,
        },
      ];
    } else {
      if (!sec.subRows.length) {
        return {
          error: `Main Budget "${mainCode}": Add at least one sub-budget row or check "Single budget item (no sub-budgets)".`,
        };
      }

      const items = [];
      for (let j = 0; j < sec.subRows.length; j += 1) {
        const row = sec.subRows[j];
        const subCode = row.code.trim();
        const subName = row.name.trim();

        if (!subCode) {
          return { error: `Main Budget "${mainCode}", Row #${j + 1}: Sub Budget Code is required.` };
        }
        if (!subName) {
          return { error: `Main Budget "${mainCode}", Sub Budget "${subCode}": Sub Budget Name is required.` };
        }

        const subCodeKey = subCode.toLowerCase();
        if (seenSubCodes.has(subCodeKey)) {
          return { error: `Duplicate Sub Budget Code "${subCode}". Each Sub Budget Code must be unique.` };
        }
        seenSubCodes.add(subCodeKey);

        const parsed = parseAllocatedNumber(row.allocated);
        if (!parsed.ok) {
          return {
            error: `Main Budget "${mainCode}", Sub Budget "${subCode}": Allocated Value must be a valid non-negative number.`,
          };
        }

        items.push({
          code: subCode,
          name: subName,
          allocated: parsed.value,
        });
      }

      sub[subKey] = items;
    }
  }

  return { payload: { main, sub } };
}

export default function NewBudgetModal({ onClose, onSaved }) {
  const [sections, setSections] = useState(() => [createMainSection()]);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  const addMainSection = () => {
    setError('');
    setSections((prev) => [...prev, createMainSection()]);
  };

  const removeMainSection = (sectionId) => {
    setError('');
    setSections((prev) => prev.filter((s) => s.id !== sectionId));
  };

  const updateMainSection = (sectionId, patch) => {
    setError('');
    setSections((prev) => prev.map((sec) => {
      if (sec.id !== sectionId) return sec;
      const updated = { ...sec, ...patch };
      if (patch.singleItem === false && updated.subRows.length === 0) {
        updated.subRows = [createSubRow()];
      }
      return updated;
    }));
  };

  const addSubRow = (sectionId) => {
    setError('');
    setSections((prev) => prev.map((sec) => (
      sec.id === sectionId
        ? { ...sec, subRows: [...sec.subRows, createSubRow()] }
        : sec
    )));
  };

  const removeSubRow = (sectionId, rowId) => {
    setError('');
    setSections((prev) => prev.map((sec) => (
      sec.id === sectionId
        ? { ...sec, subRows: sec.subRows.filter((r) => r.id !== rowId) }
        : sec
    )));
  };

  const updateSubRow = (sectionId, rowId, patch) => {
    setError('');
    setSections((prev) => prev.map((sec) => (
      sec.id === sectionId
        ? {
          ...sec,
          subRows: sec.subRows.map((row) => (
            row.id === rowId ? { ...row, ...patch } : row
          )),
        }
        : sec
    )));
  };

  const handleSave = async (event) => {
    event.preventDefault();
    const { payload, error: validationError } = buildValidatedBudgetPayload(sections);
    if (validationError) {
      setError(validationError);
      return;
    }

    setSaving(true);
    setError('');
    try {
      const response = await api.saveBudgets(payload);
      await onSaved(response);
    } catch (saveError) {
      setError(saveError.message || 'Failed to save new budget.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="overlay"
      onMouseDown={(e) => { if (e.target === e.currentTarget && !saving) onClose(); }}
    >
      <form
        className="budget-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="new-budget-title"
        onSubmit={handleSave}
      >
        <div className="budget-modal-head">
          <div>
            <span className="eyebrow">New budget setup</span>
            <h2 id="new-budget-title">Create New Budget</h2>
            <p className="muted">
              Group sub-budget lines under each main budget category, or mark a category as a single budget item.
            </p>
          </div>
          <div className="budget-modal-head-actions">
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={addMainSection}
              disabled={saving}
            >
              <Plus size={16} />
              + Add Main Budget
            </button>
            <button
              type="button"
              className="btn btn-icon btn-ghost"
              onClick={onClose}
              disabled={saving}
              aria-label="Close"
            >
              <X size={18} />
            </button>
          </div>
        </div>

        {error && (
          <div className="budget-error-banner" role="alert">
            <AlertCircle size={18} />
            <span>{error}</span>
          </div>
        )}

        <div className="budget-modal-body">
          {sections.length === 0 && (
            <div className="empty">
              <p>No main budget categories added yet.</p>
              <button type="button" className="btn btn-primary btn-sm" onClick={addMainSection}>
                <Plus size={16} />
                + Add Main Budget
              </button>
            </div>
          )}

          {sections.map((section, idx) => (
            <section key={section.id} className="budget-section">
              <div className={`budget-main-grid ${section.singleItem ? 'is-single' : ''}`}>
                <label className="field">
                  <span className="field-label">Main Budget Code <em>*</em></span>
                  <input
                    className="input mono"
                    placeholder={`e.g. ${idx === 0 ? 'B' : 'C'}`}
                    value={section.code}
                    disabled={saving}
                    onChange={(e) => updateMainSection(section.id, { code: e.target.value })}
                  />
                </label>

                <label className="field">
                  <span className="field-label">Main Budget Name <em>*</em></span>
                  <input
                    className="input"
                    placeholder="e.g. Direct Cost"
                    value={section.name}
                    disabled={saving}
                    onChange={(e) => updateMainSection(section.id, { name: e.target.value })}
                  />
                </label>

                {section.singleItem && (
                  <label className="field">
                    <span className="field-label">Allocated Value <em>*</em></span>
                    <input
                      className="input mono"
                      inputMode="decimal"
                      placeholder="e.g. 360,000"
                      value={section.allocated}
                      disabled={saving}
                      onChange={(e) => updateMainSection(section.id, { allocated: e.target.value })}
                    />
                  </label>
                )}

                <div className="budget-remove-main-wrap">
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    disabled={saving}
                    onClick={() => removeMainSection(section.id)}
                  >
                    <Trash2 size={15} />
                    Remove Main Budget
                  </button>
                </div>
              </div>

              <label className="budget-single-toggle">
                <input
                  type="checkbox"
                  checked={section.singleItem}
                  disabled={saving}
                  onChange={(e) => updateMainSection(section.id, { singleItem: e.target.checked })}
                />
                <span>Single budget item (no sub-budgets)</span>
              </label>

              {!section.singleItem && (
                <div className="budget-sub-box">
                  <div className="budget-sub-head">
                    <span>Sub Budget Code</span>
                    <span>Sub Budget Name</span>
                    <span>Allocated Value</span>
                    <span />
                  </div>

                  <div className="budget-sub-rows">
                    {section.subRows.map((row) => (
                      <div key={row.id} className="budget-sub-row">
                        <input
                          className="input mono"
                          aria-label="Sub Budget Code"
                          placeholder="e.g. B1.1"
                          value={row.code}
                          disabled={saving}
                          onChange={(e) => updateSubRow(section.id, row.id, { code: e.target.value })}
                        />
                        <input
                          className="input"
                          aria-label="Sub Budget Name"
                          placeholder="e.g. Resource Persons Payment 1"
                          value={row.name}
                          disabled={saving}
                          onChange={(e) => updateSubRow(section.id, row.id, { name: e.target.value })}
                        />
                        <input
                          className="input mono"
                          aria-label="Allocated Value"
                          inputMode="decimal"
                          placeholder="e.g. 360,000"
                          value={row.allocated}
                          disabled={saving}
                          onChange={(e) => updateSubRow(section.id, row.id, { allocated: e.target.value })}
                        />
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          disabled={saving}
                          onClick={() => removeSubRow(section.id, row.id)}
                        >
                          Remove Row
                        </button>
                      </div>
                    ))}
                  </div>

                  <div className="budget-sub-actions">
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={saving}
                      onClick={() => addSubRow(section.id)}
                    >
                      <Plus size={15} />
                      + Add Sub-Budget Line
                    </button>
                  </div>
                </div>
              )}
            </section>
          ))}
        </div>

        <div className="budget-modal-foot">
          <button
            type="button"
            className="btn btn-sm"
            onClick={addMainSection}
            disabled={saving}
          >
            <Plus size={16} />
            + Add Main Budget
          </button>

          <div className="budget-modal-foot-right">
            <button type="button" className="btn" onClick={onClose} disabled={saving}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={saving}>
              {saving && <Loader2 size={16} className="spin" />}
              {saving ? 'Saving…' : 'Save New Budget'}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}
