import { apiFetch, ApiError, authFetch } from './client';

export interface FileRecord {
  id: string;
  note_id: string;
  file_name: string;
  state: 'pending' | 'uploading' | 'complete' | 'expired';
  creation_timestamp: string;
}

export async function createFile(noteId: string, fileName: string): Promise<FileRecord> {
  return apiFetch<FileRecord>('/files', {
    method: 'POST',
    body: JSON.stringify({ note_id: noteId, file_name: fileName }),
  });
}

export async function uploadChunk(
  fileId: string,
  partNumber: number,
  data: ArrayBuffer,
): Promise<void> {
  const response = await authFetch(`/files/${fileId}/parts/${partNumber}`, {
    method: 'PUT',
    body: data,
    headers: { 'Content-Type': 'application/octet-stream' },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new ApiError(response.status, body.detail || response.statusText);
  }
}

export async function completeFile(fileId: string): Promise<FileRecord> {
  return apiFetch<FileRecord>(`/files/${fileId}`, { method: 'PATCH' });
}
