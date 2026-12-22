"use client";

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  ArrowRight,
  Building2,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Loader2,
  PhoneOutgoing,
  Search,
  Sparkles,
  Upload,
  Users,
  X,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useTenant } from '@/contexts/tenant-context';
import {
  downloadVoiceSurveyTemplate,
  executeVoiceSurvey,
  executeVoiceSurveyExcel,
  fetchSurveyCampaigns,
  fetchSurveyCompanyEmployees,
  type ExcelValidationPreviewResponse,
  type SurveyCampaignItem,
  type SurveyDepartmentOption,
  type SurveyEmployeeItem,
  type SurveyExecuteResponse,
} from '@/lib/voice/survey-api';

interface StartAiCallingFlowProps {
  onViewResults: (batchId?: string) => void;
}

export const StartAiCallingFlow: React.FC<StartAiCallingFlowProps> = ({ onViewResults }) => {
  const { availableCompanies, activeCompanyId, setActiveCompanyId } = useTenant();

  const [selectedCompanyId, setSelectedCompanyId] = useState<string>(activeCompanyId || '');
  const [campaigns, setCampaigns] = useState<SurveyCampaignItem[]>([]);
  const [selectedCampaignId, setSelectedCampaignId] = useState<string>('');
  const [campaignsLoading, setCampaignsLoading] = useState<boolean>(false);

  const [employees, setEmployees] = useState<SurveyEmployeeItem[]>([]);
  const [departments, setDepartments] = useState<SurveyDepartmentOption[]>([]);
  const [departmentFilter, setDepartmentFilter] = useState<string>('all');
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [employeesLoading, setEmployeesLoading] = useState<boolean>(false);

  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [batchName, setBatchName] = useState<string>('');
  const [confirmOpen, setConfirmOpen] = useState<boolean>(false);
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<SurveyExecuteResponse | null>(null);

  const [downloadingTemplate, setDownloadingTemplate] = useState<boolean>(false);
  const [uploadingExcel, setUploadingExcel] = useState<boolean>(false);
  const [excelFile, setExcelFile] = useState<File | null>(null);
  const [excelPreview, setExcelPreview] = useState<ExcelValidationPreviewResponse | null>(null);

  useEffect(() => {
    if (!selectedCompanyId && activeCompanyId) {
      setSelectedCompanyId(activeCompanyId);
    } else if (!selectedCompanyId && availableCompanies.length > 0) {
      setSelectedCompanyId(availableCompanies[0].company_id);
    }
  }, [activeCompanyId, availableCompanies, selectedCompanyId]);

  const loadCompanyData = useCallback(async (companyId: string) => {
    if (!companyId) return;
    setCampaignsLoading(true);
    setEmployeesLoading(true);
    setError(null);
    setSelectedIds(new Set());
    try {
      const [campRes, empRes] = await Promise.all([
        fetchSurveyCampaigns(companyId),
        fetchSurveyCompanyEmployees(companyId),
      ]);
      const campItems = campRes.items || [];
      setCampaigns(campItems);
      const firstEligible = campItems.find((c) => c.eligible_for_cohort_streaming);
      setSelectedCampaignId(firstEligible ? firstEligible.id : (campItems[0]?.id || ''));
      setEmployees(empRes.items || []);
      setDepartments(empRes.departments || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load company voice survey data.');
    } finally {
      setCampaignsLoading(false);
      setEmployeesLoading(false);
    }
  }, []);

  useEffect(() => {
    if (selectedCompanyId) {
      void loadCompanyData(selectedCompanyId);
    }
  }, [selectedCompanyId, loadCompanyData]);

  const handleCompanyChange = (newCompanyId: string) => {
    setSelectedCompanyId(newCompanyId);
    setResult(null);
    setExcelFile(null);
    setExcelPreview(null);
    setDepartmentFilter('all');
    setSearchQuery('');
    void setActiveCompanyId(newCompanyId);
  };

  const handleCampaignChange = (newCampaignId: string) => {
    setSelectedCampaignId(newCampaignId);
    setResult(null);
    setError(null);
    setExcelFile(null);
    setExcelPreview(null);
  };

  const filteredEmployees = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return employees.filter((e) => {
      if (departmentFilter !== 'all' && e.department_id !== departmentFilter) {
        return false;
      }
      if (q) {
        const hay = `${e.name} ${e.user_id} ${e.phone || ''} ${e.email || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [employees, departmentFilter, searchQuery]);

  const contactableFiltered = useMemo(
    () => filteredEmployees.filter((e) => e.contactable),
    [filteredEmployees]
  );

  const allFilteredSelected =
    contactableFiltered.length > 0 && contactableFiltered.every((e) => selectedIds.has(e.user_id));

  const toggleSelectAll = () => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (allFilteredSelected) {
        contactableFiltered.forEach((e) => next.delete(e.user_id));
      } else {
        contactableFiltered.forEach((e) => next.add(e.user_id));
      }
      return next;
    });
  };

  const toggleEmployee = (userId: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(userId)) next.delete(userId);
      else next.add(userId);
      return next;
    });
  };

  const selectedCampaign = useMemo(
    () => campaigns.find((c) => c.id === selectedCampaignId) || null,
    [campaigns, selectedCampaignId]
  );

  const requiresExcel = Boolean(selectedCampaign?.requires_excel);
  const excelVariables = useMemo(
    () => (selectedCampaign?.variable_definitions || []).filter((v) => v.source === 'excel'),
    [selectedCampaign]
  );

  const handleDownloadTemplate = async () => {
    if (!selectedCampaign || !selectedCompanyId) return;
    setDownloadingTemplate(true);
    setError(null);
    try {
      const { blob, filename } = await downloadVoiceSurveyTemplate(selectedCampaign.id, selectedCompanyId);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to download campaign Excel template.');
    } finally {
      setDownloadingTemplate(false);
    }
  };

  const handleExcelFileChange = async (file: File | null) => {
    setExcelFile(file);
    setExcelPreview(null);
    setResult(null);
    setError(null);
    if (!file || !selectedCampaign || !selectedCompanyId) return;
    setUploadingExcel(true);
    try {
      const res = await executeVoiceSurveyExcel({
        company_id: selectedCompanyId,
        campaign_id: selectedCampaign.id,
        file,
        batch_name: batchName.trim() || undefined,
        confirm: false,
      });
      setExcelPreview(res as ExcelValidationPreviewResponse);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to validate uploaded Excel file.');
      setExcelFile(null);
    } finally {
      setUploadingExcel(false);
    }
  };

  const handleOpenConfirm = () => {
    setError(null);
    if (!selectedCompanyId) {
      setError('Please select a company.');
      return;
    }
    if (!selectedCampaign) {
      setError('Please select an assigned Sarvam campaign.');
      return;
    }
    if (!selectedCampaign.eligible_for_cohort_streaming) {
      setError(`Campaign "${selectedCampaign.campaign_name}" (${selectedCampaign.campaign_status}) is not eligible for cohort streaming.`);
      return;
    }
    if (requiresExcel) {
      if (!excelFile || !excelPreview) {
        setError('Please upload and validate a completed Excel template first.');
        return;
      }
      if (excelPreview.valid_rows === 0) {
        setError('No valid employees found in the uploaded Excel file.');
        return;
      }
    } else if (selectedIds.size === 0) {
      setError('Please select at least one contactable employee.');
      return;
    }
    setConfirmOpen(true);
  };

  const handleConfirmExecute = async () => {
    if (submitting || !selectedCampaign) return;
    setSubmitting(true);
    setError(null);
    try {
      const clientRequestId =
        typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random()}`;
      const res = requiresExcel && excelFile
        ? (await executeVoiceSurveyExcel({
            company_id: selectedCompanyId,
            campaign_id: selectedCampaign.id,
            file: excelFile,
            batch_name: batchName.trim() || undefined,
            confirm: true,
            client_request_id: clientRequestId,
          })) as SurveyExecuteResponse
        : await executeVoiceSurvey({
            company_id: selectedCompanyId,
            campaign_id: selectedCampaign.id,
            employee_ids: Array.from(selectedIds),
            department_id: departmentFilter !== 'all' ? departmentFilter : null,
            batch_name: batchName.trim() || undefined,
            client_request_id: clientRequestId,
          });
      setResult(res);
      setConfirmOpen(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to initiate AI Evaluation calls.');
      setConfirmOpen(false);
    } finally {
      setSubmitting(false);
    }
  };

  const readyRecipientCount = requiresExcel ? (excelPreview?.valid_rows || 0) : selectedIds.size;

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Start AI Calling</h1>
          <p className="text-sm text-slate-500">
            Select a company, choose an assigned Sarvam campaign, pick employees, and launch AI Evaluation calls.
          </p>
        </div>
        <Button
          onClick={handleOpenConfirm}
          disabled={submitting || readyRecipientCount === 0 || !selectedCampaign?.eligible_for_cohort_streaming}
          className="bg-blue-600 hover:bg-blue-700 text-white gap-2"
        >
          {submitting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
          AI Evaluation ({readyRecipientCount})
        </Button>
      </div>

      {error && (
        <div className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 rounded-lg text-sm flex items-start gap-2">
          <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {result && (
        <div className="bg-emerald-50 border border-emerald-200 rounded-xl p-5 space-y-3">
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-center gap-2 text-emerald-800 font-semibold">
              <CheckCircle2 className="w-5 h-5" />
              <span>AI Evaluation Cohort Submitted</span>
            </div>
            <Button
              variant="outline"
              size="sm"
              onClick={() => onViewResults(result.batch_id)}
              className="gap-1.5 border-emerald-300 text-emerald-800 hover:bg-emerald-100"
            >
              View Call History & Results <ArrowRight className="w-4 h-4" />
            </Button>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-sm">
            <div className="bg-white/80 rounded-lg p-3 border border-emerald-100">
              <div className="text-xs text-slate-500">Batch</div>
              <div className="font-medium text-slate-900 truncate">{result.batch_name}</div>
            </div>
            <div className="bg-white/80 rounded-lg p-3 border border-emerald-100">
              <div className="text-xs text-slate-500">Campaign</div>
              <div className="font-medium text-slate-900 truncate">{result.campaign_name}</div>
            </div>
            <div className="bg-white/80 rounded-lg p-3 border border-emerald-100">
              <div className="text-xs text-slate-500">Recipients (Accepted / Rejected)</div>
              <div className="font-medium text-slate-900">
                {result.total_recipients} ({result.accepted_recipients} / {result.rejected_recipients})
              </div>
            </div>
            <div className="bg-white/80 rounded-lg p-3 border border-emerald-100">
              <div className="text-xs text-slate-500">Cohort ID & Status</div>
              <div className="font-mono text-xs text-slate-900 truncate">
                {result.cohort_ids[0] || 'pending'} · {result.status} / {result.call_execution_status}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Step 1 & Step 2: Company & Campaign */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 bg-white border border-slate-200 rounded-xl p-4">
        <div>
          <label className="block text-xs font-medium text-slate-600 mb-1.5">
            <Building2 className="w-3.5 h-3.5 inline mr-1" />
            1. Company
          </label>
          <select
            value={selectedCompanyId}
            onChange={(e) => handleCompanyChange(e.target.value)}
            className="w-full h-9 rounded-md border border-slate-200 bg-white px-3 text-sm text-slate-900"
          >
            {availableCompanies.map((c) => (
              <option key={c.company_id} value={c.company_id}>
                {c.name || c.company_id}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-600 mb-1.5">
            <PhoneOutgoing className="w-3.5 h-3.5 inline mr-1" />
            2. Assigned Sarvam Campaign
          </label>
          {campaignsLoading ? (
            <div className="h-9 flex items-center text-sm text-slate-500 gap-2">
              <Loader2 className="w-4 h-4 animate-spin" /> Loading campaigns...
            </div>
          ) : (
            <select
              value={selectedCampaignId}
              onChange={(e) => handleCampaignChange(e.target.value)}
              className="w-full h-9 rounded-md border border-slate-200 bg-white px-3 text-sm text-slate-900"
            >
              {campaigns.length === 0 && <option value="">No assigned campaigns</option>}
              {campaigns.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.campaign_name} ({c.agent_name || 'Agent'} · {c.campaign_status})
                </option>
              ))}
            </select>
          )}
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-600 mb-1.5">
            Batch Name (Optional)
          </label>
          <input
            type="text"
            value={batchName}
            onChange={(e) => setBatchName(e.target.value)}
            placeholder="e.g. Health Survey — Q4"
            className="w-full h-9 rounded-md border border-slate-200 bg-white px-3 text-sm text-slate-900"
          />
        </div>
      </div>

      {/* Step 3: Either Supplementary Excel Workflow (Case B) or Employee Checkbox Selection (Case A) */}
      {requiresExcel ? (
        <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-200 pb-4">
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <FileSpreadsheet className="w-4 h-4 text-blue-600" />
                <h2 className="text-sm font-semibold text-slate-900">
                  3. Campaign Supplementary Inputs (Excel Template)
                </h2>
              </div>
              <p className="text-xs text-slate-500">
                This campaign requires {excelVariables.length} additional field(s) not stored in Lucid. Download the template with your authorized employees, fill the supplementary columns, and upload it for validation.
              </p>
            </div>
            <Button
              type="button"
              variant="outline"
              onClick={handleDownloadTemplate}
              disabled={downloadingTemplate || !selectedCampaign?.eligible_for_cohort_streaming}
              className="gap-2 shrink-0"
            >
              {downloadingTemplate ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}
              Download Template (.xlsx)
            </Button>
          </div>

          <div className="flex flex-wrap gap-2">
            {excelVariables.map((v) => (
              <span
                key={v.key}
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs bg-slate-100 text-slate-700 border border-slate-200"
              >
                <span className="font-medium">{v.label}{v.required ? ' *' : ''}</span>
                <span className="text-slate-400">({v.type})</span>
              </span>
            ))}
          </div>

          <div className="border-2 border-dashed border-slate-200 rounded-lg p-5 flex flex-col sm:flex-row items-center justify-between gap-4 bg-slate-50/60">
            <div className="flex items-center gap-3">
              <Upload className="w-5 h-5 text-slate-500 shrink-0" />
              <div className="text-sm">
                <div className="font-medium text-slate-900">
                  {excelFile ? excelFile.name : 'Upload completed .xlsx workbook'}
                </div>
                <div className="text-xs text-slate-500">
                  Employee ID, Name, and Department are resolved from Lucid; invalid rows are reported individually.
                </div>
              </div>
            </div>
            <label className="cursor-pointer inline-flex items-center gap-2 px-3 py-2 rounded-md bg-white border border-slate-300 text-sm font-medium text-slate-700 hover:bg-slate-50 shrink-0">
              {uploadingExcel ? <Loader2 className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}
              {uploadingExcel ? 'Validating...' : (excelFile ? 'Replace .xlsx' : 'Choose .xlsx')}
              <input
                type="file"
                accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                className="hidden"
                disabled={uploadingExcel}
                onChange={(e) => {
                  const f = e.target.files?.[0] || null;
                  void handleExcelFileChange(f);
                  e.target.value = '';
                }}
              />
            </label>
          </div>

          {excelPreview && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-sm">
                <div className="rounded-lg border border-slate-200 p-3 bg-slate-50">
                  <div className="text-xs text-slate-500">Total Uploaded Rows</div>
                  <div className="text-lg font-semibold text-slate-900">{excelPreview.total_rows}</div>
                </div>
                <div className="rounded-lg border border-emerald-200 p-3 bg-emerald-50">
                  <div className="text-xs text-emerald-700">Valid Employees</div>
                  <div className="text-lg font-semibold text-emerald-800">{excelPreview.valid_rows}</div>
                </div>
                <div className="rounded-lg border border-red-200 p-3 bg-red-50">
                  <div className="text-xs text-red-700">Rejected Rows</div>
                  <div className="text-lg font-semibold text-red-800">{excelPreview.invalid_rows_count}</div>
                </div>
              </div>

              {excelPreview.invalid_rows.length > 0 && (
                <div className="border border-red-200 rounded-lg overflow-hidden">
                  <div className="bg-red-50 px-4 py-2 text-xs font-semibold text-red-800 border-b border-red-200">
                    Rejected Records ({excelPreview.invalid_rows.length})
                  </div>
                  <div className="overflow-x-auto max-h-56">
                    <table className="w-full text-xs text-left">
                      <thead className="bg-slate-50 text-slate-500 border-b border-slate-200">
                        <tr>
                          <th className="px-3 py-2">Row</th>
                          <th className="px-3 py-2">Employee ID</th>
                          <th className="px-3 py-2">Stage</th>
                          <th className="px-3 py-2">Rejection Reason</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {excelPreview.invalid_rows.map((r, idx) => (
                          <tr key={`${r.row_number ?? idx}-${r.employee_id ?? 'na'}`}>
                            <td className="px-3 py-2 font-mono">{r.row_number ?? '—'}</td>
                            <td className="px-3 py-2 font-mono">{r.employee_id || '—'}</td>
                            <td className="px-3 py-2">{r.stage || 'validation'}</td>
                            <td className="px-3 py-2 text-red-700">{r.reason}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {excelPreview.valid_records.length > 0 && (
                <div className="border border-slate-200 rounded-lg overflow-hidden">
                  <div className="bg-slate-50 px-4 py-2 text-xs font-semibold text-slate-700 border-b border-slate-200">
                    Valid Records Ready for Submission ({excelPreview.valid_records.length})
                  </div>
                  <div className="overflow-x-auto max-h-64">
                    <table className="w-full text-xs text-left">
                      <thead className="bg-slate-50 text-slate-500 border-b border-slate-200">
                        <tr>
                          <th className="px-3 py-2">Row</th>
                          <th className="px-3 py-2">Employee</th>
                          <th className="px-3 py-2">Phone</th>
                          <th className="px-3 py-2">Department</th>
                          {excelVariables.map((v) => (
                            <th key={v.key} className="px-3 py-2">{v.label}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {excelPreview.valid_records.map((rec) => (
                          <tr key={rec.employee_id}>
                            <td className="px-3 py-2 font-mono">{rec.row_number}</td>
                            <td className="px-3 py-2 font-medium text-slate-900">{rec.name}</td>
                            <td className="px-3 py-2 font-mono">{rec.masked_phone}</td>
                            <td className="px-3 py-2">{rec.department_name || '—'}</td>
                            {excelVariables.map((v) => (
                              <td key={v.key} className="px-3 py-2">{rec.excel_variables[v.key] || '—'}</td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      ) : (
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="p-4 border-b border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Users className="w-4 h-4 text-slate-600" />
            <h2 className="text-sm font-semibold text-slate-900">
              3. Select Employees ({selectedIds.size} selected of {contactableFiltered.length} contactable)
            </h2>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-2.5 top-2.5" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search name, ID, or phone..."
                className="h-9 pl-8 pr-3 rounded-md border border-slate-200 text-sm w-56"
              />
            </div>
            <select
              value={departmentFilter}
              onChange={(e) => setDepartmentFilter(e.target.value)}
              className="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm"
            >
              <option value="all">All Departments</option>
              {departments.map((d) => (
                <option key={d.department_id} value={d.department_id}>
                  {d.department_name}
                </option>
              ))}
            </select>
          </div>
        </div>

        {employeesLoading ? (
          <div className="p-8 flex items-center justify-center text-slate-500 text-sm gap-2">
            <Loader2 className="w-4 h-4 animate-spin" /> Loading employees...
          </div>
        ) : filteredEmployees.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">
            No active employees found for the selected company and filters.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3 w-10">
                    <input
                      type="checkbox"
                      checked={allFilteredSelected}
                      onChange={toggleSelectAll}
                      disabled={contactableFiltered.length === 0}
                      aria-label="Select all contactable employees"
                    />
                  </th>
                  <th className="px-4 py-3">Employee</th>
                  <th className="px-4 py-3">Employee ID</th>
                  <th className="px-4 py-3">Phone</th>
                  <th className="px-4 py-3">Department</th>
                  <th className="px-4 py-3">Sub-department</th>
                  <th className="px-4 py-3">Manager</th>
                  <th className="px-4 py-3">Call Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filteredEmployees.map((emp) => (
                  <tr key={emp.user_id} className={!emp.contactable ? 'bg-slate-50/70 text-slate-400' : 'hover:bg-slate-50'}>
                    <td className="px-4 py-3">
                      <input
                        type="checkbox"
                        checked={selectedIds.has(emp.user_id)}
                        disabled={!emp.contactable}
                        onChange={() => toggleEmployee(emp.user_id)}
                        aria-label={`Select ${emp.name}`}
                      />
                    </td>
                    <td className="px-4 py-3 font-medium text-slate-900">{emp.name}</td>
                    <td className="px-4 py-3 font-mono text-xs">{emp.user_id.slice(0, 8)}…</td>
                    <td className="px-4 py-3">
                      {emp.phone_valid ? (
                        <span className="font-mono text-xs text-slate-700">{emp.normalized_phone}</span>
                      ) : (
                        <span className="inline-flex items-center px-2 py-0.5 rounded text-xs bg-red-50 text-red-700 border border-red-200">
                          {emp.phone_error || 'Invalid phone'}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">{emp.department_name || '—'}</td>
                    <td className="px-4 py-3">{emp.sub_department_name || '—'}</td>
                    <td className="px-4 py-3">{emp.manager_name || '—'}</td>
                    <td className="px-4 py-3">
                      {emp.latest_call_status ? (
                        <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs bg-slate-100 text-slate-700">
                          {emp.latest_call_status}
                        </span>
                      ) : (
                        '—'
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      )}

      {/* Step 4: Confirmation Modal */}
      {confirmOpen && selectedCampaign && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <div className="bg-white rounded-xl max-w-md w-full p-6 space-y-4 shadow-xl">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-slate-900">Confirm AI Evaluation</h3>
              <button type="button" onClick={() => !submitting && setConfirmOpen(false)}>
                <X className="w-4 h-4 text-slate-500" />
              </button>
            </div>
            <p className="text-sm text-slate-600">
              You are about to initiate AI Evaluation calls for <strong>{readyRecipientCount}</strong> employee(s) using campaign{' '}
              <strong>{selectedCampaign.campaign_name}</strong>
              {requiresExcel && excelPreview && excelPreview.invalid_rows_count > 0
                ? ` (${excelPreview.invalid_rows_count} invalid row(s) will be excluded and logged)`
                : ''}.
            </p>
            <div className="flex justify-end gap-2 pt-2">
              <Button variant="outline" onClick={() => setConfirmOpen(false)} disabled={submitting}>
                Cancel
              </Button>
              <Button onClick={handleConfirmExecute} disabled={submitting} className="bg-blue-600 hover:bg-blue-700 text-white gap-2">
                {submitting && <Loader2 className="w-4 h-4 animate-spin" />}
                Confirm & Start Calling
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
