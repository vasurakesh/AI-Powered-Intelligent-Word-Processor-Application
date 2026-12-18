import { api } from "./client";
import type {
  ProofreadResult,
  AdminSettings, AssistOperation, DocTemplate, AssistResult, AuditEntry, CommentThread, DocComment, DocumentDetail, DocumentSummary, Layout, Paginated,
  Prediction, PublicConfig, SaveResult, SessionInfo, Share, User, UserSettings, Version, AIIssue, SpeechStatus,
} from "./types";

export interface SessionPayload {
  authenticated?: boolean;
  user: User;
  settings: UserSettings;
}

export const authApi = {
  csrf: () => api.get<{ authenticated: boolean } & Partial<SessionPayload>>("/auth/csrf/").then((r) => r.data),
  login: (username: string, password: string) =>
    api.post<SessionPayload>("/auth/login/", { username, password }).then((r) => r.data),
  logout: () => api.post("/auth/logout/"),
  me: () => api.get<User>("/auth/me/").then((r) => r.data),
  updateMe: (data: Partial<User>) => api.patch<User>("/auth/me/", data).then((r) => r.data),
  settings: () => api.get<UserSettings>("/auth/settings/").then((r) => r.data),
  updateSettings: (data: Partial<UserSettings>) => api.patch<UserSettings>("/auth/settings/", data).then((r) => r.data),
  changePassword: (current_password: string, new_password: string) =>
    api.post("/auth/password/", { current_password, new_password }),
  sessions: () => api.get<SessionInfo[]>("/auth/sessions/").then((r) => r.data),
  revokeSession: (id: number) => api.delete(`/auth/sessions/${id}/`),
  revokeOtherSessions: () => api.post<{ revoked: number }>("/auth/sessions/revoke-others/").then((r) => r.data),
  createToken: () => api.post<{ token: string }>("/auth/token/").then((r) => r.data),
  deleteToken: () => api.delete("/auth/token/"),
  lookup: (q: string) => api.get<{ id: number; username: string; full_display_name: string }[]>("/auth/lookup/", { params: { q } }).then((r) => r.data),
  // administration
  users: (q = "", page = 1) => api.get<Paginated<User>>("/auth/users/", { params: { q, page } }).then((r) => r.data),
  createUser: (data: Partial<User> & { password: string }) => api.post<User>("/auth/users/", data).then((r) => r.data),
  updateUser: (id: number, data: Partial<User> & { password?: string }) =>
    api.patch<User>(`/auth/users/${id}/`, data).then((r) => r.data),
  deactivateUser: (id: number) => api.delete(`/auth/users/${id}/`),
  activateUser: (id: number) => api.post<User>(`/auth/users/${id}/activate/`).then((r) => r.data),
};

export type DocScope = "all" | "mine" | "shared" | "recent" | "trash";

export const documentsApi = {
  list: (params: { scope?: DocScope; q?: string; ordering?: string; page?: number; page_size?: number }) =>
    api.get<Paginated<DocumentSummary>>("/documents/", { params }).then((r) => r.data),
  stats: () => api.get<{ documents: number; trash: number; shared_with_me: number; versions: number }>("/documents/stats/").then((r) => r.data),
  create: (data: { name?: string; html?: string; layout?: Layout }) =>
    api.post<DocumentDetail>("/documents/", data).then((r) => r.data),
  get: (id: string, open = false) =>
    api.get<DocumentDetail>(`/documents/${id}/`, { params: open ? { open: 1 } : {} }).then((r) => r.data),
  rename: (id: string, name: string) => api.patch<DocumentSummary>(`/documents/${id}/`, { name }).then((r) => r.data),
  remove: (id: string, permanent = false) => api.delete(`/documents/${id}/`, { params: permanent ? { permanent: 1 } : {} }),
  restore: (id: string) => api.post<DocumentSummary>(`/documents/${id}/restore/`).then((r) => r.data),
  duplicate: (id: string, name?: string) => api.post<DocumentSummary>(`/documents/${id}/duplicate/`, { name }).then((r) => r.data),
  save: (id: string, data: { html: string; layout?: Layout; base_revision?: number | null; manual?: boolean; label?: string; force?: boolean }) =>
    api.put<SaveResult>(`/documents/${id}/content/`, data).then((r) => r.data),
  saveAs: (id: string, data: { name: string; html: string; layout?: Layout }) =>
    api.post<DocumentDetail>(`/documents/${id}/save-as/`, data).then((r) => r.data),
  versions: (id: string, page = 1) => api.get<Paginated<Version>>(`/documents/${id}/versions/`, { params: { page } }).then((r) => r.data),
  version: (id: string, versionId: string) => api.get<Version>(`/documents/${id}/versions/${versionId}/`).then((r) => r.data),
  restoreVersion: (id: string, versionId: string) =>
    api.post<DocumentDetail>(`/documents/${id}/versions/${versionId}/restore/`).then((r) => r.data),
  shares: (id: string) => api.get<Share[]>(`/documents/${id}/shares/`).then((r) => r.data),
  share: (id: string, username: string, permission: "view" | "edit") =>
    api.post<Share>(`/documents/${id}/shares/`, { username, permission }).then((r) => r.data),
  unshare: (id: string, shareId: number) => api.delete(`/documents/${id}/shares/${shareId}/`),
  upload: (file: File, onProgress?: (pct: number) => void) => {
    const form = new FormData();
    form.append("file", file);
    return api.post<DocumentDetail>("/documents/upload/", form, {
      onUploadProgress: (e) => onProgress && e.total && onProgress(Math.round((e.loaded / e.total) * 100)),
    }).then((r) => r.data);
  },
  uploadImage: (id: string, file: Blob, name = "image.png") => {
    const form = new FormData();
    form.append("file", file, name);
    return api.post<{ id: string; url: string }>(`/documents/${id}/assets/`, form).then((r) => r.data);
  },
  comments: (id: string) => api.get<CommentThread[]>(`/documents/${id}/comments/`).then((r) => r.data),
  addComment: (id: string, body: string, quote = "") =>
    api.post<CommentThread>(`/documents/${id}/comments/`, { body, quote }).then((r) => r.data),
  replyComment: (id: string, commentId: string, body: string) =>
    api.post<DocComment>(`/documents/${id}/comments/${commentId}/replies/`, { body }).then((r) => r.data),
  updateComment: (id: string, commentId: string, data: { body?: string; resolved?: boolean }) =>
    api.patch<CommentThread | DocComment>(`/documents/${id}/comments/${commentId}/`, data).then((r) => r.data),
  deleteComment: (id: string, commentId: string) => api.delete(`/documents/${id}/comments/${commentId}/`),
  downloadUrl: (id: string, format: "docx" | "pdf" | "html" | "txt") => `/api/documents/${id}/download/?format=${format}`,
};

