const BASE = (process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000').replace(/\/$/, '');
const TOKEN_KEY = 'pp_token';

export const getToken = () => localStorage.getItem(TOKEN_KEY);
export const setToken = (token: string | null) => {
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
};

type Options = { method?: string; body?: unknown; query?: string; raw?: boolean };

export async function api<T = any>(path: string, options: Options = {}): Promise<T> {
  const { method = 'GET', body, query, raw } = options;
  const token = getToken();
  const url = `${BASE}${path}${query ? `?${query}` : ''}`;
  const response = await fetch(url, {
    method,
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
    },
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });
  const contentType = response.headers.get('content-type') || '';
  if (raw && response.ok) return (await response.blob()) as T;
  let data: any = null;
  try {
    data = contentType.includes('json') ? await response.json() : await response.text();
  } catch {
    data = null;
  }
  if (!response.ok) {
    const message = data?.error || data?.detail || (typeof data === 'string' ? data : `Request failed (${response.status})`);
    const error = new Error(message);
    (error as any).code = data?.code;
    (error as any).status = response.status;
    throw error;
  }
  return data as T;
}

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

export function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result);
      resolve(result.split(',')[1] || '');
    };
    reader.onerror = () => reject(new Error('Could not read the selected file'));
    reader.readAsDataURL(file);
  });
}

export const rupees = (paise: number) => `₹${(paise / 100).toLocaleString('en-IN')}`;
