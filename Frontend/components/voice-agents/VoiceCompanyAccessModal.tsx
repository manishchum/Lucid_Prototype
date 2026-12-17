"use client";

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  Check,
  Loader2,
  PhoneOutgoing,
  Search,
  Users,
  X,
} from 'lucide-react';
import {
  fetchCompanyCampaignAllocations,
  fetchCompanyEmployeesAccess,
  fetchEmployeeCampaignPermissions,
  saveCompanyCampaignAllocations,
  saveEmployeeCampaignPermissions,
  type CompanyAllocationItem,
  type CompanyEmployeeAccessSummary,
  type EmployeeCampaignAccessItem,
} from '@/lib/voice/access-api';

interface VoiceCompanyAccessModalProps {
  companyId: string;
  companyName: string;
  isOpen: boolean;
  onClose: () => void;
  onSaved?: (allocatedCount: number) => void;
}

export const VoiceCompanyAccessModal: React.FC<VoiceCompanyAccessModalProps> = ({
  companyId,
  companyName,
  isOpen,
  onClose,
  onSaved,
}) => {
  const [tab, setTab] = useState<'campaigns' | 'employees'>('campaigns');
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Company campaign allocations
  const [allocations, setAllocations] = useState<CompanyAllocationItem[]>([]);
  const [selectedCampaignIds, setSelectedCampaignIds] = useState<Set<string>>(new Set());
  const [campSearch, setCampSearch] = useState('');

  // Employee permissions
  const [employees, setEmployees] = useState<CompanyEmployeeAccessSummary[]>([]);
  const [empSearch, setEmpSearch] = useState('');
  const [editingEmployee, setEditingEmployee] = useState<CompanyEmployeeAccessSummary | null>(null);
  const [empCampaigns, setEmpCampaigns] = useState<EmployeeCampaignAccessItem[]>([]);
  const [empSelectedIds, setEmpSelectedIds] = useState<Set<string>>(new Set());
  const [loadingEmpDetail, setLoadingEmpDetail] = useState(false);

  const loadAll = useCallback(async () => {
    if (!companyId) return;
    setLoading(true);
    setError(null);
    try {
      const [campRes, empRes] = await Promise.all([
        fetchCompanyCampaignAllocations(companyId),
        fetchCompanyEmployeesAccess(companyId),
      ]);
      setAllocations(campRes);
      setSelectedCampaignIds(new Set(campRes.filter((c) => c.allocated).map((c) => c.id)));
      setEmployees(empRes);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load Voice Agents access.');
    } finally {
      setLoading(false);
    }
  }, [companyId]);

  useEffect(() => {
    if (isOpen) {
      setNotice(null);
      setEditingEmployee(null);
      void loadAll();
    }
  }, [isOpen, loadAll]);

  const filteredAllocations = useMemo(() => {
    const q = campSearch.trim().toLowerCase();
    if (!q) return allocations;
    return allocations.filter((c) =>
      `${c.campaign_name} ${c.description || ''} ${c.agent_name || ''}`.toLowerCase().includes(q)
    );
  }, [allocations, campSearch]);

  const filteredEmployees = useMemo(() => {
    const q = empSearch.trim().toLowerCase();
    if (!q) return employees;
    return employees.filter((e) =>
      `${e.name} ${e.email || ''} ${e.role}`.toLowerCase().includes(q)
    );
  }, [employees, empSearch]);

  if (!isOpen) return null;

  const toggleCompanyCampaign = (id: string) => {
    setSelectedCampaignIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleSaveCompanyAllocations = async () => {
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const res = await saveCompanyCampaignAllocations(companyId, Array.from(selectedCampaignIds));
      setNotice(`Saved ${res.allocated_count} allocated campaign(s) for ${companyName}.`);
      onSaved?.(res.allocated_count);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save allocations.');
    } finally {
      setSaving(false);
    }
  };

  const openEmployeeDrawer = async (emp: CompanyEmployeeAccessSummary) => {
    setEditingEmployee(emp);
    setLoadingEmpDetail(true);
    setError(null);
    try {
      const list = await fetchEmployeeCampaignPermissions(companyId, emp.user_id);
      setEmpCampaigns(list);
      setEmpSelectedIds(new Set(list.filter((c) => c.assigned).map((c) => c.id)));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load employee permissions.');
    } finally {
      setLoadingEmpDetail(false);
    }
  };

  const handleSaveEmployeePermissions = async () => {
    if (!editingEmployee) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const res = await saveEmployeeCampaignPermissions(
        companyId,
        editingEmployee.user_id,
        Array.from(empSelectedIds)
      );
      setNotice(
        `Updated ${editingEmployee.name}: ${res.assigned_count} campaign(s) assigned.`
      );
      setEditingEmployee(null);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save employee permissions.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-[2px] flex items-center justify-center p-4">
      <div className="w-full max-w-4xl max-h-[88vh] bg-white rounded-2xl border border-slate-200 shadow-2xl flex flex-col overflow-hidden">
        {/* Header */}
        <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between bg-slate-50/70">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              Voice Agents Access — {companyName}
            </h2>
            <p className="text-xs text-slate-500">
              Allocate global outbound campaigns to this company and assign explicit employee permissions.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Tabs */}
        <div className="px-6 border-b border-slate-200 flex items-center gap-6 bg-white">
          <button
            type="button"
            onClick={() => {
              setTab('campaigns');
              setEditingEmployee(null);
            }}
            className={`py-3 text-xs font-semibold border-b-2 inline-flex items-center gap-1.5 ${
              tab === 'campaigns'
                ? 'border-blue-600 text-blue-600'
                : 'border-transparent text-slate-600 hover:text-slate-900'
            }`}
          >
            <PhoneOutgoing className="w-3.5 h-3.5" />
            Company Campaigns ({selectedCampaignIds.size})
          </button>
          <button
            type="button"
            onClick={() => setTab('employees')}
            className={`py-3 text-xs font-semibold border-b-2 inline-flex items-center gap-1.5 ${
              tab === 'employees'
                ? 'border-blue-600 text-blue-600'
                : 'border-transparent text-slate-600 hover:text-slate-900'
            }`}
          >
            <Users className="w-3.5 h-3.5" />
            Employee Permissions ({employees.length})
          </button>
        </div>

        {/* Feedback */}
        {(error || notice) && (
          <div className="px-6 pt-3">
            {error && (
              <div className="rounded-xl bg-red-50 border border-red-200 px-3.5 py-2.5 text-xs text-red-700 flex items-center gap-2">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}
            {notice && (
              <div className="rounded-xl bg-emerald-50 border border-emerald-200 px-3.5 py-2.5 text-xs text-emerald-800 flex items-center gap-2">
                <Check className="w-4 h-4 shrink-0" />
                <span>{notice}</span>
              </div>
            )}
          </div>
        )}

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-6">
          {loading ? (
            <div className="py-12 flex items-center justify-center gap-2 text-sm text-slate-500">
              <Loader2 className="w-4 h-4 animate-spin" /> Loading...
            </div>
          ) : tab === 'campaigns' ? (
            <div className="space-y-4">
              <div className="relative">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={campSearch}
                  onChange={(e) => setCampSearch(e.target.value)}
                  placeholder="Search available outbound campaigns..."
                  className="w-full pl-9 pr-3 py-2 text-sm border border-slate-200 rounded-xl"
                />
              </div>

              {filteredAllocations.length === 0 ? (
                <div className="text-center py-8 text-sm text-slate-500">
                  No outbound campaigns available in the catalog.
                </div>
              ) : (
                <div className="divide-y divide-slate-100 border border-slate-200 rounded-xl overflow-hidden">
                  {filteredAllocations.map((camp) => {
                    const checked = selectedCampaignIds.has(camp.id);
                    return (
                      <label
                        key={camp.id}
                        className="flex items-start gap-3 p-4 hover:bg-slate-50 cursor-pointer"
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleCompanyCampaign(camp.id)}
                          className="mt-1 rounded border-slate-300 text-blue-600"
                        />
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-2">
                            <span className="text-sm font-medium text-slate-900">
                              {camp.campaign_name}
                            </span>
                            {camp.is_global && (
                              <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-purple-50 text-purple-700 border border-purple-100">
                                Global
                              </span>
                            )}
                            <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-slate-100 text-slate-600 capitalize">
                              {camp.campaign_status}
                            </span>
                          </div>
                          {camp.description && (
                            <p className="text-xs text-slate-500 mt-0.5 line-clamp-1">
                              {camp.description}
                            </p>
                          )}
                        </div>
                      </label>
                    );
                  })}
                </div>
              )}

              <div className="flex justify-end pt-2">
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void handleSaveCompanyAllocations()}
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-blue-600 text-white text-sm font-medium hover:bg-blue-700 disabled:opacity-50"
                >
                  {saving && <Loader2 className="w-4 h-4 animate-spin" />}
                  Save Company Allocation
                </button>
              </div>
            </div>
          ) : editingEmployee ? (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">
                    Manage Access: {editingEmployee.name}
                  </h3>
                  <p className="text-xs text-slate-500">
                    Only campaigns allocated to {companyName} can be assigned.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setEditingEmployee(null)}
                  className="text-xs font-medium text-slate-600 hover:text-slate-900"
                >
                  ← Back to Employees
                </button>
              </div>

              {loadingEmpDetail ? (
                <div className="py-8 flex items-center justify-center gap-2 text-sm text-slate-500">
                  <Loader2 className="w-4 h-4 animate-spin" /> Loading employee campaigns...
                </div>
              ) : empCampaigns.length === 0 ? (
                <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-800">
                  No campaigns are currently allocated to {companyName}. Allocate campaigns in the
                  &ldquo;Company Campaigns&rdquo; tab first.
                </div>
              ) : (
                <div className="divide-y divide-slate-100 border border-slate-200 rounded-xl overflow-hidden">
                  {empCampaigns.map((camp) => {
                    const checked = empSelectedIds.has(camp.id);
                    return (
                      <label
                        key={camp.id}
                        className="flex items-start gap-3 p-4 hover:bg-slate-50 cursor-pointer"
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => {
                            setEmpSelectedIds((prev) => {
                              const next = new Set(prev);
                              if (next.has(camp.id)) next.delete(camp.id);
                              else next.add(camp.id);
                              return next;
                            });
                          }}
                          className="mt-1 rounded border-slate-300 text-blue-600"
                        />
                        <div className="flex-1">
                          <div className="text-sm font-medium text-slate-900">
                            {camp.campaign_name}
                          </div>
                          {camp.description && (
                            <p className="text-xs text-slate-500 mt-0.5">{camp.description}</p>
                          )}
                        </div>
                      </label>
                    );
                  })}
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setEditingEmployee(null)}
                  className="px-4 py-2 rounded-xl border border-slate-200 text-sm font-medium text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={saving || empCampaigns.length === 0}
                  onClick={() => void handleSaveEmployeePermissions()}
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-blue-600 text-white text-sm font-medium hover:bg-blue-700 disabled:opacity-50"
                >
                  {saving && <Loader2 className="w-4 h-4 animate-spin" />}
                  Save Employee Permissions
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="relative">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={empSearch}
                  onChange={(e) => setEmpSearch(e.target.value)}
                  placeholder="Search employees by name, email, or role..."
                  className="w-full pl-9 pr-3 py-2 text-sm border border-slate-200 rounded-xl"
                />
              </div>

              <div className="border border-slate-200 rounded-xl overflow-hidden">
                <table className="min-w-full divide-y divide-slate-200 text-xs">
                  <thead className="bg-slate-50 text-slate-500 font-medium">
                    <tr>
                      <th className="px-4 py-3 text-left">Employee</th>
                      <th className="px-4 py-3 text-left">Role</th>
                      <th className="px-4 py-3 text-left">Assigned Campaigns</th>
                      <th className="px-4 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {filteredEmployees.map((emp) => (
                      <tr key={emp.user_id} className="hover:bg-slate-50">
                        <td className="px-4 py-3">
                          <div className="font-medium text-slate-900">{emp.name}</div>
                          {emp.email && <div className="text-slate-500">{emp.email}</div>}
                        </td>
                        <td className="px-4 py-3 text-slate-700">{emp.role}</td>
                        <td className="px-4 py-3">
                          <span
                            className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${
                              emp.assigned_campaign_count > 0
                                ? 'bg-emerald-50 text-emerald-700'
                                : 'bg-slate-100 text-slate-600'
                            }`}
                          >
                            {emp.assigned_campaign_count} campaign(s)
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right">
                          <button
                            type="button"
                            onClick={() => void openEmployeeDrawer(emp)}
                            className="px-3 py-1.5 rounded-lg border border-slate-200 bg-white text-slate-700 font-medium hover:bg-slate-50"
                          >
                            Manage Access
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