export const templatesApi = {
  list: () => api.get<DocTemplate[]>("/templates/").then((r) => r.data),
  upload: (file: File, name: string, shared: boolean) => {
    const form = new FormData();
    form.append("file", file);
    form.append("name", name);
    form.append("shared", shared ? "true" : "false");
    return api.post<DocTemplate>("/templates/upload/", form).then((r) => r.data);
  },
  saveFromDocument: (data: { name: string; html: string; layout?: Layout; shared?: boolean; description?: string }) =>
    api.post<DocTemplate>("/templates/", data).then((r) => r.data),
  update: (id: string, data: Partial<Pick<DocTemplate, "name" | "description" | "shared">>) =>
    api.patch<DocTemplate>(`/templates/${id}/`, data).then((r) => r.data),
  remove: (id: string) => api.delete(`/templates/${id}/`),
  use: (id: string, name?: string) => api.post<DocumentDetail>(`/templates/${id}/use/`, { name }).then((r) => r.data),
};

export const aiApi = {
  config: () => api.get<PublicConfig>("/ai/config/").then((r) => r.data),
  speech: () => api.get<SpeechStatus>("/ai/speech/").then((r) => r.data),
  analyze: (blocks: { id: string; text: string; kind: string; complete: boolean }[], context: string, document_id?: string, signal?: AbortSignal) =>
    api.post<{ results: { id: string; issues: AIIssue[] }[] }>("/ai/analyze/", { blocks, context, document_id }, { signal }).then((r) => r.data),
  proofread: (blocks: { id: string; text: string }[], document_id?: string, signal?: AbortSignal) =>
    api.post<{ results: ProofreadResult[] }>("/ai/proofread/", { blocks, document_id }, { signal }).then((r) => r.data),
  predict: (payload: { before: string; after?: string; context?: string; document_id?: string }, signal?: AbortSignal) =>
    api.post<Prediction>("/ai/predict/", payload, { signal }).then((r) => r.data),
  assist: (payload: { operation: AssistOperation; text: string; options?: Record<string, string>; context?: string; document_id?: string }, signal?: AbortSignal) =>
    api.post<AssistResult>("/ai/assist/", payload, { signal, timeout: 600_000 }).then((r) => r.data),
  // administration
  settings: () => api.get<AdminSettings>("/ai/settings/").then((r) => r.data),
  updateSettings: (data: Partial<AdminSettings>) => api.patch<AdminSettings>("/ai/settings/", data).then((r) => r.data),
  test: () => api.post<{ ok: boolean; results: Record<string, Record<string, unknown>>; elapsed_ms: number }>("/ai/settings/test/", {}, { timeout: 300_000 }).then((r) => r.data),
  models: () => api.get<{ models: string[]; detail?: string }>("/ai/models/").then((r) => r.data),
  usage: (days = 7) => api.get<{ total: number; by_type: { request_type: string; count: number; avg_latency: number; failures: number }[]; by_operation: { operation: string; count: number }[] }>("/ai/usage/", { params: { days } }).then((r) => r.data),
};

export const auditApi = {
  list: (params: Record<string, string | number>) => api.get<Paginated<AuditEntry>>("/audit/", { params }).then((r) => r.data),
  actions: () => api.get<{ value: string; label: string }[]>("/audit/actions/").then((r) => r.data),
  mine: () => api.get<AuditEntry[]>("/audit/mine/").then((r) => r.data),
};
