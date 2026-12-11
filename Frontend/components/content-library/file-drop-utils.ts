export type ExtractedDropResult = {
  files: File[];
  folderName: string | null;
  oversizedNames: string[];
};

const MAX_FILE_BYTES = 50 * 1024 * 1024;

type FileSystemEntryLike = {
  isFile: boolean;
  isDirectory: boolean;
  name: string;
  file?: (cb: (file: File) => void, err?: (e: unknown) => void) => void;
  createReader?: () => {
    readEntries: (
      cb: (entries: FileSystemEntryLike[]) => void,
      err?: (e: unknown) => void
    ) => void;
  };
};

async function readEntryRecursive(entry: FileSystemEntryLike): Promise<File[]> {
  if (entry.isFile && entry.file) {
    return new Promise((resolve) => {
      entry.file!(
        (file) => resolve([file]),
        () => resolve([])
      );
    });
  }

  if (entry.isDirectory && entry.createReader) {
    const reader = entry.createReader();
    const allEntries: FileSystemEntryLike[] = [];

    const readBatch = (): Promise<FileSystemEntryLike[]> =>
      new Promise((resolve) => {
        reader.readEntries(
          (entries) => resolve(entries),
          () => resolve([])
        );
      });

    let batch = await readBatch();
    while (batch.length > 0) {
      allEntries.push(...batch);
      batch = await readBatch();
    }

    const nested = await Promise.all(allEntries.map(readEntryRecursive));
    return nested.flat();
  }

  return [];
}

/**
 * Extracts files (including files inside dropped OS folders) from a DragEvent DataTransfer.
 */
export async function extractDroppedFiles(
  dataTransfer: DataTransfer
): Promise<ExtractedDropResult> {
  const items = dataTransfer.items ? Array.from(dataTransfer.items) : [];
  let folderName: string | null = null;
  let rawFiles: File[] = [];

  const entries = items
    .map((item) =>
      typeof (item as DataTransferItem & { webkitGetAsEntry?: () => unknown })
        .webkitGetAsEntry === "function"
        ? ((
            item as DataTransferItem & {
              webkitGetAsEntry: () => FileSystemEntryLike | null;
            }
          ).webkitGetAsEntry() as FileSystemEntryLike | null)
        : null
    )
    .filter((e): e is FileSystemEntryLike => e !== null);

  if (entries.length > 0) {
    if (entries.length === 1 && entries[0].isDirectory) {
      folderName = entries[0].name;
    }
    const collected = await Promise.all(entries.map(readEntryRecursive));
    rawFiles = collected.flat();
  } else if (dataTransfer.files && dataTransfer.files.length > 0) {
    rawFiles = Array.from(dataTransfer.files);
  }

  const validFiles: File[] = [];
  const oversizedNames: string[] = [];

  for (const file of rawFiles) {
    // Skip hidden OS metadata files like .DS_Store or Thumbs.db
    if (file.name === ".DS_Store" || file.name === "Thumbs.db") continue;
    if (file.size > MAX_FILE_BYTES) {
      oversizedNames.push(file.name);
    } else {
      validFiles.push(file);
    }
  }

  return { files: validFiles, folderName, oversizedNames };
}
