import ExcelJS from 'exceljs';

export interface CallLogExcelRow {
  attemptedAt: string;
  userName: string;
  phoneNumber: string;
  status: string;
  callSummary: string;
}

const HEADERS = [
  'Attempted At',
  'User Name',
  'Phone Number',
  'Status',
  'Call Summary',
] as const;

export async function exportCallLogsToExcel(
  rows: CallLogExcelRow[],
  filenameBase: string
): Promise<void> {
  const workbook = new ExcelJS.Workbook();
  const worksheet = workbook.addWorksheet('Call Logs', {
    views: [{ state: 'frozen', ySplit: 1 }],
  });

  worksheet.columns = [
    { header: HEADERS[0], key: 'attemptedAt', width: 18 },
    { header: HEADERS[1], key: 'userName', width: 22 },
    { header: HEADERS[2], key: 'phoneNumber', width: 18 },
    { header: HEADERS[3], key: 'status', width: 16 },
    { header: HEADERS[4], key: 'callSummary', width: 60 },
  ];

  // Style header row
  const headerRow = worksheet.getRow(1);
  headerRow.font = { bold: true, size: 11, color: { argb: 'FF0F172A' } };
  headerRow.fill = {
    type: 'pattern',
    pattern: 'solid',
    fgColor: { argb: 'FFF1F5F9' },
  };
  headerRow.alignment = { vertical: 'middle', horizontal: 'left' };
  headerRow.height = 24;

  // Add data rows
  for (const r of rows) {
    const dataRow = worksheet.addRow({
      attemptedAt: r.attemptedAt,
      userName: r.userName,
      phoneNumber: r.phoneNumber,
      status: r.status,
      callSummary: r.callSummary,
    });
    dataRow.alignment = { vertical: 'top', horizontal: 'left' };
    dataRow.getCell('callSummary').alignment = {
      vertical: 'top',
      horizontal: 'left',
      wrapText: true,
    };
  }

  // Auto-fit column widths with sensible min/max bounds
  const maxWidths = [24, 32, 22, 20, 65];
  const minWidths = [16, 16, 16, 14, 30];

  worksheet.columns.forEach((col, idx) => {
    let longest = HEADERS[idx].length;
    col.eachCell?.({ includeEmpty: false }, (cell, rowNumber) => {
      if (rowNumber === 1) return;
      const text = String(cell.value ?? '');
      // For wrapped Call Summary, cap single-line calculation
      const firstLineLen = text.split('\n').reduce((m, line) => Math.max(m, line.length), 0);
      if (firstLineLen > longest) {
        longest = firstLineLen;
      }
    });
    const clamped = Math.min(maxWidths[idx], Math.max(minWidths[idx], longest + 3));
    col.width = clamped;
  });

  // Enable AutoFilter on header row
  worksheet.autoFilter = {
    from: { row: 1, column: 1 },
    to: { row: 1, column: HEADERS.length },
  };

  const buffer = await workbook.xlsx.writeBuffer();
  const blob = new Blob([buffer], {
    type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  const safeName =
    filenameBase
      .replace(/[^a-zA-Z0-9_-]+/g, '_')
      .replace(/^_+|_+$/g, '') || 'voice_call_logs';
  a.href = url;
  a.download = `${safeName}.xlsx`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
