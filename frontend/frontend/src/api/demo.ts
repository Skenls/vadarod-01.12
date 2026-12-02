import Constants from 'expo-constants';

export type DemoProfile = {
  id: number;
  name: string;
  unp: string | null;
  is_ip: boolean;
};

export type DemoSession = {
  profile: DemoProfile;
  profiles: DemoProfile[];
  simulation: true;
};

export type DemoAccount = {
  number: string;
  currency: 'BYN' | null;
  balance_cents: number | null;
};

export type DemoAccounts = {
  accounts: DemoAccount[];
  simulation: true;
};

export type DemoDocument = {
  id: number;
  status_id: number | null;
  status_name: string | null;
  declined: boolean;
  business_description: string | null;
  document_number: string | null;
  document_date: string | null;
  execution_date: string | null;
  amount_cents: number | null;
  currency: 'BYN' | null;
  recipient_name: string | null;
  purpose: string | null;
  payer_account: string | null;
  recipient_account: string | null;
  recipient_unp: string | null;
  recipient_bic: string | null;
};

export type DemoDocuments = {
  documents: DemoDocument[];
  next_offset: number | null;
  simulation: true;
};

export class DemoApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    public readonly code?: string,
  ) {
    super(message);
    this.name = 'DemoApiError';
  }
}

function apiBaseUrl(): string {
  const configured = process.env.EXPO_PUBLIC_API_URL?.trim();
  if (configured) {
    return configured.replace(/\/+$/, '');
  }
  if (typeof window !== 'undefined' && window.location?.hostname) {
    return '';
  }
  const rawHost = Constants.expoConfig?.hostUri ?? Constants.expoGoConfig?.debuggerHost;
  if (rawHost) {
    const cleanHost = rawHost.replace(/^[a-z]+:\/\//i, '').split('/')[0];
    const isTunnel =
      !cleanHost.includes(':') ||
      /\.(?:on\.expo\.app|exp\.direct|ngrok\.io|ngrok-free\.app|ngrok\.app)(?::\d+)?$/i.test(cleanHost);
    return `${isTunnel ? 'https' : 'http'}://${cleanHost}`;
  }
  throw new DemoApiError(0, 'Укажите EXPO_PUBLIC_API_URL для подключения к симуляции');
}

let sessionToken: string | null = null;

export async function demoRequest<T>(path: string, body?: unknown): Promise<T> {
  const url = `${apiBaseUrl()}${path}`;
  const isPost = body !== undefined;
  const headers: Record<string, string> = {};
  if (isPost) {
    headers['Content-Type'] = 'application/json';
  }
  if (sessionToken) {
    headers['X-Demo-Session'] = sessionToken;
  }
  let response: Response;
  try {
    response = await fetch(url, {
      method: isPost ? 'POST' : 'GET',
      credentials: 'include',
      headers: Object.keys(headers).length ? headers : undefined,
      body: isPost ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new DemoApiError(0, 'Локальный сервер недоступен. Проверьте подключение и повторите запрос');
  }

  const nextToken = response.headers.get('x-demo-session');
  if (nextToken) {
    sessionToken = nextToken;
  }
  if (path === '/api/session/logout' && response.ok) {
    sessionToken = null;
  }

  const payload = await response.json().catch(() => undefined);
  if (!response.ok) {
    throw new DemoApiError(
      response.status,
      typeof payload?.detail === 'string' ? payload.detail : 'Локальный сервер не смог выполнить запрос',
      typeof payload?.code === 'string' ? payload.code : undefined,
    );
  }
  if (payload === undefined) {
    throw new DemoApiError(response.status, 'Получен неожиданный ответ локального сервера');
  }
  return payload as T;
}

export type SpeechTranscription = {
  text: string;
  language: string;
  duration?: number | null;
  simulation: true;
};

function fileExtensionForMime(mimeType?: string): string {
  const clean = (mimeType || '').split(';')[0].trim().toLowerCase();
  if (clean.includes('mp4') || clean.includes('m4a')) return '.m4a';
  if (clean.includes('ogg') || clean.includes('opus')) return '.ogg';
  if (clean.includes('wav')) return '.wav';
  if (clean.includes('mpeg') || clean.includes('mp3')) return '.mp3';
  return '.webm';
}

export async function transcribeSpeech(uri: string, mimeType?: string): Promise<SpeechTranscription> {
  const url = `${apiBaseUrl()}/api/speech/transcribe`;
  const form = new FormData();
  const isBrowserUri = uri.startsWith('blob:') || uri.startsWith('data:');
  if (isBrowserUri) {
    const media = await fetch(uri);
    const blob = await media.blob();
    const resolvedType = mimeType || blob.type || 'audio/webm';
    form.append('file', blob, `voice${fileExtensionForMime(resolvedType)}`);
  } else {
    const resolvedType = mimeType || 'audio/m4a';
    const ext = uri.match(/\.[a-z0-9]+$/i)?.[0] ?? fileExtensionForMime(resolvedType);
    form.append('file', { uri, name: `voice${ext}`, type: resolvedType } as unknown as Blob);
  }
  const headers: Record<string, string> = {};
  if (sessionToken) {
    headers['X-Demo-Session'] = sessionToken;
  }
  let response: Response;
  try {
    response = await fetch(url, {
      method: 'POST',
      credentials: 'include',
      headers: Object.keys(headers).length ? headers : undefined,
      body: form,
    });
  } catch {
    throw new DemoApiError(0, 'Локальный сервер недоступен. Проверьте подключение и повторите запись');
  }
  const nextToken = response.headers.get('x-demo-session');
  if (nextToken) {
    sessionToken = nextToken;
  }
  const payload = await response.json().catch(() => undefined);
  if (!response.ok) {
    throw new DemoApiError(
      response.status,
      typeof payload?.detail === 'string' ? payload.detail : 'Не удалось распознать голосовую команду',
      typeof payload?.code === 'string' ? payload.code : undefined,
    );
  }
  if (!payload || typeof payload.text !== 'string') {
    throw new DemoApiError(response.status, 'Получен неожиданный ответ сервиса распознавания речи');
  }
  return payload as SpeechTranscription;
}

export function getDemoDocument(id: number): Promise<DemoDocument> {
  return demoRequest<DemoDocument>(`/api/documents/${id}?view=demo`);
}
