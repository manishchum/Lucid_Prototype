"use client";

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  ArrowRight,
  Building2,
  CheckCircle2,
  Download,
  ExternalLink,
  FileSpreadsheet,
  Loader2,
  Lock,
  PhoneOutgoing,
  RefreshCw,
  Search,
  Sparkles,
  Upload,
  Users,
  X,
} from 'lucide-react';
import Link from 'next/link';
import { Button } from '@/components/ui/button';
import { useTenant } from '@/contexts/tenant-context';
import {
  downloadVoiceSurveyTemplate,
  executeVoiceSurvey,
  executeVoiceSurveyExcel,
  fetchSurveyCampaigns,
  fetchSurveyCompanyEmployees,
  revalidateVoiceSurveyExcelRow,
  submitVoiceSurveyExcelRows,
  type ExcelValidatedRow,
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
  const [excelRows, setExcelRows] = useState<ExcelValidatedRow[]>([]);
  const [revalidatingRow, setRevalidatingRow] = useState<number | null>(null);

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
    setExcelRows([]);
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
    setExcelRows([]);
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
    () => (selectedCampaign?.variable_definitions || []).filter((v) => v.active !== false),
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
    setExcelRows([]);
    setResult(null);
    setError(null);
    if (!file || !selectedCampaign || !selectedCompanyId) return;
    setUploadingExcel(true);
    try {
      const res = (await executeVoiceSurveyExcel({
        company_id: selectedCompanyId,
        campaign_id: selectedCampaign.id,
        file,
        batch_name: batchName.trim() || undefined,
        confirm: false,
      })) as ExcelValidationPreviewResponse;
      setExcelPreview(res);
      setExcelRows(res.rows || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to validate uploaded Excel file.');
      setExcelFile(null);
    } finally {
      setUploadingExcel(false);
    }
  };

  const handleEditInvalidCell = (rowNumber: number, key: string, value: string) => {
    setExcelRows((prev) =>
      prev.map((r) => {
        if (r.row_number !== rowNumber || r.status === 'valid') return r;
        return {
          ...r,
          excel_variables: {
            ...r.excel_variables,
            [key]: value,
          },
        };
      })
    );
  };

  const handleRevalidateRow = async (row: ExcelValidatedRow) => {
    if (!selectedCampaign || !selectedCompanyId || row.status === 'valid') return;
    setRevalidatingRow(row.row_number);
    setError(null);
    try {
      const existingValidIds = excelRows
        .filter((r) => r.row_number !== row.row_number && r.status === 'valid' && r.employee_id)
        .map((r) => r.employee_id as string);
      const updated = await revalidateVoiceSurveyExcelRow({
        company_id: selectedCompanyId,
        campaign_id: selectedCampaign.id,
        batch_id: excelPreview?.batch_id,
        row_number: row.row_number,
        employee_id: row.employee_id,
        excel_variables: row.excel_variables,
        existing_valid_employee_ids: existingValidIds,
      });
      setExcelRows((prev) =>
        prev.map((r) => (r.row_number === row.row_number ? updated : r))
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to revalidate row.');
    } finally {
      setRevalidatingRow(null);
    }
  };

  const excelValidCount = useMemo(
    () => excelRows.filter((r) => r.status === 'valid').length,
    [excelRows]
  );
  const excelInvalidCount = useMemo(
    () => excelRows.filter((r) => r.status === 'invalid').length,
    [excelRows]
  );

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
      if (excelValidCount === 0) {
        setError('No valid employees found. Fix invalid rows or update phone numbers in Console -> Assign Sprints.');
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
        ? await submitVoiceSurveyExcelRows({
            company_id: selectedCompanyId,
            campaign_id: selectedCampaign.id,
            batch_id: excelPreview?.batch_id,
            original_filename: excelPreview?.original_filename || excelFile.name,
            batch_name: batchName.trim() || undefined,
            client_request_id: clientRequestId,
            rows: excelRows.map((r) => ({
              row_number: r.row_number,
              employee_id: r.employee_id,
              excel_variables: r.excel_variables,
            })),
          })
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

  const readyRecipientCount = requiresExcel ? excelValidCount : selectedIds.size;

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
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600 bg-slate-50 border border-slate-200 rounded-lg px-3 py-2">
                <span>
                  Uploaded file: <strong className="text-slate-900">{excelPreview.original_filename}</strong>
                </span>
                <Link
                  href="/admin/dashboard/employees"
                  className="inline-flex items-center gap-1 text-blue-600 hover:text-blue-800 font-medium"
                >
                  Need to fix an employee phone number? Go to Console → Assign Sprints <ExternalLink className="w-3 h-3" />
                </Link>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-sm">
                <div className="rounded-lg border border-slate-200 p-3 bg-slate-50">
                  <div className="text-xs text-slate-500">Total Uploaded</div>
                  <div className="text-lg font-semibold text-slate-900">{excelRows.length}</div>
                </div>
                <div className="rounded-lg border border-emerald-200 p-3 bg-emerald-50">
                  <div className="text-xs text-emerald-700">Valid Employees</div>
                  <div className="text-lg font-semibold text-emerald-800">{excelValidCount}</div>
                </div>
                <div className="rounded-lg border border-red-200 p-3 bg-red-50">
                  <div className="text-xs text-red-700">Invalid Employees</div>
                  <div className="text-lg font-semibold text-red-800">{excelInvalidCount}</div>
                </div>
                <div className="rounded-lg border border-blue-200 p-3 bg-blue-50">
                  <div className="text-xs text-blue-700">Ready for Calling</div>
                  <div className="text-lg font-semibold text-blue-800">{excelValidCount}</div>
                </div>
              </div>

              <div className="border border-slate-200 rounded-lg overflow-hidden">
                <div className="bg-slate-50 px-4 py-2.5 text-xs font-semibold text-slate-700 border-b border-slate-200 flex items-center justify-between">
                  <span>Uploaded Records Validation ({excelRows.length})</span>
                  <span className="font-normal text-slate-500">
                    Valid rows are locked. Invalid rows allow editing campaign parameters only.
                  </span>
                </div>
                <div className="overflow-x-auto max-h-[28rem]">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50 text-slate-500 border-b border-slate-200 sticky top-0 z-10">
                      <tr>
                        <th className="px-3 py-2">Row</th>
                        <th className="px-3 py-2">Employee Name</th>
                        <th className="px-3 py-2">Phone Number</th>
                        {excelVariables.map((v) => (
                          <th key={v.key} className="px-3 py-2">
                            {v.label}{v.required ? ' *' : ''}
                          </th>
                        ))}
                        <th className="px-3 py-2">Status</th>
                        <th className="px-3 py-2">Validation / Rejection Reason</th>
                        <th className="px-3 py-2 text-right">Action</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {excelRows.map((rec) => {
                        const isValid = rec.status === 'valid';
                        const isRevalidating = revalidatingRow === rec.row_number;
                        return (
                          <tr key={`${rec.row_number}-${rec.employee_id ?? 'na'}`} className={isValid ? 'bg-white' : 'bg-red-50/30'}>
                            <td className="px-3 py-2 font-mono text-slate-500">{rec.row_number}</td>
                            <td className="px-3 py-2 font-medium text-slate-900">
                              {rec.name || <span className="text-slate-400">Unknown</span>}
                            </td>
                            <td className="px-3 py-2 font-mono text-slate-700">
                              {rec.masked_phone || <span className="text-slate-400">—</span>}
                            </td>
                            {excelVariables.map((v) => {
                              const rawVal = rec.excel_variables?.[v.key];
                              const strVal = rawVal !== undefined && rawVal !== null ? String(rawVal) : '';
                              const fieldErr = rec.field_errors?.[v.key];
                              if (isValid) {
                                return (
                                  <td key={v.key} className="px-3 py-2 text-slate-700">
                                    {strVal || '—'}
                                  </td>
                                );
                              }
                              const inputBorder = fieldErr ? 'border-red-400 bg-red-50/40' : 'border-slate-300 bg-white';
                              if (v.type === 'select' && v.options && v.options.length > 0) {
                                return (
                                  <td key={v.key} className="px-3 py-1.5 align-top">
                                    <select
                                      value={strVal}
                                      onChange={(e) => handleEditInvalidCell(rec.row_number, v.key, e.target.value)}
                                      className={`h-7 px-2 rounded border text-xs text-slate-900 min-w-[110px] ${inputBorder}`}
                                    >
                                      <option value="">Select...</option>
                                      {v.options.map((opt) => (
                                        <option key={opt} value={opt}>{opt}</option>
                                      ))}
                                    </select>
                                    {fieldErr && <div className="text-[10px] text-red-600 mt-0.5">{fieldErr}</div>}
                                  </td>
                                );
                              }
                              if (v.type === 'boolean') {
                                return (
                                  <td key={v.key} className="px-3 py-1.5 align-top">
                                    <select
                                      value={strVal.toLowerCase()}
                                      onChange={(e) => handleEditInvalidCell(rec.row_number, v.key, e.target.value)}
                                      className={`h-7 px-2 rounded border text-xs text-slate-900 ${inputBorder}`}
                                    >
                                      <option value="">Select...</option>
                                      <option value="true">true</option>
                                      <option value="false">false</option>
                                    </select>
                                    {fieldErr && <div className="text-[10px] text-red-600 mt-0.5">{fieldErr}</div>}
                                  </td>
                                );
                              }
                              return (
                                <td key={v.key} className="px-3 py-1.5 align-top">
                                  <input
                                    type={v.type === 'number' ? 'number' : v.type === 'date' ? 'date' : 'text'}
                                    value={strVal}
                                    onChange={(e) => handleEditInvalidCell(rec.row_number, v.key, e.target.value)}
                                    className={`h-7 px-2 rounded border text-xs text-slate-900 min-w-[110px] ${inputBorder}`}
                                  />
                                  {fieldErr && <div className="text-[10px] text-red-600 mt-0.5">{fieldErr}</div>}
                                </td>
                              );
                            })}
                            <td className="px-3 py-2">
                              {isValid ? (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-emerald-50 text-emerald-700 border border-emerald-200">
                                  <Lock className="w-3 h-3" /> Valid
                                </span>
                              ) : (
                                <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium bg-red-50 text-red-700 border border-red-200">
                                  Invalid
                                </span>
                              )}
                            </td>
                            <td className="px-3 py-2 text-red-700 max-w-xs">
                              {isValid ? (
                                <span className="text-slate-400">—</span>
                              ) : (
                                <div className="space-y-1">
                                  <div>{rec.reason}</div>
                                  {rec.stage === 'phone' && (
                                    <Link
                                      href="/admin/dashboard/employees"
                                      className="inline-flex items-center gap-1 text-[11px] text-blue-600 hover:underline font-medium"
                                    >
                                      Update in Console → Assign Sprints <ExternalLink className="w-2.5 h-2.5" />
                                    </Link>
                                  )}
                                </div>
                              )}
                            </td>
                            <td className="px-3 py-2 text-right">
                              {isValid ? (
                                <span className="text-[11px] text-slate-400">Locked</span>
                              ) : (
                                <button
                                  type="button"
                                  disabled={isRevalidating}
                                  onClick={() => void handleRevalidateRow(rec)}
                                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-blue-200 bg-blue-50 text-blue-700 hover:bg-blue-100 text-[11px] font-medium disabled:opacity-50"
                                >
                                  {isRevalidating ? <Loader2 className="w-3 h-3 animate-spin" /> : <RefreshCw className="w-3 h-3" />}
                                  Revalidate
                                </button>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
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
              {requiresExcel && excelInvalidCount > 0
                ? ` (${excelInvalidCount} invalid row(s) will be skipped and logged)`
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
